"""Offline tests for the online Skill batch SQL exporter."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills/auto-weekly-report-v2-online"
sys.path.insert(0, str(SKILL))
from runtime.sql_collection import CollectionError, collect_sql  # noqa: E402


class FakeCursor:
    def __init__(self, database):
        self.database = database
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql):
        self.database.executed.append(sql)
        result = self.database.results.get(sql, [])
        if isinstance(result, BaseException):
            raise result
        self.rows = result

    def __iter__(self):
        return iter(self.rows)


class FakeDatabase:
    def __init__(self, results):
        self.results = results
        self.executed = []
        self.rollbacks = 0

    def cursor(self):
        return FakeCursor(self)

    def rollback(self):
        self.rollbacks += 1


def factory(database):
    @contextmanager
    def connect():
        yield database

    return connect


class OnlineSqlCollectionTests(unittest.TestCase):
    def build_run(self, folder, queries=None):
        run = Path(folder) / "report"
        (run / "queries").mkdir(parents=True)
        (run / "raw").mkdir()
        queries = queries or [
            {"key": "q1"},
            {"key": "q2", "record_type": "sample"},
        ]
        (run / "manifest.json").write_text(
            json.dumps({"status": "collecting", "queries": queries}),
            encoding="utf-8",
        )
        for item in queries:
            (run / "queries" / f"{item['key']}.sql").write_text(
                f"SELECT '{item['key']}' AS value", encoding="utf-8"
            )
        return run

    def test_exports_flat_jsonl_and_empty_results(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.build_run(folder)
            database = FakeDatabase(
                {
                    "SELECT 'q1' AS value": [
                        {"value": "中文", "amount": Decimal("1.25")}
                    ],
                    "SELECT 'q2' AS value": [],
                }
            )
            state = collect_sql(run, factory(database))

            self.assertEqual(state["status"], "complete")
            row = json.loads((run / "raw/q1/part-0001.jsonl").read_text())
            self.assertEqual(row, {"value": "中文", "amount": "1.25"})
            self.assertEqual((run / "raw/q2/part-0001.jsonl").read_text(), "")
            self.assertEqual(state["queries"]["q1"]["rows"], 1)
            self.assertEqual(state["queries"]["q2"]["rows"], 0)
            self.assertGreaterEqual(state["queries"]["q1"]["elapsed_seconds"], 0)
            self.assertNotIn(".jsonl.tmp", [p.name for p in run.rglob("*")])

    def test_accepts_and_collects_every_generated_manifest_query(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / "report"
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(SKILL / "scripts/workflow.py"),
                    "init",
                    "--run-dir",
                    str(run),
                ],
                cwd=SKILL,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            manifest = json.loads((run / "manifest.json").read_text())

            state = collect_sql(run, factory(FakeDatabase({})))

            self.assertEqual(state["status"], "complete")
            self.assertEqual(len(state["queries"]), len(manifest["queries"]))
            self.assertTrue(
                all(
                    (run / "raw" / item["key"] / "part-0001.jsonl").is_file()
                    for item in manifest["queries"]
                )
            )

    def test_failure_stops_and_never_publishes_partial_file(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.build_run(folder)
            database = FakeDatabase(
                {
                    "SELECT 'q1' AS value": [{"value": 1}],
                    "SELECT 'q2' AS value": RuntimeError("database failed"),
                }
            )
            with self.assertRaisesRegex(RuntimeError, "database failed"):
                collect_sql(run, factory(database))

            self.assertTrue((run / "raw/q1/part-0001.jsonl").is_file())
            self.assertFalse((run / "raw/q2/part-0001.jsonl").exists())
            self.assertFalse((run / "raw/q2/part-0001.jsonl.tmp").exists())
            state = json.loads((run / "raw/sql_collection.json").read_text())
            self.assertEqual(state["status"], "failed")
            self.assertEqual(state["queries"]["q2"]["status"], "failed")

    def test_resume_requires_matching_success_receipt_and_sql_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.build_run(folder, queries=[{"key": "q1"}])
            first = FakeDatabase({"SELECT 'q1' AS value": [{"value": 1}]})
            collect_sql(run, factory(first))

            second = FakeDatabase({"SELECT 'q1' AS value": AssertionError("reran")})
            state = collect_sql(run, factory(second))
            self.assertTrue(state["queries"]["q1"]["reused"])
            self.assertNotIn("SELECT 'q1' AS value", second.executed)

            (run / "queries/q1.sql").write_text("SELECT 2 AS value")
            with self.assertRaisesRegex(CollectionError, "拒绝覆盖"):
                collect_sql(run, factory(FakeDatabase({})))

    def test_rejects_existing_unreceipted_result(self):
        with tempfile.TemporaryDirectory() as folder:
            run = self.build_run(folder, queries=[{"key": "q1"}])
            target = run / "raw/q1/part-0001.jsonl"
            target.parent.mkdir(parents=True)
            target.write_text("")
            with self.assertRaisesRegex(CollectionError, "拒绝覆盖"):
                collect_sql(run, factory(FakeDatabase({})))

    def test_rejects_non_select_multi_statement_and_unknown_key(self):
        for sql in ("DELETE FROM calls", "SELECT 1; SELECT 2"):
            with self.subTest(sql=sql), tempfile.TemporaryDirectory() as folder:
                run = self.build_run(folder, queries=[{"key": "q1"}])
                (run / "queries/q1.sql").write_text(sql)
                with self.assertRaises(CollectionError):
                    collect_sql(run, factory(FakeDatabase({})))

        with tempfile.TemporaryDirectory() as folder:
            run = self.build_run(folder, queries=[{"key": "q1"}])
            with self.assertRaisesRegex(CollectionError, "不在manifest"):
                collect_sql(run, factory(FakeDatabase({})), only="missing")

    def test_record_type_and_flat_row_are_checked(self):
        for row, message in (
            ({"record_type": "asr"}, "record_type"),
            ({"record_type": "sample", "nested": {"x": 1}}, "扁平"),
        ):
            with self.subTest(row=row), tempfile.TemporaryDirectory() as folder:
                run = self.build_run(
                    folder, queries=[{"key": "q1", "record_type": "sample"}]
                )
                database = FakeDatabase({"SELECT 'q1' AS value": [row]})
                with self.assertRaisesRegex(CollectionError, message):
                    collect_sql(run, factory(database))

    def test_cli_module_defers_optional_driver_import(self):
        path = SKILL / "scripts/collect_sql.py"
        spec = importlib.util.spec_from_file_location("online_collect_sql", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.collect_from_environment))


if __name__ == "__main__":
    unittest.main()
