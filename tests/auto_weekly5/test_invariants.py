"""配置、任务计划与app5独立性检查。"""

import os
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from test_flow import environment

from apps.auto_weekly5.config import ROOT, load_settings


class InvariantTests(unittest.TestCase):
    def test_config_reads_only_app5_and_shared_values(self):
        env = environment()
        env.update(
            AUTO_WEEKLY4_MAX_ITERS="999",
            AUTO_WEEKLY4_MODEL_TIMEOUT="1",
            AUTO_WEEKLY4_COMPRESSION_MODEL="wrong",
        )
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings("/nonexistent")

        self.assertEqual(settings.react_config.max_iters, 30)
        self.assertEqual(settings.client["timeout"], 600)
        self.assertNotIn("compression_model", settings.public())
        self.assertFalse(
            any(key.startswith("AUTO_WEEKLY4_") for key in settings.values)
        )

    def test_otel_file_directory_is_relative_to_each_session(self):
        env = environment()
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings("/nonexistent")

        self.assertEqual(
            settings.otel_file_dir,
            Path("logs/otel"),
        )

    def test_otel_file_directory_rejects_paths_outside_session(self):
        for value in ("/tmp/otel", "../otel"):
            with self.subTest(value=value):
                env = environment()
                env["AUTO_WEEKLY5_OTEL_FILE_DIR"] = value
                with (
                    patch.dict(os.environ, env, clear=True),
                    self.assertRaisesRegex(ValueError, "OTEL_FILE_DIR"),
                ):
                    load_settings("/nonexistent")

    def test_compression_log_directory_is_session_relative(self):
        env = environment()
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings("/nonexistent")

        self.assertEqual(settings.compression_log_dir, Path("logs/compression"))

        for value in ("/tmp/compression", "../compression"):
            with self.subTest(value=value):
                env = environment()
                env["AUTO_WEEKLY5_COMPRESSION_LOG_DIR"] = value
                with (
                    patch.dict(os.environ, env, clear=True),
                    self.assertRaisesRegex(ValueError, "COMPRESSION_LOG_DIR"),
                ):
                    load_settings("/nonexistent")

    def test_skill_plan_defines_exactly_sixteen_tasks(self):
        path = ROOT / "skills/auto-weekly-report-v3-online/references/任务计划.md"
        text = path.read_text(encoding="utf-8")
        rows = re.findall(
            r"^\| (\d+) \| ([^|]+) \| ([^|]+) \|",
            text,
            re.MULTILINE,
        )

        self.assertEqual([int(row[0]) for row in rows], list(range(1, 17)))
        self.assertEqual(rows[0][1].strip(), "DataWorker")
        self.assertEqual(rows[-1][1].strip(), "Writer")
        self.assertIn("生成第06章并构建完整报告", rows[-1][2])
        self.assertIn("宿主", text)
        self.assertIn("Agent不调用`TaskCreate`", text)

    def test_app5_python_no_longer_imports_app4_or_removed_tools(self):
        root = ROOT / "apps/auto_weekly5"
        sources = "\n".join(
            path.read_text(encoding="utf-8") for path in sorted(root.glob("*.py"))
        )
        self.assertNotIn("apps.auto_weekly4", sources)
        for name in (
            "TaskStore",
            "TasksTool",
            "ActionTool",
            "RenderTool",
            "WeeklyTasks",
            "WeeklyRender",
            "WorkspaceBoundary",
            "PathView",
        ):
            self.assertNotIn(name, sources)
        self.assertTrue((root / "task_plan.py").is_file())
        self.assertFalse((root / "actions.py").exists())

    def test_prompts_are_markdown_resources(self):
        prompt_dir = ROOT / "apps/auto_weekly5/prompts"
        self.assertEqual(
            {path.name for path in prompt_dir.glob("*.md")},
            {
                "leader.md",
                "data-worker.md",
                "conversation-worker.md",
                "writer.md",
                "workspace.md",
            },
        )
        leader = (prompt_dir / "leader.md").read_text(encoding="utf-8")
        self.assertIn("当前Skill目录：{{skill_dir}}", leader)
        self.assertIn("TaskList", leader)
        self.assertIn("固定16项计划", leader)
        self.assertNotIn("TaskCreate", leader)
        self.assertIn("Skill Viewer", leader)


if __name__ == "__main__":
    unittest.main()
