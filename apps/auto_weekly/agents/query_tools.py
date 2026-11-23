"""报告智能体的范围内只读 SQL 校验、执行、预算与证据索引。"""

import asyncio
import json
import threading
from datetime import datetime
from typing import Any

import sqlglot
from sqlglot import exp

from apps.auto_weekly.analysis.query_evidence import query_evidence
from apps.auto_weekly.common.definitions import DETAIL_LABELS, TAGS
from apps.auto_weekly.common.files import serialize
from apps.auto_weekly.data.snapshot import scope_sql

FIELDS = {
    "calls": "id call_id start_time end_time duration time_period call_type account_id app_id industry call_category analyze_status use_recommend update_time".split(),
    "tags": "id call_id tag_name tag_value".split(),
    "details": "id call_id type label_name text_result".split(),
}
# A positive node allowlist: unknown SQL syntax is rejected, never passed through.
NODES = set(
    "Select Column Identifier Table TableAlias From Join Where Group Having Order Ordered Limit Literal Star Alias Distinct And Or Not Paren EQ NEQ GT GTE LT LTE Is Null Boolean In Between Like Add Sub Mul Div Mod Neg Count Sum Avg Min Max Round Date Hour Coalesce Nullif If Case When TsOrDsToDate".split()
)


def compile_query(sql, scope):
    """校验模型 SQL 并为逻辑表注入范围限制。

    调用：agents.query_tools。
    输入：sql 为待执行或编译的 SQL；scope 为租户、时间和可选业务过滤范围。
    输出：实际 SQL、绑定参数和结果行数上限。
    """
    if "__scoped_table_" in sql:
        raise ValueError("保留标识符")
    trees = sqlglot.parse(sql, read="mysql")
    if len(trees) != 1 or not isinstance(trees[0], exp.Select):
        raise ValueError("只允许单条 SELECT")
    tree = trees[0]
    if len(list(tree.find_all(exp.Select))) != 1:
        raise ValueError("不允许子查询")
    for node in tree.walk():
        if type(node).__name__ not in NODES or node.comments:
            raise ValueError("不支持的 SQL 语法或注释")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise ValueError("不允许 SELECT *")
    tables = list(tree.find_all(exp.Table))
    if not tables:
        raise ValueError("需要允许的表")
    aliases = {}
    for table in tables:
        if table.name not in FIELDS or table.db or table.catalog:
            raise ValueError("表不在允许范围")
        alias = table.alias_or_name
        if alias in aliases:
            raise ValueError("重复表别名")
        aliases[alias] = table.name
    projected = {a.alias for a in tree.expressions if isinstance(a, exp.Alias)}
    for col in tree.find_all(exp.Column):
        if col.db or col.catalog:
            raise ValueError("不允许限定数据库字段")
        if col.table:
            if col.table not in aliases or col.name not in FIELDS[aliases[col.table]]:
                raise ValueError("字段不在允许范围")
        elif col.name not in projected and not any(
            col.name in FIELDS[t] for t in aliases.values()
        ):
            raise ValueError("字段不在允许范围")
    limit = tree.args.get("limit")
    if limit and (
        not isinstance(limit.expression, exp.Literal)
        or not limit.expression.is_int
        or int(limit.expression.this) < 1
    ):
        raise ValueError("LIMIT 无效")
    requested = int(limit.expression.this) if limit else 200
    tree = tree.limit(min(requested, 200) + 1)
    # Model SQL is AST-generated and then percent-escaped before DB-API binding.
    # Scoped fragments are program-owned and carry their own bound parameters.
    slots, params = {}, []
    where, scope_params = scope_sql(scope)
    for index, table in enumerate(list(tree.find_all(exp.Table))):
        logical, alias = table.name, table.alias_or_name
        fields = FIELDS[logical]
        if logical == "calls":
            fragment = (
                "SELECT "
                + ",".join("m.`" + f + "`" for f in fields)
                + " FROM call_record_analyze_result m WHERE "
                + where
            )
            bound = scope_params
        else:
            physical, prefix, key, allowed = (
                ("call_tag_detail", "t", "tag_name", TAGS)
                if logical == "tags"
                else (
                    "call_record_analyze_result_detail",
                    "d",
                    "label_name",
                    DETAIL_LABELS,
                )
            )
            fragment = (
                "SELECT "
                + ",".join(prefix + ".`" + f + "`" for f in fields)
                + " FROM "
                + physical
                + " "
                + prefix
                + " JOIN call_record_analyze_result m ON m.call_id="
                + prefix
                + ".call_id WHERE "
                + where
                + " AND "
                + prefix
                + "."
                + key
                + " IN ("
                + ",".join(["%s"] * len(allowed))
                + ")"
            )
            bound = scope_params + allowed
        slot = "__scoped_table_" + str(index) + "__"
        slots[slot] = "(" + fragment + ")"
        table.replace(
            exp.Table(
                this=exp.to_identifier(slot),
                alias=exp.TableAlias(this=exp.to_identifier(alias)),
            )
        )
        params.extend(bound)
    compiled = tree.sql(dialect="mysql").replace("%", "%%")
    for slot, fragment in slots.items():
        compiled = compiled.replace(slot, fragment)
    return compiled, tuple(params), min(requested, 200)


