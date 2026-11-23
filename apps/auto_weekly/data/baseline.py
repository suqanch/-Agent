"""固定 SQL 基础预览：结构核对、聚合查询与可读结果保存。"""

import json
import re
from datetime import datetime

from apps.auto_weekly.common.definitions import TAGS
from apps.auto_weekly.common.files import serialize
from apps.auto_weekly.common.paths import PROJECT_ROOT
from apps.auto_weekly.data.sql_loader import load_sql

TABLES = (
    "call_record_analyze_result",
    "call_record_analyze_result_detail",
    "call_tag_detail",
)


class Runner:
    """执行固定查询并保存可追溯的查询记录。"""

    def __init__(self, connection, directory):
        """初始化实例并保存配置、运行状态及依赖。

        调用：实例创建时调用。
        输入：connection 为现有数据库连接；directory 为输出目录。
        输出：无；设置实例属性。
        """
        self.connection, self.directory = connection, directory
        self.evidence = []

    def query(self, name, sql, params=()):
        """执行固定查询并记录结果、失败或截断信息。

        调用：data.baseline、data.discovery。
        输入：name 为查询、数据集或业务特征名称；sql 为待执行或编译的 SQL；params 为SQL 绑定参数。
        输出：查询记录字典；追加证据记录并保存查询日志。
        """
        record = {
            "id": name,
            "sql": sql,
            "parameters": params,
            "queried_at": datetime.now().astimezone().isoformat(),
        }
        try:
            with self.connection.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchmany(501)
            record.update(status="success", rows=rows[:500], truncated=len(rows) > 500)
        except Exception as exc:
            # Raw database errors may contain values; only retain an error code.
            code = (
                exc.args[0] if exc.args and isinstance(exc.args[0], int) else "unknown"
            )
            record.update(status="failed", error_code=code, rows=None, truncated=False)
        self.evidence.append(record)
        with (self.directory / "queries.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(record, ensure_ascii=False, default=serialize) + "\n")
        return record


def expected_schema():
    """从数据库笔记提取预期表结构。

    调用：data.baseline。
    输入：无。
    输出：按表名组织的字段、索引及定义字典。
    """
    notes = PROJECT_ROOT / "汽车周报进度/通话数据库笔记.md"
    text = notes.read_text(encoding="utf-8")
    expected = {}
    for table in TABLES:
        match = re.search(r"CREATE TABLE `" + table + r"` \((.*?)\) ENGINE", text, re.S)
        if not match:
            raise ValueError("笔记缺少建表定义：" + table)
        expected[table] = {
            "columns": re.findall(r"^\s*`([^`]+)`", match[1], re.M),
            "indexes": {},
            "definitions": dict(
                re.findall(r"^\s*`([^`]+)`\s+(.+?)(?:,)?$", match[1], re.M)
            ),
        }
        for line in match[1].splitlines():
            idx = re.search(
                r"(PRIMARY KEY|(?:UNIQUE )?KEY `([^`]+)`)\s*\((.*?)\)", line
            )
            if idx:
                expected[table]["indexes"][idx[2] or "PRIMARY"] = re.findall(
                    r"`([^`]+)`", idx[3]
                )
    return expected


def check_schema(runner, database):
    """比较实际数据库与笔记中的预期结构。

    调用：data.baseline。
    输入：runner 为固定查询执行与记录器；database 为数据库名称。
    输出：结构问题列表；通过 runner 记录查询。
    约束：Compare the three actual table definitions with the supplied notes.
    """
    findings = []
    checks = {}
    expected = expected_schema()
    for table in TABLES:
        columns = runner.query(
            "schema." + table, load_sql("schema/schema_columns.sql"), (database, table)
        )
        indexes = runner.query(
            "indexes." + table, load_sql("schema/schema_indexes.sql"), (database, table)
        )
        actual = {r["COLUMN_NAME"] for r in columns["rows"] or []}
        actual_indexes = {}
        for row in indexes["rows"] or []:
            actual_indexes.setdefault(row["INDEX_NAME"], []).append(row["COLUMN_NAME"])
        checks[table] = {
            "missing_columns": sorted(set(expected[table]["columns"]) - actual),
            "extra_columns": sorted(actual - set(expected[table]["columns"])),
            "field_definitions": {
                r["COLUMN_NAME"]: {
                    "note": expected[table]["definitions"].get(r["COLUMN_NAME"]),
                    "actual": r,
                }
                for r in columns["rows"] or []
            },
            "index_differences": {
                name: {"expected": cols, "actual": actual_indexes.get(name)}
                for name, cols in expected[table]["indexes"].items()
                if actual_indexes.get(name) != cols
            },
        }
        if (
            columns["status"] != "success"
            or not actual
            or checks[table]["missing_columns"]
        ):
            findings.append("表缺失、不可读取或缺少笔记字段：" + table)
    return checks, findings


def query_overview(runner, tenant, start, end, scope, params):
    """查询通话总览、时间与行业分布。

    调用：data.baseline。
    输入：runner 为固定查询执行与记录器；tenant 为租户标识；start 为包含的起始时间；end 为不包含的结束时间；scope 为租户、时间和可选业务过滤范围；params 为SQL 绑定参数。
    输出：无；向 runner 追加查询结果。
    约束：Run range discovery and the overview using the original filter scopes.
    """
    runner.query("available_time", load_sql("discovery/available_time.sql"), (tenant,))
    runner.query(
        "industry.discovery",
        load_sql(
            "discovery/industry_discovery.sql", scope=load_sql("filters/tenant.sql")
        ),
        (tenant, start, end),
    )
    runner.query("summary", load_sql("calls/summary.sql", scope=scope), params)
    # This fixed list is the only source of dynamic SQL grouping expressions.
    for field in (
        "DATE(m.start_time)",
        "industry",
        "account_id",
        "app_id",
        "call_category",
        "analyze_status",
    ):
        expr = field if field.startswith("DATE") else "m." + field
        runner.query(
            "distribution." + field,
            load_sql("calls/distribution.sql", scope=scope, field=expr),
            params,
        )


def query_coverage(runner, scope, params):
    """查询标签和分析数据的覆盖情况。

    调用：data.baseline。
    输入：runner 为固定查询执行与记录器；scope 为租户、时间和可选业务过滤范围；params 为SQL 绑定参数。
    输出：无；向 runner 追加查询结果。
    约束：Count existence per call, for all calls and successful calls separately.
    """
    for name in ("detail", "nonempty_detail", "tag"):
        for success_only in (False, True):
            success_filter = load_sql("filters/success.sql") if success_only else ""
            runner.query(
                f"coverage.{name}.success_only={success_only}",
                load_sql(
                    ("tags/" if name == "tag" else "analysis/")
                    + f"coverage_{name}.sql",
                    scope=scope,
                    success_filter=success_filter,
                ),
                params,
            )


def query_labels_and_tags(runner, scope, params):
    """查询标签与明细的取值分布。

    调用：data.baseline。
    输入：runner 为固定查询执行与记录器；scope 为租户、时间和可选业务过滤范围；params 为SQL 绑定参数。
    输出：无；向 runner 追加查询结果。
    约束：List existing labels and the selected business tag values.
    """
    runner.query(
        "detail.labels", load_sql("analysis/detail_labels.sql", scope=scope), params
    )
    runner.query("tag.names", load_sql("tags/tag_names.sql", scope=scope), params)
    for tag in TAGS:
        # tag_name appears before scope placeholders in the coverage template.
        runner.query(
            "tag.coverage." + tag,
            load_sql("tags/tag_coverage.sql", scope=scope),
            (tag,) + params,
        )
        runner.query(
            "tag.values." + tag,
            load_sql("tags/tag_values.sql", scope=scope),
            params + (tag,),
        )


def calculate_percentages(evidence):
    """为基础查询结果补充通话占比。

    调用：data.baseline。
    输入：evidence 为待补充比例的查询记录列表。
    输出：无；原地更新 evidence 中的记录。
    约束：Derive percentages from successful query results without another query.
    """
    # Derive percentages only for complete, successful results.
    for record in evidence:
        if (
            record["status"] == "success"
            and not record["truncated"]
            and record["id"].startswith(("coverage.", "tag.coverage."))
        ):
            for row in record["rows"]:
                row["coverage_percent"] = (
                    (100 * (row["covered"] or 0) / row["denominator"])
                    if row["denominator"]
                    else None
                )
    summary = next(
        (
            q["rows"][0]
            for q in evidence
            if q["id"] == "summary" and q["status"] == "success" and q["rows"]
        ),
        None,
    )
    if summary:
        for record in evidence:
            if (
                record["status"] == "success"
                and not record["truncated"]
                and record["id"].startswith(
                    ("distribution.", "tag.names", "tag.values.")
                )
            ):
                for row in record["rows"]:
                    row["percent_of_all_calls"] = (
                        100 * row["calls"] / summary["calls"]
                        if summary["calls"]
                        else None
                    )


def run(runner, database, tenant, start, end, industry=None, account_id=None):
    """执行指定业务范围的基础统计。

    调用：data.database、reporting.cli。
    输入：runner 为固定查询执行与记录器；database 为数据库名称；tenant 为租户标识；start 为包含的起始时间；end 为不包含的结束时间；industry 为可选行业范围；account_id 为可选账号范围。
    输出：含范围、状态、查询结果和限制的字典。
    约束：Check structure, execute the fixed metric groups, then assemble results.
    """
    scope = load_sql(
        "filters/tenant_industry.sql" if industry is not None else "filters/tenant.sql"
    )
    params = (tenant, start, end) + ((industry,) if industry is not None else ())
    if account_id is not None:
        scope += " AND m.account_id=%s"
        params += (account_id,)
    checks, findings = check_schema(runner, database)
    if not findings:
        query_overview(runner, tenant, start, end, scope, params)
        query_coverage(runner, scope, params)
        query_labels_and_tags(runner, scope, params)
    calculate_percentages(runner.evidence)
    return {
        "scope": {
            "tenant_id": tenant,
            "start_inclusive": start,
            "end_exclusive": end,
            "industry": industry,
            "account_id": account_id,
            "timezone": "Asia/Shanghai",
        },
        "schema_checks": checks,
        "issues": findings,
        "status": "partial"
        if findings
        or any(e["status"] != "success" or e["truncated"] for e in runner.evidence)
        else "success",
        "queries": runner.evidence,
        "limitations": [
            "数据库 DATETIME 按北京时间解释，需与业务确认。",
            "未指定 industry 时仅代表指定租户；不自动认定为汽车数据。",
            "分析状态是查询时快照，不是历史周末状态。",
            "标签为多值通话统计，比例不能相加；未出现不等于无意向。",
            "ASR 位置、标签枚举、有效对话定义待确认；不推导到店或成交。",
        ],
    }


def save_report(directory, result, stem="baseline", title="周报基础数据"):
    """保存基础统计或租户发现的可读结果。

    调用：reporting.cli。
    输入：directory 为输出目录；result 为待保存的结果字典；stem 为输出文件名前缀；title 为展示标题。
    输出：无；写入对应 JSON 和 Markdown 文件。
    """
    (directory / (stem + ".json")).write_text(
        json.dumps(result, ensure_ascii=False, indent=2, default=serialize),
        encoding="utf-8",
    )
    text = [
        "# " + title,
        "",
        "状态：" + result["status"],
        "",
        "范围：" + json.dumps(result["scope"], ensure_ascii=False),
        "",
        "## 结构检查",
        "",
        "```json",
        json.dumps(result.get("schema_checks", {}), ensure_ascii=False, indent=2),
        "```",
        "",
        "## 待确认及限制",
        "",
    ]
    text += ["- " + s for s in result.get("issues", []) + result["limitations"]]
    for query in result.get("queries", []):
        text += [
            "",
            "## " + query["id"],
            "",
            "执行状态："
            + query["status"]
            + ("；结果超过 500 行，已截断" if query["truncated"] else ""),
            "",
            "```json",
            json.dumps(query["rows"], ensure_ascii=False, indent=2, default=serialize),
            "```",
        ]
    (directory / (stem + ".md")).write_text("\n".join(text) + "\n", encoding="utf-8")
