"""成功 SQL 的可引用结果定义；查询目的和列别名不构成业务指标口径。"""

import math

import sqlglot
from sqlglot import exp


def query_evidence(record, scope):
    """由成功查询及范围构建证据；调用：QueryTools；返回证据目录和不可用字段。"""
    if record["status"] != "success":
        return {}, []
    tree = sqlglot.parse_one(record["sql"], read="mysql")
    definitions = {}
    for projected in tree.expressions:
        expression = projected.this if isinstance(projected, exp.Alias) else projected
        key = projected.alias_or_name or expression.sql(dialect="mysql")
        unit = None
        if isinstance(expression, exp.Count):
            unit = "条"
            columns = list(expression.find_all(exp.Column))
            tables = list(tree.find_all(exp.Table))
            aliases = {t.alias_or_name: t.name for t in tables}
            call_column = bool(columns) and all(
                c.name == "call_id"
                and (
                    aliases.get(c.table) == "calls"
                    if c.table
                    else len(tables) == 1 and tables[0].name == "calls"
                )
                for c in columns
            )
            if (call_column and isinstance(expression.this, exp.Distinct)) or (
                len(tables) == 1
                and tables[0].name == "calls"
                and isinstance(expression.this, exp.Star)
            ):
                unit = "通"
        elif isinstance(expression, (exp.Sum, exp.Avg, exp.Min, exp.Max)):
            if (
                isinstance(expression.this, exp.Column)
                and expression.this.name == "duration"
            ):
                unit = "秒"
        elif isinstance(expression, exp.Column) and expression.name == "duration":
            unit = "秒"
        if unit:
            definitions[key] = (unit, expression.sql(dialect="mysql"))
    catalog, unavailable = {}, []
    for i, row in enumerate(record["rows"]):
        for key, value in row.items():
            if type(value) not in (int, float) and value is not None:
                continue
            ref = (
                record["id"]
                + "/rows/"
                + str(i)
                + "/"
                + key.replace("~", "~0").replace("/", "~1")
            )
            if value is None:
                unavailable.append(
                    dict(
                        ref=ref,
                        value=None,
                        status="missing_data",
                        reason="SQL 结果为空",
                    )
                )
                continue
            if key not in definitions or not math.isfinite(value):
                unavailable.append(
                    dict(
                        ref=ref,
                        value=None,
                        status="undefined",
                        reason="查询表达式无法确认计量单位",
                    )
                )
                continue
            unit, expression = definitions[key]
            catalog[ref] = dict(
                ref=ref,
                kind="metric",
                group="queries",
                path=ref,
                value=value,
                name="成功查询结果：" + expression,
                unit=unit,
                status="supported",
                definition="本次范围内执行 SQL 表达式 " + expression,
                scope=scope,
                limitations="仅支持 SQL 字面计算；目的和别名不确认业务口径；关联可能重复计数。",
                context=dict(
                    sql=record["sql"],
                    purpose=record["purpose"],
                    row=row,
                    field=key,
                    queried_at=record["queried_at"],
                ),
            )
    return catalog, unavailable
