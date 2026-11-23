"""离线交接、边界和解压包验证；不代表真实MySQL执行。"""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


class OnlineSkillTest(unittest.TestCase):
    def test_isolated_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with ZipFile(ROOT / "dist/auto-weekly-report-v2-online.zip") as z:
                z.extractall(base)
            skill = base / "auto-weekly-report-v2-online"
            run = base / "run"

            def command(action, *extra):
                return subprocess.run(
                    [
                        sys.executable,
                        str(skill / "scripts/workflow.py"),
                        action,
                        "--run-dir",
                        str(run),
                        *extra,
                    ],
                    capture_output=True,
                    text=True,
                )

            self.assertEqual(command("init").returncode, 0)
            self.assertNotEqual(command("prepare").returncode, 0)

            def save(key, data):
                p = run / "raw" / key / "part-0001.jsonl"
                p.write_text(
                    "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data)
                )

            save(
                "4_1_1",
                [dict(label_name="性别", call_count=2, bucket_count=2, avg_len=1)],
            )
            save("1_2_1", [])
            self.assertEqual(command("expand-queries").returncode, 0)
            self.assertNotEqual(command("prepare").returncode, 0)
            state = json.loads((run / "manifest.json").read_text())
            for q in state["queries"]:
                if not list((run / "raw" / q["key"]).glob("part-*")):
                    save(q["key"], [])
            save("2_1_1", [dict(total_call_count=8)])
            save(
                "2_2_1",
                [
                    dict(
                        analyze_call_count=6,
                        answered_count=5,
                        total_seconds="120",
                        call_in_count=1,
                        call_out_count=5,
                    )
                ],
            )
            save("business_pool", [dict(business_calls=3)])
            sample_key = next(q["key"] for q in state["queries"] if q["kind"] == "tag")
            save(
                sample_key,
                [
                    dict(record_type="sample", call_id="case1", duration=20),
                    dict(
                        record_type="asr",
                        call_id="case1",
                        asr_id=1,
                        task_id="t1",
                        spk=1,
                        begin=0,
                        end=100,
                        asr_text="相同原文",
                    ),
                    dict(
                        record_type="asr",
                        call_id="case1",
                        asr_id=2,
                        task_id="t2",
                        spk=1,
                        begin=0,
                        end=100,
                        asr_text="相同原文",
                    ),
                ],
            )
            save("3_1_1", [dict(intentLevel="LOW", cnt=2)])
            save(
                "3_6_1", [dict(range_name="多次回访", customer_count=2, call_count="3")]
            )
            save("4_2_1", [dict(tag_name="性别", tag_value="男", call_count=2)])
            save("4_3_1", [dict(tag_name="性别", call_count=2)])
            result = command("prepare")
            self.assertEqual(result.returncode, 0, result.stderr)
            cases = json.loads((run / "prepared/案例文本.json").read_text())
            self.assertEqual(len(cases[0]["asr"]), 2)
            stats = json.loads((run / "prepared/统计.json").read_text())
            self.assertEqual(stats["funnel"]["counts"], [8, 5, 3])
            self.assertEqual(stats["duration_average_seconds"], 20)
            self.assertIsNone(stats["customer_metrics"]["employeeCount"])
            self.assertTrue((run / "prepared/chart_data.json").is_file())
            chart = json.loads((run / "prepared/chart_data.json").read_text())
            self.assertEqual(
                chart["datasets"]["touch_intent"]["rows"][0]["call_count"], 3
            )
            self.assertTrue((skill / "assets/vendor/chart-4.4.1.umd.min.js").is_file())
            self.assertTrue((skill / "assets/vendor/Chart.js-LICENSE.md").is_file())
            for key in [
                "01-经营总览",
                "02-标签统计分析",
                "03-用户洞察",
                "04-通话转化漏斗",
                "05-话术质量",
                "06-决策建议",
            ]:
                result = command("chart-config", "--chapter", key[:2])
                self.assertEqual(result.returncode, 0, result.stderr)
                config = json.loads((run / "charts" / f"{key[:2]}.json").read_text())
                markers = "\n\n".join(
                    "<!-- chart:" + s["id"] + " -->" for s in config["charts"]
                )
                (run / "chapters" / f"{key[:2]}.md").write_text(
                    "### 离线样稿\n\n特殊字符 < &，中文。\n" + markers
                )
            result = command("render")
            self.assertEqual(result.returncode, 0, result.stderr)
            html = (run / "report.html").read_text()
            self.assertNotIn("来源：overview", html)
            self.assertIn("中文", html)
            self.assertIn("Chart.js v4.4.1", html)
            self.assertNotIn("<script src=", html)
            self.assertNotIn("request.json", [p.name for p in run.iterdir()])

    def test_extracted_retry_module_uses_only_standard_library(self):
        with tempfile.TemporaryDirectory() as folder:
            with ZipFile(ROOT / "dist/auto-weekly-report-v2-online.zip") as archive:
                archive.extractall(folder)
            script = (
                Path(folder) / "auto-weekly-report-v2-online/scripts/data_policy.py"
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    """
import asyncio, runpy, sys
from unittest.mock import AsyncMock, patch
module = runpy.run_path(sys.argv[1])
async def main():
    execute = AsyncMock(side_effect=[TimeoutError('offline'), {'reused': True}])
    with patch('asyncio.sleep', new_callable=AsyncMock) as sleep:
        result = await module['export']('q', execute, lambda event: None)
    assert result['reused'] and execute.await_count == 2
    sleep.assert_awaited_once_with(5)
asyncio.run(main())
""",
                    str(script),
                ],
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_business_pool_boundary(self):
        db = sqlite3.connect(":memory:")
        db.execute("ATTACH ':memory:' AS cop_aisalesassist")
        db.execute(
            "CREATE TABLE cop_aisalesassist.call_record_analyze_result(account_id,call_id,start_time,duration,call_category)"
        )
        fixtures = [
            (0, "sales"),
            (10, "sales"),
            (11, "sales"),
            (11, "invalid"),
            (11, "internal"),
            (None, "sales"),
            (11, None),
        ]
        db.executemany(
            "INSERT INTO cop_aisalesassist.call_record_analyze_result VALUES(?,?,?,?,?)",
            [("a", str(i), "2026-11-03", d, c) for i, (d, c) in enumerate(fixtures)],
        )
        sql = (
            ROOT / "skills/auto-weekly-report-v2-online/sql/online/business_pool.sql"
        ).read_text()
        for key, value in [
            ("account_id", "'a'"),
            ("start", "'2026-11-02'"),
            ("end", "'2026-11-09'"),
        ]:
            sql = sql.replace("%(" + key + ")s", value)
        self.assertEqual(db.execute(sql).fetchone()[0], 1)
        db.close()


if __name__ == "__main__":
    unittest.main()
