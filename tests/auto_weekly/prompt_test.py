"""离线校验报告格式引用装配，不调用模型或数据库。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.auto_weekly.agents.client import load_prompt
from apps.auto_weekly.common.paths import RESOURCE_ROOT


class PromptTest(unittest.TestCase):
    def test_report_expands_format_and_preserves_evidence_placeholders(self):
        prompt = load_prompt('report')
        style = (RESOURCE_ROOT / 'prompts/report_format.txt').read_text(encoding='utf-8')
        self.assertIn(style, prompt)
        self.assertNotIn('{{REPORT_FORMAT}}', prompt)
        self.assertIn('{{M/all_calls}}', prompt)
        self.assertIn('evidence_groups', prompt)

    def test_asr_remains_independent(self):
        self.assertEqual(load_prompt('asr'),
                         (RESOURCE_ROOT / 'prompts/asr.txt').read_text(encoding='utf-8'))

    def test_missing_or_duplicate_format_reference_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'prompts').mkdir()
            for content in ('no reference', '{{REPORT_FORMAT}}{{REPORT_FORMAT}}'):
                (root / 'prompts/report.txt').write_text(content, encoding='utf-8')
                with patch('apps.auto_weekly.agents.client.RESOURCE_ROOT', root):
                    with self.assertRaises(ValueError):
                        load_prompt('report')
