"""显式跨租户分布发现。"""

from apps.auto_weekly.data.sql_loader import load_sql


def discover_tenants(runner, start=None, end=None):
    """查询租户分布与可用时间范围。

    调用：reporting.cli。
    输入：runner 为固定查询执行与记录器；start 为包含的起始时间；end 为不包含的结束时间。
    输出：包含范围、查询记录和状态的发现结果字典。
    """
    scope = load_sql("filters/period.sql" if start else "filters/all.sql")
    params = (start, end) if start else ()
    runner.query(
        "tenants.summary",
        load_sql("discovery/tenant_distribution.sql", scope=scope),
        params,
    )
    for field in ("industry", "analyze_status"):
        runner.query(
            "tenants." + field,
            load_sql(
                "discovery/tenant_group_distribution.sql",
                scope=scope,
                field="m." + field,
            ),
            params,
        )
    return {
        "scope": {
            "mode": "cross_tenant_aggregate_discovery",
            "start_inclusive": start,
            "end_exclusive": end,
            "timezone": "Asia/Shanghai",
            "time_range": "specified_period" if start else "all_available_history",
        },
        "status": "partial"
        if any(q["status"] != "success" or q["truncated"] for q in runner.evidence)
        else "success",
        "queries": runner.evidence,
        "issues": [],
        "limitations": [
            "显式汇总当前账号可读取的所有租户；不读取通话正文、姓名或号码。",
            "无日期时统计全部历史；有日期时按北京时间解释 start_time，左闭右开。",
            "NULL 和空租户单独保留；无通话记录的租户不出现。",
            "分析状态为当前快照；每项查询超过 500 行时标记截断。",
            "行业值和目标租户需人工确认，不自动选择。",
        ],
    }
