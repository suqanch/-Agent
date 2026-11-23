"""新取数脚本的离线口径、取样及SQL参数验证；不连接数据库。"""

import importlib.util
import unittest
from pathlib import Path

import pymysql

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "collection", ROOT / "scripts/auto_weekly2/collect_stages.py"
)
collection = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collection)


class CollectionTests(unittest.TestCase):
    def test_score_boundaries_and_invalid_text(self):
        for text in ("0", " 5 ", "10", "5.5"):
            self.assertIsNone(collection.score_value(text)[1])
        for text, reason in (
            (None, "empty"),
            (" ", "empty"),
            ("5分", "nonnumeric"),
            ("高", "nonnumeric"),
            ("11", "out_of_range"),
            ("-1", "out_of_range"),
        ):
            self.assertEqual(collection.score_value(text)[1], reason)

    def test_unique_funnel_unknown_and_zero_denominators(self):
        calls = [
            dict(call_id=str(i), duration=d, call_type="呼出", time_period="上午")
            for i, d in enumerate((10, 11, 20, 30))
        ]
        details = [
            dict(call_id="0", type=2, label_name="客户意向", text_result="10"),
            dict(call_id="1", type=2, label_name="客户意向", text_result="5"),
            dict(call_id="2", type=2, label_name="客户意向", text_result="错误"),
        ]
        stats, invalid = collection.derive(calls + calls, details)
        self.assertEqual(stats["funnel"]["counts"], [4, 3, 1])
        self.assertEqual(stats["funnel"]["effective_unknown_intent"], 2)
        self.assertEqual(len(invalid), 1)
        self.assertEqual(stats["intent"]["anomalies"], dict(nonnumeric=1, missing=1))
        self.assertIsNone(collection.derive([], [])[0]["duration_average_seconds"])

    def test_sampling_each_group_ten_and_cross_group_reuse(self):
        rows = [dict(call_id=f"{i:02}", score=5, positive_emotion=1) for i in range(15)]
        result = collection.select_samples(rows, speech=True)
        self.assertEqual(len(result), 20)
        self.assertEqual(len({r["call_id"] for r in result}), 10)
        self.assertEqual(len(collection.select_samples(rows[:2])), 2)

    def test_all_stage_templates_bind_parameters(self):
        # mogrify只在本地格式化参数：同时发现注释中误写绑定符等问题。
        db = pymysql.connect(defer_connect=True)
        db.server_status = 0
        for file in collection.SQL_ROOT.glob("*.sql"):
            sql = file.read_text().format(
                optional_scope="AND m.industry = %s", case_ids="%s,%s"
            )
            params = ["account", "2026-01-01", "2026-01-08", "汽车"]
            if file.stem == "06_asr":
                params += ["one", "two"]
            with db.cursor() as cursor:
                rendered = cursor.mogrify(sql, params)
            self.assertIn("m.analyze_status = 2", rendered)
            self.assertIn("m.account_id =", rendered)
            self.assertNotIn("m.tenant_id =", rendered)
            self.assertNotIn("{optional_scope}", rendered)


