"""变量更新日志：原地变更、截断、去重及报告流程接入。"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from apps.auto_weekly.common.budget import TaskBudget
from apps.auto_weekly.common.diagnostics import RunLog
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report
from report_test import FakeClient, MAPPING, data_fixture, write_fixture


class StateLoggingTest(unittest.TestCase):
    def test_nested_changes_and_removals_without_duplicate_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stderr(io.StringIO()) as terminal:
                log = RunLog(Path(tmp), {}, TaskBudget(600))
                log.level = "debug"
                value = {'metrics': {'count': 1}, 'report': None}
                log.watch('result', value)
                before = terminal.getvalue()
                log.watch('result', value)
                self.assertEqual(before, terminal.getvalue())
                value['metrics']['count'] = 2
                log.watch('result', value)
                del value['report']
                log.watch('result', value)
                log.close()
            content = (Path(tmp) / 'run.log').read_text()
            self.assertEqual(content.count('变量更新：result'), 3)
            self.assertIn('"count": 2', content)
            self.assertIn('"删除": ["report"]', content)

    def test_truncation_does_not_hide_change_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stderr(io.StringIO()) as terminal:
                log = RunLog(Path(tmp), {}, TaskBudget(600))
                log.level = "debug"
                value = {'long': '长' * 5000 + 'a'}
                log.watch('evidence', value)
                value['long'] = '长' * 5000 + 'b'
                log.watch('evidence', value)
                log.close()
            lines = [line for line in terminal.getvalue().splitlines() if '变量更新' in line]
            self.assertEqual(len(lines), 2)
            for line in lines:
                self.assertIn('截断，省略', line)
                self.assertLess(len(line), log.PREVIEW_LIMIT + 200)
            self.assertIn(lines[0], (Path(tmp) / 'run.log').read_text())


class StateLoggingIntegrationTest(unittest.IsolatedAsyncioTestCase):
    async def test_report_logs_all_four_variables_and_asr_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_fixture(root, data_fixture())
            with contextlib.redirect_stderr(io.StringIO()):
                directory, status = await run_report(
                    root, 'fixture', MAPPING, root / 'unused',
                    client_factory=lambda _: FakeClient(), log_level="debug",
                )
            self.assertEqual(status, 'partial')
            content = (directory / 'run.log').read_text()
            for name in ('mapping', 'evidence', 'result', 'meta'):
                self.assertIn('变量更新：' + name, content)
            self.assertIn('变化字段：A/', content)
            self.assertIn('变化字段：report', content)
            self.assertIn('变化字段：status', content)
