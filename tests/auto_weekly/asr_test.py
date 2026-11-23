"""Offline ASR scope, task separation, pagination and integrity checks."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.auto_weekly.data import snapshot

SCOPE = {'tenant_id': 'one', 'account_id': 'dealer', 'industry': '汽车',
         'start_inclusive': '2026-10-26', 'end_exclusive': '2026-11-02'}


class AsrTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript('''
            CREATE TABLE call_record_analyze_result (
                call_id TEXT, tenant_id TEXT, start_time TEXT, account_id TEXT, industry TEXT);
            CREATE TABLE call_tag_detail (call_id TEXT, tag_name TEXT, tag_value TEXT);
            CREATE TABLE asr_result (id INTEGER, call_id TEXT, task_id TEXT, spk INTEGER,
                begin INTEGER, end INTEGER, text TEXT);
        ''')
        for i in range(1, 9):
            self.db.execute('INSERT INTO call_record_analyze_result VALUES (?,?,?,?,?)',
                (str(i), 'other' if i == 5 else 'one',
                 '2026-10-01' if i == 6 else '2026-10-27',
                 'other' if i == 7 else 'dealer', '金融' if i == 8 else '汽车'))
        self.db.executemany('INSERT INTO call_tag_detail VALUES (?,?,?)', [
            ('1', '意向品牌', '品牌A'), ('1', '营销意向', '强'),
            ('2', '营销意向', '  '), ('3', '非允许标签', '有值'),
            ('4', '营销意向', '中'), ('5', '营销意向', '强'),
            ('6', '营销意向', '强'), ('7', '营销意向', '强'), ('8', '营销意向', '强')])
        self.db.executemany('INSERT INTO asr_result VALUES (?,?,?,?,?,?,?)', [
            (1, '1', 'task-a', 1, 0, 50, '证据一'),
            (2, '1', 'task-b', 2, 0, 60, '证据二'),
            (3, '2', 'task-blank', 1, 0, 50, '空标签通话'),
            (4, '3', 'task-outside', 1, 0, 50, '非允许标签'),
            (5, '5', 'task-other', 1, 0, 50, '其他租户'),
            (6, '6', 'task-old', 1, 0, 50, '周期外'),
            (7, '7', 'task-account', 1, 0, 50, '其他账号'),
            (8, '8', 'task-industry', 1, 0, 50, '其他行业')])

    def spec(self, name, mode='nonempty'):
        return next(s for s in snapshot.specs(SCOPE, True, mode) if s[0] == name)

    def rows(self, name, mode='nonempty', last=None, size=1000):
        _, _, sql, params, paged = self.spec(name, mode)
        if paged:
            params += (last, last, size)
        return [dict(r) for r in self.db.execute(sql.replace('%s', '?'), params)]

    def test_scope_nonempty_and_no_tag_multiplication(self):
        rows = self.rows('asr_segments')
        self.assertEqual([r['id'] for r in rows], [1, 2, 4])
        self.assertEqual({r['task_id'] for r in rows}, {'task-a', 'task-b', 'task-outside'})

    def test_records_mode_includes_blank_and_all_tag_names(self):
        self.assertEqual([r['id'] for r in self.rows('asr_segments', 'records')], [1, 2, 3, 4])

    def test_task_directory_keeps_missing_asr(self):
        tasks = self.rows('asr_tasks')
        missing = next(r for r in tasks if r['call_id'] == '4')
        self.assertIsNone(missing['task_id'])
        self.assertEqual(missing['segment_count'], 0)
        self.assertEqual(missing['nonempty_segments'], 0)
        self.assertEqual(len(tasks), 4)

    def test_keyset_pagination_does_not_truncate(self):
        self.db.executemany('INSERT INTO asr_result VALUES (?,?,?,?,?,?,?)', [
            (i, '1', 'task-a', 1, i, i + 1, '片段') for i in range(10, 1011)])
        first = self.rows('asr_segments')
        second = self.rows('asr_segments', last=first[-1]['id'])
        self.assertEqual(len(first), 1000)
        self.assertEqual(len(second), 4)
        self.assertEqual(len({r['id'] for r in first + second}), 1004)

    def test_optional_collection_integrity_and_failure(self):
        db = self.db
        class Connection:
            def cursor(self):
                class Cursor:
                    def __enter__(self): return self
                    def __exit__(self, *args): return False
                    def execute(self, sql, params):
                        self.cursor = db.execute(sql.replace('%s', '?'), params)
                        self.description = self.cursor.description
                    def fetchmany(self, size):
                        return [dict(r) for r in self.cursor.fetchmany(size)]
                return Cursor()
        specs = list(snapshot.specs(SCOPE, True))[-2:]
        with tempfile.TemporaryDirectory() as tmp, patch.object(snapshot, 'REQUIRED', ()), patch.object(
                snapshot, 'specs', return_value=iter(specs)):
            directory = Path(tmp) / 'fixture'
            manifest = snapshot.collect(Connection(), directory, SCOPE, {}, include_tagged_asr=True, page_size=1)
            self.assertEqual(manifest['status'], 'complete')
            self.assertEqual(manifest['asr_collection']['task_selection'], 'all_tasks_separate')
            _, data, issues = snapshot.read_snapshot(Path(tmp), 'fixture')
            self.assertEqual(issues, [])
            self.assertEqual(len(data['asr_segments']), 3)
            (directory / 'asr_segments.jsonl').unlink()
            _, data, issues = snapshot.read_snapshot(Path(tmp), 'fixture')
            self.assertNotIn('asr_segments', data)
            self.assertTrue(any('asr_segments' in issue for issue in issues))

    def test_default_does_not_collect_asr(self):
        self.assertFalse(any(name in snapshot.ASR_DATASETS for name, *_ in snapshot.specs(SCOPE)))


if __name__ == '__main__':
    unittest.main()
