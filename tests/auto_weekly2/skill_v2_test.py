"""发布ZIP的独立文件工作流测试，不连接内网。"""

import importlib.util
import json
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]


class SkillV2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        with ZipFile(ROOT / "dist/auto-weekly-report-v2.zip") as archive:
            archive.extractall(cls.base)
        cls.skill = cls.base / "auto-weekly-report-v2"
        spec = importlib.util.spec_from_file_location(
            "weekly_v2_workflow", cls.skill / "scripts/workflow.py"
        )
        cls.w = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.w)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_metrics(self):
        stats = self.w.statistics(
            dict(
                totalCallCount=4776,
                answeredCallCount=2838,
                totalCallDuration="44h57m19s",
                averageCallDuration=57.03,
                lowIntentCustomerCount=1194,
                durationDistributions=[
                    dict(rangeName=n, callCount=v)
                    for n, v in [
                        ("30秒以下", 1505),
                        ("30-60秒", 628),
                        ("60-120秒", 397),
                        ("120秒以上", 308),
                    ]
                ],
            )
        )
        self.assertEqual(stats["funnel"]["counts"], [4776, 2838, 1333])
        self.assertEqual(stats["duration_total_seconds"], 161839)
        self.assertEqual(stats["customer_metrics"]["lowIntentCustomerCount"], 1194)
        self.assertNotIn("intent", stats)
        self.assertIsNone(self.w.statistics({})["funnel"]["counts"][2])
        self.assertIsNone(
            self.w.statistics({"totalCallCount": 0})["funnel"]["overall_ratios"][0]
        )
        self.assertEqual(
            self.w.statistics({"totalCallCount": 1, "answeredCallCount": 2})["funnel"][
                "adjacent_conversion"
            ],
            [None, None],
        )

    def test_tag_intervals_and_sample_exclusion(self):
        routes = self.w.read(self.skill / "runtime/resources/topic_routes.json")

        def group(name, sample, values):
            return dict(
                labelName=name,
                callCount=10,
                isSample=sample,
                labelValueStats=[
                    dict(tagName=name, tagValue=v, callCount=1) for v in values
                ],
            )

        result, coverage, unknown = self.w.tag_statistics(
            [
                group("员工通话评分及分析依据", 0, ["一般(61.0)", "一般(62.0)"]),
                group("用户购买意向", 0, ["购买意向中(4.0)", "购买意向中(5.0)"]),
                group(
                    "用户购买预算",
                    0,
                    ["10000-15000(12000.0)", "10000-15000(15000.0)", "18000"],
                ),
                group("沟通占比", 1, ["员工65%、客户35%"]),
                group("用户姓名", 1, ["姓名"]),
            ],
            routes,
        )
        self.assertEqual([r["count"] for r in result["tags"]], [2, 2, 2])
        self.assertEqual(
            [r["tag_value"] for r in result["tags"]],
            ["一般", "购买意向中", "10000-15000"],
        )
        self.assertEqual(result["ungrouped"][0]["count"], 1)
        self.assertEqual(len(coverage), 3)
        self.assertEqual(unknown, [])
        self.assertNotIn("18000", json.dumps(result, ensure_ascii=False))
        self.assertNotIn("61.0", json.dumps(result, ensure_ascii=False))

    def test_direct_ingest_without_checks(self):
        w = self.w
        run = self.base / "direct"
        folder = run / "raw/q"
        folder.mkdir(parents=True)
        # 不要求回执；直接保留文件中的案例，不再复核SQL抽样条件。
        row = dict(
            call_id="c",
            duration=29,
            sample_kind="intent",
            sample_group="low",
            score="非数字",
            record_type="sample",
        )
        (folder / "part-0001.jsonl").write_text(json.dumps(row) + "\n")
        rows, selected = w.ingest(run, dict(key="q"))
        self.assertEqual(selected["c"]["score"], "非数字")
        self.assertEqual(rows[0]["duration"], 29)
        self.assertEqual(w.ingest(run, dict(key="empty")), ([], {}))

    def test_unpacked_pipeline(self):
        w = self.w
        run = self.base / "run"
        w.init(run)
        state = w.read(run / "manifest.json")
        for name, data in [
            ("overview", dict(totalCallCount=1, answeredCallCount=1)),
            ("labelValueStats", []),
        ]:
            w.write(run / "raw" / name / "response.json", dict(code=0, data=data))
        tag_query = next(q for q in state["queries"] if q["kind"] == "tag")
        for q in state["queries"]:
            rows = []
            if q == tag_query or (q["kind"], q.get("group")) == ("intent", "low"):
                base = dict(
                    account_id=state["scope"]["account_id"],
                    call_id="call",
                    duration=30,
                    start_time=state["scope"]["start"] + " 00:00:00",
                    sample_kind="tag",
                    sample_group=q["group"],
                    score=None,
                    positive_emotion=None,
                )
                rows = [dict(base, record_type="sample")]
                for i in (1, 2):
                    rows.append(
                        dict(
                            base,
                            record_type="asr",
                            asr_id=i,
                            task_id=str(i),
                            spk=1,
                            begin=0,
                            end=10,
                            asr_text="<原文>",
                        )
                    )
            folder = run / "raw" / q["key"]
            (folder / "part-0001.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
            )
        w.prepare(run)
        topic_files = [
            path
            for path in (run / "prepared/03-用户洞察").glob("*.json")
            if path.name != "索引.json" and w.read(path)["元数据"]["去重通话数"]
        ]
        self.assertEqual(len(topic_files), 1)
        self.assertIn("片段2", "\n".join(w.read(topic_files[0])["文本"]))
        self.assertEqual(len(w.read(run / "evidence/来源映射.json")[0]["asr"]), 2)
        for name in (
            "04-通话转化漏斗",
            "05-话术质量",
            "案例文本",
            "接口标签样本",
            "专题引用映射",
            "标签用途",
            "来源映射",
        ):
            self.assertFalse((run / "prepared" / (name + ".json")).exists())
        self.assertFalse((run / "model_inputs/引用目录.json").exists())
        self.assertIsNone(
            w.read(next((run / "prepared/03-用户洞察").glob("01-*.json")))["元数据"][
                "接口全量非空覆盖"
            ]["婚姻"]
        )
        spec = importlib.util.spec_from_file_location(
            "renderer", self.skill / "scripts/render_report.py"
        )
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        renderer.render(run)
        self.assertEqual(w.read(run / "manifest.json")["report_status"], "partial")
        for i in range(1, 7):
            (run / "chapters" / f"{i:02}.md").write_text("### 测试\n<原文>")
        renderer.render(run)
        self.assertEqual(w.read(run / "manifest.json")["report_status"], "complete")
        self.assertIn("&lt;原文&gt;", (run / "report.html").read_text())

        # 改材料上限不改范围；旧入口退出活动目录，来源和已写正文保留。
        old_scope = w.read(run / "manifest.json")["scope"]
        old_raw = (run / "raw" / tag_query["key"] / "part-0001.jsonl").read_bytes()
        w.write(run / "prepared/案例文本.json", [{"old": True}])
        with mock.patch.object(w.config, "AUTO_WEEKLY2_ASR_MAX_CHARS", 4):
            w.prepare(run)
        self.assertFalse((run / "prepared/案例文本.json").exists())
        self.assertEqual(len(list((run / "archive").rglob("案例文本.json"))), 1)
        self.assertEqual(w.read(run / "manifest.json")["scope"], old_scope)
        self.assertEqual(w.read(run / "manifest.json")["report_status"], "stale")
        rebuilt = w.read(topic_files[0])
        self.assertEqual(rebuilt["元数据"]["ASR截断通话数"], 1)
        self.assertIn("片段1", "\n".join(rebuilt["文本"]))
        self.assertNotIn("片段2", "\n".join(rebuilt["文本"]))
        self.assertEqual(
            (run / "raw" / tag_query["key"] / "part-0001.jsonl").read_bytes(), old_raw
        )
        self.assertTrue((run / "chapters/02.md").exists())

    def test_chart_branch_is_isolated_and_offline(self):
        w = self.w
        run = self.base / "chart-run"
        w.init(run)
        state = w.read(run / "manifest.json")
        routes = w.read(self.skill / "runtime/resources/topic_routes.json")
        tag_name = routes["统计用途"]["分布统计"][0]
        fixtures = {
            "2_1_1": [{"total_call_count": 100}],
            "2_2_1": [
                {
                    "answered_count": 80,
                    "call_in_count": 30,
                    "call_out_count": 50,
                }
            ],
            "business_pool": [{"business_calls": 50}],
            "3_1_1": [{"intentLevel": "HIGH", "cnt": 4}],
            "3_2_1": [{"wechat_count": 5}],
            "3_3_1": [{"intentLevel": "HIGH", "cnt": 3}],
            "3_4_1": [
                {
                    "range_name": "30-60秒",
                    "call_count": 20,
                    "high_intent_call_count": 2,
                    "medium_intent_call_count": 5,
                    "positive_call_count": 7,
                },
                {
                    "range_name": "零分母",
                    "call_count": 0,
                    "high_intent_call_count": 0,
                    "medium_intent_call_count": 0,
                    "positive_call_count": 0,
                },
            ],
            "3_5_1": [],
            "3_6_1": [
                {
                    "range_name": "超过十二个字的触达频次分类",
                    "customer_count": 10,
                    "call_count": 14,
                    "high_intent_cust_count": 1,
                    "medium_intent_cust_count": 3,
                    "positive_cust_count": 4,
                }
            ],
            "4_2_1": [
                {
                    "tag_name": tag_name,
                    "tag_value": "原值",
                    "call_count": 9,
                    "high_intent_call_count": 1,
                    "medium_intent_call_count": 2,
                    "positive_call_count": 3,
                }
            ],
            "4_3_1": [{"tag_name": tag_name, "call_count": 9}],
            "4_4_1": [
                {
                    "word": f"热词{i:02}",
                    "call_count": 20 - i,
                    "high_intent_call_count": 1,
                    "medium_intent_call_count": 2,
                    "positive_call_count": 3,
                }
                for i in range(15)
            ],
        }
        for query in state["queries"]:
            if query["kind"] != "chart":
                continue
            rows = fixtures[query["query_id"]]
            (run / "raw" / query["key"] / "part-0001.jsonl").write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                encoding="utf-8",
            )
        chart_queries = [q for q in state["queries"] if q["kind"] == "chart"]
        self.assertEqual(len(chart_queries), 12)
        for query in chart_queries:
            sql = (run / "queries" / (query["key"] + ".sql")).read_text()
            self.assertNotIn("%(", sql)
        self.assertIn("LIMIT 15", (run / "queries/chart-4_4_1.sql").read_text())
        charts = __import__("runtime.charts.render", fromlist=["render_charts"])
        output, status = charts.render_charts(run, routes)
        self.assertEqual(status["chart_status"], "partial")  # 3_5_1是显式空结果。
        self.assertFalse((run / "prepared").exists())
        data = w.read(run / "chart_data/datasets.json")
        self.assertFalse(data["retention"]["model_input"])
        self.assertEqual(
            data["datasets"]["duration_intent"]["rows"][0]["source"]["query_id"],
            "3_4_1",
        )
        self.assertIsNone(
            data["datasets"]["duration_intent"]["rows"][1]["positive_rate"]
        )
        self.assertEqual(len(data["datasets"]["keyword_intent"]["rows"]), 15)
        self.assertEqual(w.read(run / "manifest.json")["chart_status"], "partial")
        page = output.read_text(encoding="utf-8")
        self.assertIn("pageSize = 12", page)
        self.assertIn("rows.length > 6", page)
        self.assertNotIn('<script src="http', page)

    def test_topic_allocation_and_asr_limits(self):
        """五专题无重复、配额有效；保留完整前缀和原始引用编号。"""
        module = __import__(
            "runtime.preprocessing.topic_materials", fromlist=["assign_topics"]
        )
        cases = [
            dict(
                call_id=f"c{i:02}",
                tags=[],
                details=[],
                asr_status="available",
                asr=[
                    dict(segment_no=7, spk=1, begin=0, end=1, text="甲" * 900),
                    dict(segment_no=9, spk=2, begin=1, end=2, text="乙" * 700),
                    dict(segment_no=10, spk=1, begin=2, end=3, text="丙" * 20),
                ],
            )
            for i in range(30)
        ]
        speech = [dict(call_id=c["call_id"], sample_group="middle_high") for c in cases]
        groups = [
            dict(tag_name="婚姻", call_ids=[case["call_id"] for case in cases])
        ]
        out = self.base / "bounded-topics"
        refs = self.w.prepare_topics(
            out,
            groups,
            cases,
            [],
            speech,
            self.w.write,
            calls_per_topic=10,
            asr_max_chars=1500,
        )
        selected = [
            r["call_id"]
            for key, rows in refs.items()
            if key.startswith("05-")
            for r in rows
        ]
        self.assertEqual(len(selected), 30)
        self.assertEqual(len(set(selected)), 30)
        selected03 = [
            row["call_id"]
            for key, rows in refs.items()
            if key.startswith("03-")
            for row in rows
        ]
        self.assertEqual(len(selected03), 10)
        self.assertEqual(len(set(selected03)), 10)
        for p in (out / "05-话术分析").glob("0*.json"):
            data = self.w.read(p)
            self.assertLessEqual(data["元数据"]["去重通话数"], 10)
            self.assertEqual(
                data["元数据"]["ASR截断通话数"],
                data["元数据"]["去重通话数"],
            )
            self.assertEqual(data["元数据"]["每专题通话上限"], 10)
            for text in data["文本"]:
                self.assertIn("ASR已截断", text)
                self.assertIn("片段7", text)
                self.assertNotIn("片段9", text)
                self.assertNotIn("丙", text)
        self.assertEqual(len(cases[0]["asr"]), 3)  # 截取不修改完整内存材料。
        again = self.w.prepare_topics(
            out, groups, list(reversed(cases)), [], speech, self.w.write
        )
        self.assertEqual(refs, again)
        clipped = module.clip_asr(cases[0], 100)
        self.assertEqual(clipped["asr"], [])
        self.assertEqual(clipped["asr_status"], "truncated")
        self.assertEqual(clipped["asr_excerpt"]["original_segments"], 3)
        # 候选稀少的专题仍能取得唯一案例，空专题不借用无关材料。
        allocations = module.assign_topics([["a", "b"], ["a"], []], 1)
        self.assertEqual(allocations, [{"b"}, {"a"}, set()])

    def test_report_evidence_and_offline_resources(self):
        """从ZIP独立渲染：正文证据保留，分组单位准确，离线无外链资源。"""
        spec = importlib.util.spec_from_file_location(
            "renderer_evidence", self.skill / "scripts/render_report.py"
        )
        renderer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(renderer)
        run = self.base / "presentation"
        (run / "prepared").mkdir(parents=True)
        (run / "chapters").mkdir()
        self.w.write(run / "manifest.json", {})
        self.w.write(
            run / "prepared/运行范围.json",
            {
                "scope": {
                    "account_id": "测试账号",
                    "start": "2026-11-02",
                    "end": "2026-11-09",
                }
            },
        )
        stats = self.w.statistics(
            {
                "totalCallCount": 10,
                "answeredCallCount": 8,
                "lowIntentCustomerCount": 3,
                "mediumIntentCustomerCount": 2,
                "highIntentCustomerCount": 0,
                "durationDistributions": [
                    {"rangeName": name, "callCount": count}
                    for name, count in [
                        ("30秒以下", 5),
                        ("30-60秒", 1),
                        ("60-120秒", 1),
                        ("120秒以上", 1),
                    ]
                ],
            }
        )
        self.w.write(run / "prepared/统计.json", stats)
        long_label = "非常长的标签原值" * 20
        self.w.write(
            run / "prepared/02-标签统计分析.json",
            {
                "tags": [
                    {"tag_name": "评分", "tag_value": v, "count": c}
                    for v, c in [("一般", 3), (long_label, 0)]
                ],
                "coverage": [{"tag_name": "评分", "nonempty_calls": 3}],
            },
        )
        for chapter in range(1, 7):
            text = (
                f"核心判断{chapter}。\n\n### 证据\n"
                f"> 原话{chapter} <script>alert(1)</script>\n\n"
                f"来源：专题.json 通话1 片段2 00:01-00:03。\n\n"
                f"#### 建议改写\n建议{chapter}，仅供复盘。\n"
            )
            (run / "chapters" / f"{chapter:02}.md").write_text(text)
        renderer.render(run)
        page = (run / "report.html").read_text()
        md = (run / "report.md").read_text()

        class Document(HTMLParser):
            def __init__(self):
                super().__init__()
                self.elements, self.words = [], []

            def handle_starttag(self, tag, attrs):
                self.elements.append((tag, dict(attrs)))

            def handle_data(self, data):
                self.words.append(data)

        doc = Document()
        doc.feed(page)
        visible = "".join(doc.words)
        for chapter in range(1, 7):
            self.assertIn(f"原话{chapter} <script>alert(1)</script>", visible)
            self.assertIn(f"建议{chapter}，仅供复盘。", visible)
            self.assertIn(f"核心判断{chapter}", md)
        # P1主报告不再回退到旧标签长图和重复数据表；原数仍留prepared。
        self.assertNotIn(long_label, visible)
        self.assertNotIn("原值计数合计", visible)
        self.assertNotIn("不是去重通话数", visible)
        self.assertEqual(
            json.loads((run / "prepared/02-标签统计分析.json").read_text())["tags"][1][
                "tag_value"
            ],
            long_label,
        )
        self.assertNotIn("中意向客户：2 人", page)
        self.assertNotIn("高意向客户：0 人", page)
        self.assertIn("未提供", visible)
        self.assertIn("<h4>建议改写</h4>", page)
        self.assertFalse(
            any(tag in ("script", "link", "iframe", "img") for tag, _ in doc.elements)
        )
        ids = {attrs["id"] for _, attrs in doc.elements if "id" in attrs}
        self.assertTrue(
            all(attrs["href"][1:] in ids for tag, attrs in doc.elements if tag == "a")
        )
        for name in ("周报样例2.html", "周报样例3.html"):
            self.assertTrue((self.skill / "output-example" / name).is_file())

        # 缺失分母和非单调漏斗均须保留原数，不伪造百分比或修正计数。
        for data in (
            {},
            {"totalCallCount": 0, "answeredCallCount": 0},
            {"totalCallCount": 1, "answeredCallCount": 2},
        ):
            self.w.write(run / "prepared/统计.json", self.w.statistics(data))
            renderer.render(run)
            html = (run / "report.html").read_text()
            self.assertIn("不可计算", html)
            self.assertNotIn("NaN", html)
            self.assertNotIn("undefined", html)
            if data.get("answeredCallCount") == 2:
                self.assertIn("漏斗数量不单调", html)


if __name__ == "__main__":
    unittest.main()