class QueryTools:
    """执行范围内只读 SQL，并维护预算、查询记录和数值证据。"""

    def __init__(self, source):
        """初始化实例并保存配置、运行状态及依赖。

        调用：实例创建时调用。
        输入：source 为持有范围、连接和运行状态的数据源。
        输出：无；设置实例属性。
        """
        self.source = source
        self.records = []
        self.lock = threading.Lock()

    def describe_analysis_schema(self) -> dict:
        """向报告智能体说明允许查询的表、字段及范围。

        调用：报告 Agent 注册的工具，或其内部查询包装。
        输入：无。
        输出：包含逻辑表、范围、映射和剩余次数的字典。
        约束：Return permitted logical tables, fields, scope and confirmed metric rules.
        """
        return dict(
            tables=FIELDS,
            scope=self.source.scope,
            mapping=self.source.mapping,
            joins="calls.call_id = tags.call_id = details.call_id; use COUNT(DISTINCT calls.call_id) to avoid multiplication",
            remaining=6 - len(self.records),
        )

    async def query_analysis(self, sql: str, purpose: str) -> dict:
        """异步执行有次数限制的范围内只读查询。

        调用：报告 Agent 注册的工具，或其内部查询包装。
        输入：sql 为待执行或编译的 SQL；purpose 为本次追加查询的业务目的。
        输出：查询记录字典，包含状态与剩余次数。
        约束：Execute a scoped read-only aggregate SELECT; query attempts are limited to six.
        """
        worker = getattr(self.source, "worker", None)
        if worker is not None:
            record = await worker.call(lambda: self._query(sql, purpose))
        else:
            record = await asyncio.to_thread(self._query, sql, purpose)
        # 发布检查点只在等待查询完成后执行；取消时不接收迟到结果。
        if self.source.checkpoint:
            self.source.checkpoint()
        return record

    def _query(self, sql, purpose):
        """串行校验并执行查询，记录预算及异常。

        调用：报告 Agent 注册的工具，或其内部查询包装。
        输入：sql 为待执行或编译的 SQL；purpose 为本次追加查询的业务目的。
        输出：查询记录字典；消耗查询次数并可能保存检查点。
        """
        with self.lock:
            budget = getattr(self.source, "budget", None)
            if budget is not None:
                budget.check()
            if self.source.disconnected:
                return {"status": "failed", "reason": "连接已中断，停止查询"}
            if len(self.records) >= 6:
                self.source.incomplete = True
                return {
                    "status": "rejected",
                    "reason": "查询预算已耗尽",
                    "remaining": 0,
                }
            record: dict[str, Any] = dict(
                id="Q%03d" % (len(self.records) + 1),
                sql=sql,
                purpose=purpose,
                queried_at=datetime.now().astimezone().isoformat(),
                status="rejected",
                code="SQL_REJECTED",
            )
            self.records.append(record)
            try:
                compiled, params, limit = compile_query(sql, self.source.scope)
            except Exception:
                record["reason"] = "SQL 不符合允许的语法、表或字段范围"
            else:
                try:
                    record["executed_sql"] = compiled
                    self.source.count += 1
                    with self.source.connection.cursor() as cursor:
                        cursor.execute(compiled, params)
                        rows = cursor.fetchmany(limit + 1)
                    encoded = json.dumps(rows, ensure_ascii=False, default=serialize)
                    if len(rows) > limit or len(encoded.encode()) > 32768:
                        record.update(
                            status="truncated",
                            code="SQL_TRUNCATED",
                            reason="结果过大，请缩小范围或聚合；不可作为正式数值证据",
                        )
                    else:
                        record.update(
                            status="success",
                            code="SQL_SUCCESS",
                            rows=json.loads(encoded),
                        )
                except Exception:
                    record.update(
                        status="failed",
                        code="SQL_EXECUTION_FAILED",
                        reason="查询执行失败；未返回原始异常",
                    )
                    # Connection loss must not be followed by an implicit reconnect.
                    if not getattr(self.source.connection, "open", True):
                        self.source.disconnected = True
            self.source.incomplete |= record["status"] != "success"
            evidence, unavailable = query_evidence(record, self.source.scope)
            record["unavailable_metrics"] = unavailable
            return dict(
                record,
                remaining=6 - len(self.records),
                evidence=list(evidence.values()),
            )

    def evidence(self):
        """将完整成功的追加查询数值登记为报告依据。

        调用：reporting.weekly。
        输入：无。
        输出：以 Q 编号和结果路径为键的证据字典。
        """
        catalog = {}
        for record in self.records:
            entries, _ = query_evidence(record, self.source.scope)
            catalog.update(entries)
        return catalog
