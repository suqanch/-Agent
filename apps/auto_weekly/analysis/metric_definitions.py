"""与 metrics.calculate 对应的显式指标定义；新增统计字段必须在此登记。"""

FEATURES = dict(
    zip(
        (
            "business_valid substantive sales service intent appointment_date appointment_slot "
            "customer_confirmed next_step concern service_mention competitor finance_mention "
            "replacement_mention speech_action quality_pass score refusal source_questioned "
            "delivery_risk referral emotion priority_pool customer_layer source appointment "
            "high_unlocked high_date_slot_unconfirmed"
        ).split(),
        (
            "业务有效通话 实质沟通 销售 服务 意向 预约日期 预约时段 客户确认 下一步安排 "
            "关注点 服务提及 竞品 金融提及 置换提及 话术动作 质检通过 评分 拒绝 "
            "来源质疑 交付风险 转介绍 情绪 优先池 客户分层 来源 预约锁定 "
            "高意向明确未锁定 高意向日期时段齐全但明确未确认"
        ).split(),
        strict=True,
    )
)
DISTRIBUTIONS = {
    "call_category": "原始通话分类",
    "analyze_status": "原始分析状态",
    "by_day": "通话日期",
    "by_hour": "通话小时",
    "duration_bands": "通话时长分段",
}
# 字段 -> (中文名称、计量单位、计算定义)。单位来自计算操作，不由后缀猜测。
FIELDS = {
    "calls": ("通话数", "通", "组内去重 call_id 数"),
    "denominator": ("分母通话数", "通", "本指标统计全集的去重 call_id 数"),
    "percent": ("通话占比", "%", "组内通话数 / 分母通话数 × 100"),
    "nonempty_calls": ("非空覆盖通话数", "通", "至少存在非空观测的去重通话数"),
    "coverage_percent": (
        "非空覆盖率",
        "%",
        "非空或已判断通话数 / 统计全集通话数 × 100",
    ),
    "missing_or_blank_calls": ("缺失或空白通话数", "通", "统计全集减去非空覆盖通话"),
    "blank_only_calls": ("仅空白观测通话数", "通", "存在观测但无非空观测的通话数"),
    "unknown_calls": ("未知通话数", "通", "统计全集内无法依据映射判断的通话数"),
    "judged_calls": ("已判断通话数", "通", "存在已确认映射取值且无单值冲突的通话数"),
    "conflict_calls": ("映射冲突通话数", "通", "单值特征命中多个映射输出的通话数"),
    "judgment_coverage_percent": (
        "质检判断覆盖率",
        "%",
        "有效范围内已判断质检通话数 / 业务有效通话数 × 100",
    ),
}
QUALITY_FIELDS = {
    "missing_or_blank_calls",
    "blank_only_calls",
    "unknown_calls",
    "conflict_calls",
    "invalid_or_missing_calls",
}
DURATION = {
    "valid_calls": ("时长有效通话数", "通", "时长为非负有限数值的通话数"),
    "invalid_or_missing_calls": (
        "时长无效或缺失通话数",
        "通",
        "总通话数减去时长有效通话数",
    ),
    "seconds": ("通话总时长", "秒", "非负有限时长之和"),
    "mean_seconds": ("平均通话时长", "秒", "非负有限时长之和 / 时长有效通话数"),
}
ASR = {
    "tagged_calls": "有允许非空标签的通话数",
    "candidate_calls": "有 ASR 候选的通话数",
    "eligible_calls": "满足样本核对条件的通话数",
    "selected_calls": "选中核对通话数",
    "analyzed_calls": "核对成功通话数",
    "failed_calls": "核对失败通话数",
    "pending_calls": "已入选但尚未完成分析的通话数",
    "unanalyzed_calls": "有标签但未成功核对通话数",
}
CROSS = {
    "calls": "分组通话数",
    "date_calls": "具备预约日期通话数",
    "slot_calls": "具备预约时段通话数",
    "confirmed_calls": "客户确认通话数",
    "date_slot_calls": "日期与时段交集通话数",
    "locked_calls": "日期时段客户确认交集通话数",
    "appointment_unknown_calls": "预约锁定未知通话数",
    "next_step_calls": "有下一步安排通话数",
    "next_step_unknown_calls": "下一步安排未知通话数",
    "high_calls": "高意向通话数",
}
CROSS_RATIOS = {
    "locked_percent": "locked_calls",
    "next_step_percent": "next_step_calls",
    "high_percent": "high_calls",
}