class StagedWorkflowTests(unittest.TestCase):
    def run_fixture(self, directory, fail_stage=None, tenant=None):
        """模拟远端返回，完整执行保存流程，禁止实际建立数据库连接。"""
        import contextlib
        import re
        from unittest.mock import patch

        call = dict(call_id="one", duration=11, call_type="呼出", time_period="上午")
        datasets = {
            "01_calls": [call],
            "02_tags": [
                dict(call_id="one", tag_name="新增标签", tag_value="A"),
                dict(call_id="one", tag_name="新增标签", tag_value="B"),
            ],
            "03_details": [
                dict(call_id="one", type=2, label_name="客户意向", text_result="5")
            ],
            "04_intent_samples": [dict(call_id="one", score=5)],
            "05_speech_samples": [dict(call_id="one", score=5, positive_emotion=1)],
            "06_asr": [],
        }

        class Cursor:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql, params):
                self.stage = re.search(r"阶段：(\w+)", sql)[1]
                if self.stage == fail_stage:
                    raise TimeoutError("模拟超时")

            def fetchall(self):
                return datasets[self.stage]

        class Connection:
            def cursor(self):
                return Cursor()

        @contextlib.contextmanager
        def fake_connect(*args):
            yield Connection()

        arguments = [
            "collect",
            "--industry",
            "汽车",
            "--account-id",
            "account",
            "--start",
            "2026-01-01",
            "--end",
            "2026-01-08",
            "--output-dir",
            str(directory),
        ]
        if tenant:
            arguments += ["--tenant-id", tenant]
        with (
            patch.object(collection, "connect", fake_connect),
            patch("sys.argv", arguments),
        ):
            return collection.main()

    def test_complete_run_keeps_missing_asr_and_distinct_tag_coverage(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.run_fixture(directory), 0)
            output = next(Path(directory).iterdir())
            case = json.loads((output / "cases.jsonl").read_text())
            self.assertEqual(case["asr_status"], "missing")
            self.assertEqual(case["account_id"], "account")
            for query in output.glob("*_query.json"):
                value = json.loads(query.read_text())
                self.assertIn("m.account_id = %s", value["sql"])
                self.assertNotIn("m.tenant_id = %s", value["sql"])
                self.assertEqual(value["params"][0], "account")
            coverage = json.loads((output / "02_tag_coverage.jsonl").read_text())
            self.assertEqual(coverage["nonempty_calls"], 1)
            self.assertEqual(
                json.loads((output / "manifest.json").read_text())["status"], "success"
            )

    def test_failed_stage_retains_previous_results(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.run_fixture(directory, "03_details"), 1)
            output = next(Path(directory).iterdir())
            self.assertTrue((output / "01_calls.jsonl").exists())
            state = json.loads((output / "manifest.json").read_text())
            self.assertEqual(state["stages"]["03_details"]["status"], "failed")
            self.assertFalse((output / "06_asr.jsonl").exists())

    def test_explicit_tenant_adds_filter_to_all_stages(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(self.run_fixture(directory, tenant="tenant"), 0)
            output = next(Path(directory).iterdir())
            for query in output.glob("*_query.json"):
                value = json.loads(query.read_text())
                self.assertIn("m.tenant_id = %s", value["sql"])
                self.assertEqual(
                    value["params"][:5],
                    ["account", "2026-01-01", "2026-01-08", "tenant", "汽车"],
                )


class ConfigurationTests(unittest.TestCase):
    def test_file_defaults_environment_and_command_line_priority(self):
        import os
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / "custom.env"
            env.write_text(
                "AUTO_WEEKLY2_ACCOUNT_ID=file-account\n"
                "AUTO_WEEKLY2_START_DATE=2025-10-26\n"
                "AUTO_WEEKLY2_END_DATE=2026-10-26\n"
            )
            base = ["--env-file", str(env)]
            with patch.dict(os.environ, {}, clear=True):
                args, _ = collection.parse_options(base)
                self.assertEqual(args.account_id, "file-account")
                self.assertEqual((args.start, args.end), ("2025-10-26", "2026-10-26"))
                self.assertIsNone(args.tenant_id)
                with patch.dict(os.environ, {"AUTO_WEEKLY2_ACCOUNT_ID": "env-account"}):
                    self.assertEqual(
                        collection.parse_options(base)[0].account_id, "env-account"
                    )
                    args, _ = collection.parse_options(
                        base
                        + [
                            "--account-id",
                            "cli-account",
                            "--start",
                            "2025-11-01",
                            "--end",
                            "2026-11-01",
                        ]
                    )
                    self.assertEqual(args.account_id, "cli-account")
                    self.assertEqual(
                        (args.start, args.end), ("2025-11-01", "2026-11-01")
                    )

    def test_invalid_configuration_rejected_before_connecting(self):
        import contextlib
        import io
        import os
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            base = ["--env-file", str(Path(directory) / "missing.env")]
            valid = [
                "--account-id",
                "account",
                "--start",
                "2025-10-26",
                "--end",
                "2026-10-26",
            ]
            scenarios = [
                base,
                base + valid + ["--account-id", " "],
                base + valid + ["--start", "invalid"],
                base + valid + ["--start", "2026-10-26"],
                base + valid + ["--end", "2025-01-01"],
            ]
            with (
                patch.dict(os.environ, {}, clear=True),
                patch.object(collection, "connect") as connect,
            ):
                for argv in scenarios:
                    with (
                        self.subTest(argv=argv),
                        contextlib.redirect_stderr(io.StringIO()),
                        self.assertRaises(SystemExit),
                    ):
                        collection.parse_options(argv)
                connect.assert_not_called()


class TagSamplingConfigTests(unittest.TestCase):
    def test_env_file_environment_override_and_invalid_limit(self):
        import contextlib
        import io
        import os
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as directory:
            env = Path(directory) / "sampling.env"
            env.write_text("AUTO_WEEKLY2_TAG_ASR_SAMPLES=3\n")
            argv = [
                "--env-file",
                str(env),
                "--account-id",
                "a",
                "--start",
                "2026-01-01",
                "--end",
                "2026-02-01",
            ]
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(collection.parse_options(argv)[0].tag_asr_samples, 3)
                with patch.dict(os.environ, {"AUTO_WEEKLY2_TAG_ASR_SAMPLES": "7"}):
                    self.assertEqual(
                        collection.parse_options(argv)[0].tag_asr_samples, 7
                    )
                with patch.dict(os.environ, {"AUTO_WEEKLY2_TAG_ASR_SAMPLES": "0"}):
                    with (
                        contextlib.redirect_stderr(io.StringIO()),
                        self.assertRaises(SystemExit),
                    ):
                        collection.parse_options(argv)
