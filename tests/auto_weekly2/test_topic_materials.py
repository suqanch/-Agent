"""专题输入的边界测试：去重、来源保留、超长单通及重建稳定性。"""

import json
import tempfile
import unittest
from pathlib import Path

from apps.auto_weekly2.preprocessing.input_materials import write_json
from apps.auto_weekly2.preprocessing.topic_materials import prepare_topics


class TopicTests(unittest.TestCase):
    def test_routes_deduplicate_preserve_evidence_and_unknown_tags(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            groups = [
                dict(tag_name=n, call_ids=["c"])
                for n in ("用户核心诉求", "客户问题清单", "员工负向话术", "新增标签")
            ]
            case = dict(
                call_id="c",
                tags=[
                    dict(tag_name=n, tag_value="值")
                    for n in (
                        "用户核心诉求",
                        "客户问题清单",
                        "用户姓名",
                        "员工负向话术",
                    )
                ],
                details=[
                    dict(detail_no=1, type=2, label_name="客户意向", text_result="5"),
                    dict(
                        detail_no=2,
                        type=2,
                        label_name="沟通建议",
                        text_result="待核验建议",
                    ),
                ],
                asr=[
                    dict(segment_no=1, spk=1, begin=0, end=10, text="同一句"),
                    dict(segment_no=2, spk=1, begin=0, end=10, text="同一句"),
                ],
                asr_status="available",
            )
            coverage = [dict(tag_name=g["tag_name"], nonempty_calls=20) for g in groups]
            speech = [dict(call_id="c", sample_group="middle_high")]

            def run():
                prepare_topics(out, groups, [case], coverage, speech, write_json)

            run()
            unknown = json.loads((out / "标签用途.json").read_text())["unclassified"]
            self.assertEqual(unknown, [dict(tag_name="新增标签", coverage=20)])
            index = json.loads((out / "03-用户洞察/索引.json").read_text())
            topic = index[1]
            self.assertEqual(topic["通话数"], 1)
            payload = json.loads((out / "03-用户洞察" / topic["文件"]).read_text())
            self.assertEqual(set(payload), {"元数据", "文本"})
            self.assertEqual(payload["元数据"]["去重通话数"], 1)
            self.assertEqual(len(payload["文本"]), 1)
            self.assertEqual(payload["文本"][0].count("同一句"), 2)
            self.assertNotIn("用户姓名", str(payload["文本"]))
            self.assertNotIn("call_id", str(payload))
            self.assertEqual(payload["文本"][0].count("【通话1】"), 1)
            refs = json.loads((out / "专题引用映射.json").read_text())
            self.assertEqual(refs["03-用户洞察/" + topic["文件"]][0]["call_id"], "c")
            staff = json.loads((out / "05-话术分析/索引.json").read_text())
            review = json.loads((out / "05-话术分析" / staff[-1]["文件"]).read_text())
            self.assertIn("待核验建议", review["文本"][0])
            before = {p: p.read_bytes() for p in out.rglob("*.json")}
            run()
            self.assertTrue(all(p.read_bytes() == value for p, value in before.items()))
            # 即使没有样本，仍然各有五份完整专题输入，不残留旧批次。
            old = out / "05-话术分析/01-旧专题-批次01.json"
            old.write_text("{}")
            prepare_topics(out, [], [], coverage, [], write_json)
            self.assertFalse(old.exists())
            self.assertTrue((out / "archive/05-话术分析" / old.name).exists())
            self.assertEqual(len(list((out / "05-话术分析").glob("*.json"))), 6)
            empty = json.loads((out / "05-话术分析" / staff[0]["文件"]).read_text())
            self.assertEqual(empty["文本"], [])
            self.assertEqual(empty["元数据"]["文本字符数"], 0)

    def test_sixty_calls_are_one_complete_topic(self):
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            cases = [
                dict(
                    call_id=f"private-{i:03}",
                    tags=[],
                    details=[],
                    asr=[
                        dict(
                            segment_no=1, spk=1, begin=0, end=1, text="完整原文" * 1000
                        )
                    ],
                )
                for i in range(60)
            ]
            groups = [dict(tag_name="婚姻", call_ids=[c["call_id"] for c in cases])]
            prepare_topics(out, groups, cases, [], [], write_json, samples_per_tag=60)
            entry = json.loads((out / "03-用户洞察/索引.json").read_text())[0]
            payload = json.loads((out / "03-用户洞察" / entry["文件"]).read_text())
            self.assertEqual(payload["元数据"]["去重通话数"], 60)
            self.assertEqual(payload["元数据"]["每标签抽样上限"], 60)
            self.assertIn("【通话60】", payload["文本"][-1])
            self.assertEqual(len(payload["文本"]), 60)
            self.assertNotIn("private-", str(payload["文本"]))
            self.assertEqual(
                payload["元数据"]["文本字符数"], sum(len(t) for t in payload["文本"])
            )
