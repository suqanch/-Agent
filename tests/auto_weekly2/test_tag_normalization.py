"""第三次加工：数值边界、原分类保留及规范化后的通话去重。"""

import unittest

from apps.auto_weekly2.preprocessing.tag_normalization import normalize_tag
from apps.auto_weekly2.preprocessing.tag_policy import prepare_tag_statistics


class NormalizationTests(unittest.TestCase):
    def test_score_intent_and_budget(self):
        self.assertEqual(
            normalize_tag("员工通话评分及分析依据", "一般(61.0)"),
            ("员工通话等级", "一般"),
        )
        self.assertEqual(
            normalize_tag("员工通话评分及分析依据", "优秀（91.0）", "分数"),
            ("员工通话评分", 91),
        )
        # 标签“中(4)”不能用正式意向>=5规则改成低。
        self.assertEqual(
            normalize_tag("用户购买意向", "购买意向中(4.0)"), ("用户购买意向", "中")
        )
        self.assertEqual(
            normalize_tag("用户购买预算", "15000以上(150000.0)"),
            ("用户购买预算", 150000),
        )
        self.assertEqual(normalize_tag("用户购买预算", "6000"), ("用户购买预算", 6000))
        for name, value in [
            ("用户购买预算", "15000以上"),
            ("用户购买预算", "-1"),
            ("员工通话评分及分析依据", "优秀(101)"),
            ("用户购买意向", "购买意向高(11)"),
            ("用户购买预算", "15万元"),
        ]:
            with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                normalize_tag(name, value)

    def test_employee_share_variants_and_invalid(self):
        for value, expected in [
            ("员工65%、客户35%", 65),
            ("客户35%、员工65%", 65),
            ("客户100%", 0),
            ("员工100%", 100),
            ("员工占比约1%，客户占比约99%", 1),
            ("客户沟通占比约62.5%、员工沟通占比约37.5%", 37.5),
            ("员工发言占比约67%，客户发言占比约33%", 67),
        ]:
            self.assertEqual(
                normalize_tag("沟通占比", value), ("员工沟通占比", expected)
            )
        for value in [
            "员工70%、客户40%",
            "员工101%",
            "员工20%、员工30%",
            "未知",
            "员工50%、其他50%",
        ]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_tag("沟通占比", value)

    def test_normalize_before_distinct_call_count_and_exclude_duplicates(self):
        rows = [
            dict(call_id=cid, tag_name=n, tag_value=v)
            for cid, n, v in [
                ("a", "沟通占比", "员工65%、客户35%"),
                ("a", "沟通占比", "客户35%、员工65%"),
                ("b", "沟通占比", "员工约65%、客户约35%"),
                ("a", "员工通话评分及分析依据", "一般(61.0)"),
                ("a", "员工通话评分及分析依据", "一般(62.0)"),
                ("a", "员工通话时长有效性", "30秒以下"),
                ("a", "通话时段", "10:00-12:00"),
                ("a", "是否有效通话", "是"),
                ("a", "用户姓名", "某人"),
                ("b", "用户购买预算", "15000以上"),
            ]
        ]
        data = prepare_tag_statistics(rows)
        self.assertEqual(
            data["tags"],
            [
                dict(tag_name="员工沟通占比", tag_value=65, count=2),
                dict(tag_name="员工通话等级", tag_value="一般", count=1),
            ],
        )
        self.assertEqual(data["preprocessing"]["invalid_values"][0]["calls"], 1)
        self.assertNotIn("用户姓名", str(data))
