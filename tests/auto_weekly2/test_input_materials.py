"""输入准备规则的离线测试，不访问数据库。"""

import json
import tempfile
import unittest
from pathlib import Path

from apps.auto_weekly2.preprocessing.input_materials import (
    duration_bands,
    prepare_materials,
    sample_limit,
    tag_samples,
)


class InputMaterialTests(unittest.TestCase):
    def test_sample_limit_is_positive_integer(self):
        self.assertEqual(sample_limit(" 3 "), 3)
        for invalid in (0, -1, "1.5", "", True, None):
            with self.assertRaises(ValueError):
                sample_limit(invalid)
        calls = [dict(call_id=str(i), duration=11) for i in range(5)]
        rows = [
            dict(call_id=c["call_id"], tag_name="婚姻", tag_value="已婚") for c in calls
        ]
        self.assertEqual(len(tag_samples(calls, rows, 2)[0]["call_ids"]), 2)

    def test_duration_boundaries_and_empty_bins(self):
        values = [0, 10, 11, 30, 31, 60, 61, 180, 181, -1, None]
        self.assertEqual(
            list(duration_bands([dict(duration=v) for v in values]).values()),
            [2, 2, 2, 2, 1],
        )
        self.assertEqual(list(duration_bands([]).values()), [0] * 5)

    def test_tag_sampling_reuses_calls_and_keeps_empty_group(self):
        calls = [dict(call_id=f"{i:02}", duration=11) for i in range(12)] + [
            dict(call_id="short", duration=10)
        ]
        records = [
            dict(call_id=r["call_id"], tag_name=name, tag_value="有值")
            for name in ("A", "B")
            for r in calls[:-1]
        ]
        records += [dict(call_id="short", tag_name="C", tag_value="值")]
        groups = tag_samples(calls, records + records)
        self.assertEqual([g["candidate_calls"] for g in groups], [12, 12, 0])
        self.assertEqual(groups[0]["call_ids"], groups[1]["call_ids"])
        self.assertEqual(len(groups[0]["call_ids"]), 10)
        self.assertEqual(groups[2]["call_ids"], [])

    def test_prepare_preserves_sources_and_maps_multitask_segments(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            datasets = {
                "01_calls": [
                    dict(call_id="c", duration=11),
                    dict(call_id="missing", duration=11),
                ],
                "02_tag_records": [
                    dict(call_id=cid, account_id="a", tag_name="原名", tag_value="原值")
                    for cid in ("c", "missing")
                ],
                "02_tags": [
                    dict(account_id="a", tag_name="原名", tag_value="原值", count=2)
                ],
                "02_tag_coverage": [
                    dict(account_id="a", tag_name="原名", nonempty_calls=2)
                ],
                "03_details": [
                    dict(
                        call_id="c",
                        id=9,
                        type=2,
                        label_name="AI总结",
                        text_result="总结",
                    )
                ],
                "04_intent_samples": [],
                "05_speech_samples": [],
                "06_asr": [
                    dict(
                        call_id="c",
                        account_id="a",
                        id=i,
                        task_id=f"task{i}",
                        spk=1,
                        begin=0,
                        end=10,
                        text="相同原文",
                    )
                    for i in (1, 2)
                ],
            }
            for key, rows in datasets.items():
                (root / (key + ".jsonl")).write_text(
                    "".join(json.dumps(r) + "\n" for r in rows)
                )
            (root / "statistics.json").write_text(
                json.dumps(dict(funnel={}, intent={}))
            )
            (root / "manifest.json").write_text(
                json.dumps(dict(scope={"account_id": "a"}))
            )
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            out = prepare_materials(root)
            cases = json.loads((out / "案例文本.json").read_text())
            self.assertEqual(len(cases[0]["asr"]), 2)
            self.assertNotIn("task_id", cases[0]["asr"][0])
            self.assertEqual(cases[0]["details"][0]["text_result"], "总结")
            self.assertEqual(cases[1]["asr_status"], "missing")
            refs = json.loads((out / "来源映射.json").read_text())
            self.assertEqual(refs[0]["asr"][1]["task_id"], "task2")
            self.assertEqual(refs[0]["details"][0]["id"], 9)
            self.assertTrue(
                all((root / key).read_bytes() == value for key, value in before.items())
            )

            # 重建使用运行记录而非今天.env，N=1后只保留一个tag样本。
            (root / "manifest.json").write_text(
                json.dumps(
                    dict(scope={"account_id": "a"}, sampling={"tag_asr_samples": 1})
                )
            )
            prepare_materials(root)
            self.assertEqual(len(json.loads((out / "案例文本.json").read_text())), 1)
            scope = json.loads((out / "运行范围.json").read_text())
            self.assertIn("前1通", scope["rules"]["tag_sampling"])
