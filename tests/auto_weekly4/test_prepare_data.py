"""临时工作区与真实预处理脚本验证宿主准备流程；取数全用 mock。"""

import asyncio
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import jsonschema
from test_app import ENV

from apps.auto_weekly4.__main__ import main
from apps.auto_weekly4.actions import ActionTool, FixedActions, fingerprint
from apps.auto_weekly4.boundary import BoundaryError, PathView, WorkspaceBoundary
from apps.auto_weekly4.config import (
    ROOT,
    load_settings,
    read_skill_scope,
    write_skill_scope,
)
from apps.auto_weekly4.data import export_query
from apps.auto_weekly4.first_input import prepare_first_input
from apps.auto_weekly4.model import build_model


class PreparationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "session"
        self.skill = self.root / "skills/default/auto-weekly-report-v2"
        shutil.copytree(ROOT / "skills/auto-weekly-report-v2", self.skill)
        with patch.dict(os.environ, ENV, clear=True):
            self.settings = load_settings("/nonexistent")
        (self.skill / "config.py").write_text(
            "".join(
                f"{key} = {value!r}\n" for key, value in self.settings.scope.items()
            )
        )
        boundary = WorkspaceBoundary(self.root, self.skill, "fixture")
        view = PathView(self.root, ROOT / ".env", self.settings.values)
        self.actions = FixedActions(boundary, view, self.settings)
        self.fail_query = None
        self.fail_source = None
        self.physical_exports = []
        self.physical_collects = []
        self.collect = self.enterContext(
            patch(
                "apps.auto_weekly4.actions.collect_statistics",
                AsyncMock(side_effect=self.collect_source),
            )
        )
        self.export = self.enterContext(
            patch(
                "apps.auto_weekly4.actions.export_query",
                Mock(side_effect=self.export_empty),
            )
        )

    async def collect_source(self, values, notices, request, source, output):
        path = output / source / "response.json"
        if path.exists():
            return {"path": str(path), "reused": True}
        if source == self.fail_source:
            raise RuntimeError("statistics failed")
        self.physical_collects.append(source)
        data = (
            {"totalCallCount": 0, "answeredCallCount": 0}
            if source == "overview"
            else []
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"code": 0, "data": data}))
        return {"path": str(path)}

    def export_empty(self, run, query, settings):
        path = run / "raw" / query / "part-0001.jsonl"
        if path.exists():
            # 真实函数的复用分支不能建立数据库连接。
            return export_query(run, query, settings)
        if query == self.fail_query:
            raise RuntimeError("export failed")
        self.physical_exports.append(query)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
        return {"path": str(path), "rows": 0}

    async def test_new_preparation_and_reuse_preserve_report_and_skill(self):
        original = fingerprint(self.skill)
        self.assertEqual(
            await self.actions.prepare_data(), {"status": "prepared", "reused": False}
        )
        manifest_path = self.actions.run / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        keys = [query["key"] for query in manifest["queries"]]
        self.assertEqual(self.physical_exports, keys)
        self.assertEqual(self.physical_collects, ["overview", "labelValueStats"])
        self.assertTrue(
            all(
                (self.actions.run / "raw" / key / "part-0001.jsonl").stat().st_size == 0
                for key in keys
            )
        )
        chapter = self.actions.run / "chapters/02.md"
        chapter.write_text("保留原稿")
        manifest["report_status"] = "complete"
        manifest_path.write_text(json.dumps(manifest))
        before = {p: p.read_bytes() for p in self.actions.run.rglob("*") if p.is_file()}
        self.collect.reset_mock()
        self.export.reset_mock()
        self.assertEqual(
            await self.actions.prepare_data(), {"status": "prepared", "reused": True}
        )
        self.collect.assert_not_awaited()
        self.export.assert_not_called()
        self.assertEqual({p: p.read_bytes() for p in before}, before)
        self.assertEqual(fingerprint(self.skill), original)

    async def test_material_configuration_survives_scope_binding(self):
        path = self.skill / "config.py"
        path.write_text(
            path.read_text()
            + (
                "\n# 本次材料上限\nAUTO_WEEKLY2_SPEECH_CALLS_PER_TOPIC = 2\n"
                "AUTO_WEEKLY2_ASR_MAX_CHARS = 150\n"
            )
        )
        write_skill_scope(path, self.settings.scope)
        self.assertIn("# 本次材料上限", path.read_text())
        self.assertEqual(read_skill_scope(path), self.settings.scope)
        self.actions.version = fingerprint(self.skill)
        await self.actions.prepare_data()
        manifest = json.loads((self.actions.run / "manifest.json").read_text())
        self.assertEqual(
            manifest["preprocessing"],
            {
                "speech_calls_per_topic": 2,
                "asr_max_chars": 150,
            },
        )
        self.assertFalse((self.actions.run / "prepared/04-通话转化漏斗.json").exists())
        self.assertFalse((self.actions.run / "prepared/05-话术质量.json").exists())

    async def test_failed_export_resumes_missing_items_and_ignores_tmp(self):
        await self.actions.workflow("init")
        manifest = json.loads((self.actions.run / "manifest.json").read_text())
        keys = [query["key"] for query in manifest["queries"]]
        self.fail_query = keys[2]
        temporary = self.actions.run / "raw" / keys[2] / "part-0001.jsonl.tmp"
        temporary.write_text("partial")
        with self.assertRaisesRegex(RuntimeError, "export failed"):
            await self.actions.prepare_data()
        self.assertEqual(self.physical_exports, keys[:2])
        existing = self.actions.run / "raw" / keys[0] / "part-0001.jsonl"
        original_mtime = existing.stat().st_mtime_ns
        self.fail_query = None
        await self.actions.prepare_data()
        self.assertEqual(self.physical_exports, keys)
        self.assertEqual(existing.stat().st_mtime_ns, original_mtime)
        self.assertEqual(self.physical_collects, ["overview", "labelValueStats"])

    async def test_statistics_failure_stops_before_exports_and_resumes(self):
        self.fail_source = "labelValueStats"
        with self.assertRaisesRegex(RuntimeError, "statistics failed"):
            await self.actions.prepare_data()
        self.export.assert_not_called()
        self.fail_source = None
        await self.actions.prepare_data()
        self.assertEqual(self.physical_collects, ["overview", "labelValueStats"])

    async def test_partial_init_and_missing_prepared_stop_without_overwrite(self):
        self.actions.run.mkdir()
        original = self.actions.run / "original.txt"
        original.write_text("keep")
        with self.assertRaisesRegex(BoundaryError, "缺少 manifest"):
            await self.actions.prepare_data()
        self.assertEqual(original.read_text(), "keep")
        self.collect.assert_not_awaited()
        self.export.assert_not_called()

    async def test_missing_prepared_entry_does_not_rebuild(self):
        await self.actions.prepare_data()
        (self.actions.run / "prepared/03-用户洞察/索引.json").unlink()
        manifest = (self.actions.run / "manifest.json").read_bytes()
        self.collect.reset_mock()
        self.export.reset_mock()
        with self.assertRaisesRegex(BoundaryError, "prepared 材料缺失"):
            await self.actions.prepare_data()
        self.collect.assert_not_awaited()
        self.export.assert_not_called()
        self.assertEqual((self.actions.run / "manifest.json").read_bytes(), manifest)

    async def test_cancel_waits_for_export_then_stops_before_next_item(self):
        started, release, finished = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )

        def export(*args):
            started.set()
            release.wait(3)
            finished.set()
            return {"rows": 0}

        self.export.side_effect = export
        task = asyncio.create_task(self.actions.prepare_data())
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 3))
            task.cancel()
        finally:
            release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(finished.is_set())
        self.assertEqual(self.export.call_count, 1)
        self.assertNotEqual(
            json.loads((self.actions.run / "manifest.json").read_text())["status"],
            "prepared",
        )

    async def test_analysis_tools_restrict_schema_and_runtime_but_can_finish(self):
        await self.actions.prepare_data()
        data = ActionTool(self.actions, data=True, analysis_only=True)
        workflow = ActionTool(self.actions, analysis_only=True)
        self.assertEqual(
            data.input_schema["properties"]["action"]["enum"], ["aggregate"]
        )
        self.assertEqual(set(data.input_schema["properties"]), {"action", "topics"})
        self.assertEqual(
            workflow.input_schema["properties"]["action"]["enum"],
            ["render", "finish_chapter"],
        )
        for tool, actions in (
            (data, ["collect", "export"]),
            (workflow, ["init", "prepare"]),
        ):
            for action in actions:
                with self.assertRaises(jsonschema.ValidationError):
                    jsonschema.validate({"action": action}, tool.input_schema)
                self.assertEqual((await tool.call(action=action)).state, "error")
        self.assertEqual(
            (await data.call(action="aggregate", topics=["a"], source="all")).state,
            "error",
        )
        (self.actions.run / "evidence/引用目录.json").write_text(
            json.dumps({"topics": {"a": [{"call_id": "c"}]}})
        )
        result = await data.call(action="aggregate", topics=["a"])
        self.assertEqual(json.loads(result.content[0].text)["unique_calls"], 1)
        (self.actions.run / "chapters/02.md").write_text("真实空组，不补造材料。")
        self.assertEqual((await workflow.call(action="render")).state, "success")

    async def test_prepared_first_input_has_restricted_tools_without_fetch(self):
        inputs, wire = await prepare_first_input(self.settings, data_prepared=True)
        tools = {tool["function"]["name"]: tool["function"] for tool in inputs["tools"]}
        self.assertEqual(
            tools["WeeklyData"]["parameters"]["properties"]["action"]["enum"],
            ["aggregate"],
        )
        self.assertEqual(
            tools["WeeklyWorkflow"]["parameters"]["properties"]["action"]["enum"],
            ["render", "finish_chapter"],
        )
        self.assertIn("宿主已经完成本会话", json.dumps(wire, ensure_ascii=False))
        self.assertNotIn("action=collect", json.dumps(wire, ensure_ascii=False))
        self.collect.assert_not_awaited()
        self.export.assert_not_called()

    async def test_cli_prepare_precedes_model_and_respects_restored_scope(self):
        output = Path(self.temp.name) / "outputs"
        captured = []

        def model(settings, *, workdir=None, **kwargs):
            # 构造客户端之前，真实 prepare 脚本必须已生成交接文件。
            manifest = json.loads((Path(workdir) / "report/manifest.json").read_text())
            self.assertEqual(manifest["status"], "prepared")
            return build_model(settings, workdir=workdir)

        async def console(agent, **kwargs):
            captured.append(agent.state.session_id)
            schemas = await agent.toolkit.get_tool_schemas()
            tools = {
                s["function"]["name"]: s["function"]["parameters"] for s in schemas
            }
            self.assertTrue(
                {"TaskCreate", "TaskGet", "TaskList", "TaskUpdate"} <= tools.keys()
            )
            self.assertEqual(
                tools["WeeklyData"]["properties"]["action"]["enum"], ["aggregate"]
            )
            self.assertEqual(
                tools["WeeklyWorkflow"]["properties"]["action"]["enum"],
                ["render", "finish_chapter"],
            )

        with (
            patch.dict(
                os.environ,
                {
                    **ENV,
                    "AUTO_WEEKLY4_OUTPUT_DIR": str(output),
                    "AUTO_WEEKLY4_SQLITE_PATH": str(output / "sessions.sqlite3"),
                },
                clear=True,
            ),
            patch("apps.auto_weekly4.__main__.build_model", side_effect=model),
            patch("apps.auto_weekly4.__main__.launch_console", side_effect=console),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            await main(["--new-session", "--prepare-data"])
            workdir = output / captured[0]
            files = {
                p: p.read_bytes()
                for p in (workdir / "report").rglob("*")
                if p.is_file()
            }
            scope = (workdir / "scope.json").read_bytes()
            self.collect.reset_mock()
            self.export.reset_mock()
            with patch.dict(os.environ, {"AUTO_WEEKLY2_ACCOUNT_ID": "changed"}):
                await main(["--session", captured[0], "--prepare-data"])
            self.assertEqual(captured, [captured[0], captured[0]])
            self.assertEqual((workdir / "scope.json").read_bytes(), scope)
            self.assertEqual({p: p.read_bytes() for p in files}, files)
            self.collect.assert_not_awaited()
            self.export.assert_not_called()
            versions = (workdir / "logs/skill_versions.jsonl").read_text().splitlines()
            self.assertEqual(len(versions), 2)

    async def test_cli_preparation_failure_never_constructs_model_or_console(self):
        self.fail_source = "overview"
        with (
            patch.dict(
                os.environ,
                {
                    **ENV,
                    "AUTO_WEEKLY4_OUTPUT_DIR": str(Path(self.temp.name) / "outputs"),
                    "AUTO_WEEKLY4_SQLITE_PATH": str(Path(self.temp.name) / "state.db"),
                },
                clear=True,
            ),
            patch("apps.auto_weekly4.__main__.build_model") as model,
            patch(
                "apps.auto_weekly4.__main__.launch_console", new_callable=AsyncMock
            ) as console,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaisesRegex(RuntimeError, "statistics failed"):
                await main(["--new-session", "--prepare-data"])
            model.assert_not_called()
            console.assert_not_awaited()

    async def test_cli_incompatible_flags_fail_before_loading_settings(self):
        with patch("apps.auto_weekly4.__main__.load_settings") as load:
            for flag in ("--check-config", "--list-sessions"):
                with (
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as raised,
                ):
                    await main([flag, "--prepare-data"])
                self.assertEqual(raised.exception.code, 2)
            load.assert_not_called()
