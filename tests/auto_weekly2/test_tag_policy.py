"""验证用途分类不丢案例原文，不把长文本和姓名当作分布统计。"""

import unittest

from apps.auto_weekly2.preprocessing.input_materials import tag_samples
from apps.auto_weekly2.preprocessing.tag_policy import (
    aggregate_tags,
    chapter_statistics,
    usable_records,
)


class TagPolicyTests(unittest.TestCase):
    def test_multi_value_coverage_narrative_and_name(self):
        records = [
            dict(call_id=cid, tag_name=name, tag_value=value)
            for cid, name, value in [
                ("c", "婚姻", "已婚"),
                ("c", "婚姻", "未婚"),
                ("c", "婚姻", "已婚"),
                ("d", "婚姻", "已婚"),
                ("c", "员工话术优化建议", "长建议原文"),
                ("c", "用户姓名", "某人"),
                ("c", "新增标签", "未分类原值"),
            ]
        ]
        counts, coverage = aggregate_tags(records)
        self.assertEqual(
            counts,
            [
                dict(tag_name="婚姻", tag_value="已婚", count=2),
                dict(tag_name="婚姻", tag_value="未婚", count=1),
            ],
        )
        self.assertNotIn("用户姓名", str(coverage))
        chapter = chapter_statistics(counts, coverage)
        self.assertEqual(chapter["coverage"], [dict(tag_name="婚姻", nonempty_calls=2)])
        self.assertIn("长建议原文", str(usable_records(records)))
        groups = tag_samples([dict(call_id="c", duration=11)], records)
        names = {g["tag_name"] for g in groups}
        self.assertNotIn("用户姓名", names)
        self.assertIn("员工话术优化建议", names)
        self.assertIn("新增标签", names)
