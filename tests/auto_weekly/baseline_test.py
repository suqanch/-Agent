"""Execute the fixed statistics against a two-tenant, multi-valued fixture."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from apps.auto_weekly.data.baseline import Runner, run, expected_schema, save_report
from apps.auto_weekly.common.config import load_config
from apps.auto_weekly.data.database import connect
from apps.auto_weekly.data.discovery import discover_tenants


class Cursor:
    def __init__(self, db):
        self.db = db
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass
    def execute(self, sql, params):
        expected = expected_schema()
        if 'information_schema.columns' in sql:
            self.rows = [{'COLUMN_NAME': c} for c in expected[params[1]]['columns']]
        elif 'information_schema.statistics' in sql:
            self.rows = [{'INDEX_NAME': name, 'COLUMN_NAME': c, 'SEQ_IN_INDEX': i + 1, 'NON_UNIQUE': 0}
                         for name, cols in expected[params[1]]['indexes'].items() for i, c in enumerate(cols)]
        else:
            cur = self.db.execute(sql.replace('%s', '?'), params)
            self.rows = [dict(row) for row in cur.fetchall()]
    def fetchmany(self, size):
        return self.rows[:size]


class BaselineTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        for table, definition in expected_schema().items():
            self.db.execute('CREATE TABLE ' + table + '(' + ','.join('`' + c + '`' for c in definition['columns']) + ')')
        for call, tenant, time in [('a', 'one', '2026-10-27'), ('b', 'one', '2026-10-28'),
                                   ('secret', 'two', '2026-10-28'), ('old', 'one', '2026-10-01'),
                                   ('boundary', 'one', '2026-11-02')]:
            self.db.execute('INSERT INTO call_record_analyze_result (call_id,tenant_id,start_time,duration,analyze_status,industry) VALUES (?,?,?,?,?,?)',
                            (call, tenant, time, 60, 2, '汽车'))
        for value in ['品牌A', '品牌B']:
            self.db.execute("INSERT INTO call_tag_detail(call_id,tag_name,tag_value) VALUES ('a','意向品牌',?)", (value,))
        for label in ['摘要', 'AI总结']:
            self.db.execute("INSERT INTO call_record_analyze_result_detail(call_id,type,label_name,text_result) VALUES ('a',2,?,'内容')", (label,))
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.db.close)
    def execute(self, tenant='one'):
        connection = MagicMock()
        connection.cursor.side_effect = lambda: Cursor(self.db)
        return run(Runner(connection, Path(self.directory.name)), 'db', tenant, '2026-10-26', '2026-11-02')

    def test_discovery_all_history_keeps_unknown_tenants(self):
        self.db.execute("INSERT INTO call_record_analyze_result(call_id,tenant_id,start_time) VALUES ('unknown',NULL,'2026-10-28')")
        self.db.execute("INSERT INTO call_record_analyze_result(call_id,tenant_id,start_time) VALUES ('blank','','2026-10-28')")
        connection = MagicMock()
        connection.cursor.side_effect = lambda: Cursor(self.db)
        result = discover_tenants(Runner(connection, Path(self.directory.name)))
        rows = {row['tenant_id']: row['calls'] for row in result['queries'][0]['rows']}
        self.assertEqual(rows, {'one': 4, 'two': 1, None: 1, '': 1})
        self.assertEqual(result['scope']['time_range'], 'all_available_history')
        self.assertEqual(result['status'], 'success')

    def test_discovery_period_uses_bound_dates(self):
        connection = MagicMock()
        connection.cursor.side_effect = lambda: Cursor(self.db)
        result = discover_tenants(Runner(connection, Path(self.directory.name)), '2026-10-26', '2026-11-02')
        rows = {row['tenant_id']: row['calls'] for row in result['queries'][0]['rows']}
        self.assertEqual(rows, {'one': 2, 'two': 1})
        self.assertTrue(all(q['parameters'] == ('2026-10-26', '2026-11-02') for q in result['queries']))
    def test_no_multiplication_and_tenant_date_boundary(self):
        result = self.execute()
        queries = {q['id']: q for q in result['queries']}
        self.assertEqual(result['status'], 'success')
        self.assertEqual(queries['summary']['rows'][0]['calls'], 2)
        self.assertEqual(queries['summary']['rows'][0]['duration_seconds'], 120)
        coverage = queries['coverage.tag.success_only=False']['rows'][0]
        self.assertEqual(coverage['covered'], 1)
        self.assertEqual(coverage['coverage_percent'], 50)
        self.assertEqual(len(queries['tag.values.意向品牌']['rows']), 2)
        save_report(Path(self.directory.name), result)
        saved = json.loads((Path(self.directory.name) / 'baseline.json').read_text())
        self.assertEqual(saved['scope']['tenant_id'], 'one')
    def test_empty_is_not_failure(self):
        result = self.execute('empty')
        summary = next(q for q in result['queries'] if q['id'] == 'summary')
        self.assertEqual(summary['rows'][0]['calls'], 0)
        self.assertEqual(result['status'], 'success')
    def test_error_is_not_zero_and_logs_no_error_text(self):
        connection = MagicMock()
        connection.cursor.side_effect = RuntimeError('password=SECRET')
        result = run(Runner(connection, Path(self.directory.name)), 'db', 'one', '2026-10-26', '2026-11-02')
        self.assertEqual(result['status'], 'partial')
        self.assertTrue(all(q['rows'] is None for q in result['queries']))
        self.assertNotIn('SECRET', (Path(self.directory.name) / 'queries.jsonl').read_text())
    def test_truncation_visible(self):
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchmany.return_value = [{}] * 501
        record = Runner(connection, Path(self.directory.name)).query('test', 'SELECT 1')
        self.assertTrue(record['truncated'])
        self.assertEqual(len(record['rows']), 500)
    def test_connection_closed_on_failure(self):
        connection = MagicMock()
        with patch('apps.auto_weekly.data.database.pymysql.connect', return_value=connection):
            with self.assertRaises(RuntimeError):
                with connect({'MYSQL_HOST': 'localhost', 'MYSQL_PORT': '3306', 'MYSQL_USER': 'u', 'MYSQL_PASSWORD': 'p', 'MYSQL_DATABASE': 'd'}, True):
                    raise RuntimeError('stop')
        connection.rollback.assert_called_once()
        connection.close.assert_called_once()
    def test_tenant_is_bound_not_interpolated(self):
        result = self.execute("one' OR 1=1 --")
        summary = next(q for q in result['queries'] if q['id'] == 'summary')
        self.assertEqual(summary['rows'][0]['calls'], 0)
        self.assertNotIn("OR 1=1", summary['sql'])

    def test_missing_table_stops_business_statistics(self):
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchmany.return_value = []
        result = run(Runner(connection, Path(self.directory.name)), 'db', 'one', '2026-10-26', '2026-11-02')
        self.assertEqual(result['status'], 'partial')
        self.assertTrue(result['issues'])
        self.assertFalse(any(q['id'] == 'summary' for q in result['queries']))

    def test_config_without_model_secret(self):
        path = Path(self.directory.name) / '.env'
        path.write_text('MYSQL_DATABASE=d\nMYSQL_USER=u\nMYSQL_PASSWORD=p\n')
        with patch.dict('os.environ', {}, clear=True):
            self.assertEqual(load_config(path, True)['MYSQL_DATABASE'], 'd')


if __name__ == '__main__':
    unittest.main()
