"""不可变快照采集与离线校验；导入时不加载数据库或凭证。"""

import hashlib
import json
import re
from datetime import datetime

from apps.auto_weekly.common.definitions import (
    INPUT_VERSION,
    SNAPSHOT_VERSION,
)
from apps.auto_weekly.common.files import new_id as new_id
from apps.auto_weekly.common.files import serialize, write_json
from apps.auto_weekly.common.paths import PACKAGE_ROOT
from apps.auto_weekly.data.sql_loader import SQL_DIRECTORY, load_sql

REQUIRED = (
    "calls",
    "tags",
    "details",
    "tag_catalog",
    "detail_catalog",
    "audio_qa_catalog",
    "qa_scripts",
    "qa_similar_questions",
    "qa_rules",
    "qa_categories",
    "qa_bindings",
    "knowledge_folders",
    "knowledge_documents",
    "knowledge_files",
)
ASR_DATASETS = ("asr_tasks", "asr_segments")
COLUMNS = {
    "calls": [
        "id",
        "call_id",
        "start_time",
        "duration",
        "call_category",
        "analyze_status",
    ],
    "tags": ["id", "call_id", "tag_name", "tag_value"],
    "details": ["id", "call_id", "type", "label_name", "text_result"],
    "asr_tasks": ["call_id", "task_id", "segment_count", "nonempty_segments"],
    "asr_segments": ["id", "call_id", "task_id", "spk", "begin", "end", "text"],
}


def fingerprint():
    """计算当前 Python 代码与 SQL 模板的内容摘要。

    调用：data.snapshot。
    输入：无。
    输出：SHA-256 字符串，用于提示快照采集后代码是否变化。
    """
    base = PACKAGE_ROOT
    paths = sorted(SQL_DIRECTORY.rglob("*.sql")) + sorted(base.rglob("*.py"))
    return hashlib.sha256(
        b"".join(str(p.relative_to(base)).encode() + p.read_bytes() for p in paths)
    ).hexdigest()


def scope_sql(scope):
    """构建租户、日期和可选账号及行业过滤条件。

    调用：agents.query_tools、data.snapshot。
    输入：scope 为租户、时间和可选业务过滤范围。
    输出：SQL 条件字符串与绑定参数元组。
    """
    sql = load_sql("filters/tenant.sql")
    params = (scope["tenant_id"], scope["start_inclusive"], scope["end_exclusive"])
    for key in ("industry", "account_id"):
        if scope.get(key) is not None:
            sql += f" AND m.{key}=%s"  # fixed program-owned identifiers
            params += (scope[key],)
    return sql, params


def specs(scope, include_tagged_asr=False, asr_tag_mode="nonempty"):
    """组织范围内各数据集的采集查询。

    调用：data.live、data.snapshot。
    输入：scope 为租户、时间和可选业务过滤范围；include_tagged_asr 为是否额外采集带标签通话的转写；asr_tag_mode 为ASR 标签筛选模式。
    输出：生成器：逐项产出数据集名、模板名、SQL、参数及分页标记。
    """
    where, params = scope_sql(scope)
    yield (
        "calls",
        "calls/records.sql",
        load_sql("calls/records.sql", scope=where),
        params,
        True,
    )
    # 不按名称筛选：目录存在的新标签和客户意向明细都必须进入原始快照。
    for name, group in [
        ("tags", "tags"),
        ("details", "analysis"),
    ]:
        path = group + "/records.sql"
        yield (
            name,
            path,
            load_sql(path, scope=where),
            params,
            True,
        )
    for name, path in [
        ("tag_catalog", "tags/tag_names.sql"),
        ("detail_catalog", "analysis/detail_labels.sql"),
    ]:
        yield name, path, load_sql(path, scope=where), params, False
    path = "analysis/audio_qa_catalog.sql"
    yield (
        "audio_qa_catalog",
        path,
        load_sql(path, scope=where),
        (scope["start_inclusive"], scope["end_exclusive"]) + params,
        False,
    )
    for group, names in [
        ("qa", ("scripts", "similar_questions", "rules", "categories", "bindings")),
        ("knowledge", ("folders", "documents", "files")),
    ]:
        for name in names:
            path = f"{group}/{name}.sql"
            yield group + "_" + name, path, load_sql(path), (scope["tenant_id"],), True
    if include_tagged_asr:
        condition = (
            "AND t.tag_value IS NOT NULL AND TRIM(t.tag_value)<>''"
            if asr_tag_mode == "nonempty"
            else ""
        )
        fragments = dict(
            scope=where,
            tag_value_condition=condition,
        )
        for name, filename, paged in [
            ("asr_tasks", "tasks.sql", False),
            ("asr_segments", "segments.sql", True),
        ]:
            path = "asr/" + filename
            yield name, path, load_sql(path, **fragments), params, paged


def collect(
    connection,
    directory,
    scope,
    database_identity,
    page_size=1000,
    include_tagged_asr=False,
    asr_tag_mode="nonempty",
):
    """在现有只读事务中采集不可变数据快照。

    调用：reporting.cli。
    输入：connection 为现有数据库连接；directory 为输出目录；scope 为租户、时间和可选业务过滤范围；database_identity 为数据库来源标识；page_size 为每页读取行数；include_tagged_asr 为是否额外采集带标签通话的转写；asr_tag_mode 为ASR 标签筛选模式。
    输出：快照清单字典；创建目录并写入数据集与清单。
    约束：Call only inside the owned read-only consistent transaction.
    """
    if not 1 <= page_size <= 10000:
        raise ValueError("page_size 必须在 1..10000")
    if asr_tag_mode not in ("nonempty", "records"):
        raise ValueError("asr_tag_mode 必须是 nonempty 或 records")
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    manifest = {
        "snapshot_version": SNAPSHOT_VERSION,
        "input_version": INPUT_VERSION,
        "snapshot_id": directory.name,
        "status": "collecting",
        "scope": scope,
        "database_identity": database_identity,
        "collected_at": datetime.now().astimezone().isoformat(),
        "source_digest": fingerprint(),
        "required_datasets": list(REQUIRED),
        "collection_policy": {
            "tags": "all_names_in_scope",
            "details": "all_names_in_scope",
        },
        "datasets": {},
    }
    write_json(directory / "manifest.json", manifest)
    if include_tagged_asr:
        manifest["required_datasets"] += list(ASR_DATASETS)
        manifest["asr_collection"] = {
            "tag_mode": asr_tag_mode,
            "tag_name_filter": "none",
            "task_selection": "all_tasks_separate",
            "contains_transcript_text": True,
            "note": "仅采集所选范围内有标签的通话（不限制标签名称）；无 ASR 记录不等于未提及。",
        }
        write_json(directory / "manifest.json", manifest)
    try:
        with (directory / "queries.jsonl").open("x", encoding="utf-8") as log:
            for name, template, sql, prefix, paged in specs(
                scope, include_tagged_asr, asr_tag_mode
            ):
                target = directory / (name + ".jsonl")
                count, last, columns = 0, None, None
                digest = hashlib.sha256()
                with target.open("x", encoding="utf-8") as out:
                    while True:
                        params = prefix + (last, last, page_size) if paged else prefix
                        record = {
                            "id": name,
                            "template": template,
                            "sql": sql,
                            "parameters": params,
                            "queried_at": datetime.now().astimezone().isoformat(),
                        }
                        page_count = 0
                        try:
                            with connection.cursor() as cursor:
                                cursor.execute(sql, params)
                                columns = [d[0] for d in cursor.description]
                                while True:
                                    rows = cursor.fetchmany(page_size)
                                    if not rows:
                                        break
                                    for row in rows:
                                        if paged:
                                            value = row["id"]
                                            if last is not None and value <= last:
                                                raise ValueError("主键分页未严格递增")
                                            last = value
                                        line = (
                                            json.dumps(
                                                row,
                                                ensure_ascii=False,
                                                default=serialize,
                                            )
                                            + "\n"
                                        )
                                        out.write(line)
                                        digest.update(line.encode("utf-8"))
                                    page_count += len(rows)
                                    count += len(rows)
                            record.update(status="success", row_count=page_count)
                        except Exception as exc:
                            code = (
                                exc.args[0]
                                if exc.args and isinstance(exc.args[0], int)
                                else "unknown"
                            )
                            record.update(
                                status="failed", row_count=page_count, error_code=code
                            )
                            log.write(
                                json.dumps(
                                    record, ensure_ascii=False, default=serialize
                                )
                                + "\n"
                            )
                            log.flush()
                            raise
                        log.write(
                            json.dumps(record, ensure_ascii=False, default=serialize)
                            + "\n"
                        )
                        log.flush()
                        if not paged or page_count < page_size:
                            break
                manifest["datasets"][name] = {
                    "file": target.name,
                    "row_count": count,
                    "sha256": digest.hexdigest(),
                    "columns": columns,
                    "status": "complete",
                    "template": template,
                }
                write_json(directory / "manifest.json", manifest)
        manifest["status"] = "complete"
    except Exception:
        manifest["status"] = "failed"
        manifest["issue"] = (
            "采集失败或数据集缺失；不可作为完整快照。详见查询日志，不以零替代。"
        )
    manifest["finished_at"] = datetime.now().astimezone().isoformat()
    write_json(directory / "manifest.json", manifest)
    return manifest


def read_snapshot(root, snapshot_id, requested_scope=None):
    """读取快照并检查范围、版本和文件摘要。

    调用：reporting.cli、reporting.weekly。
    输入：root 为快照根目录；snapshot_id 为快照编号；requested_scope 为需与快照一致的指定范围。
    输出：清单、数据集字典、问题列表；不访问数据库。
    """
    if not re.fullmatch(r"[A-Za-z0-9_-]+", snapshot_id):
        raise ValueError("无效 snapshot-id")
    directory = (root / snapshot_id).resolve()
    if not directory.is_relative_to(root.resolve()):
        raise ValueError("快照路径越界")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("snapshot_id") != snapshot_id:
        raise ValueError("快照 ID 与清单不一致")
    for key, value in (requested_scope or {}).items():
        if value is not None and manifest["scope"].get(key) != value:
            raise ValueError("指定范围与快照不一致：" + key)
    datasets, issues = {}, []
    if manifest.get("status") != "complete":
        issues.append("快照未完整采集；只可查看已保存原始结果，请重新采集。")
    if (
        manifest.get("snapshot_version") != SNAPSHOT_VERSION
        or manifest.get("input_version") != INPUT_VERSION
    ):
        issues.append("快照输入版本不兼容；原始结果仍保留，请重新采集。")
    if manifest.get("source_digest") != fingerprint():
        issues.append(
            "查询或代码定义已变化；按输入版本和字段检查兼容性，原始结果未改写。"
        )
    names: list[str] = list(REQUIRED)
    if manifest.get("asr_collection"):
        names.extend(ASR_DATASETS)
    for name in names:
        meta = manifest.get("datasets", {}).get(name)
        if not meta or meta.get("status") != "complete":
            issues.append("缺少完整数据集：" + name)
            continue
        path = (directory / meta["file"]).resolve()
        if not path.is_relative_to(directory) or not path.is_file():
            issues.append("数据文件缺失或路径非法：" + name)
            continue
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != meta["sha256"]:
            issues.append("数据校验失败：" + name)
            continue
        try:
            rows = [
                json.loads(line)
                for line in content.decode("utf-8").splitlines()
                if line.strip()
            ]
        except (ValueError, UnicodeError):
            issues.append("数据文件格式无效：" + name)
            continue
        if len(rows) != meta["row_count"] or not set(COLUMNS.get(name, ())).issubset(
            meta.get("columns") or []
        ):
            issues.append("数据行数或字段不兼容：" + name)
            continue
        if any(not set(COLUMNS.get(name, ())).issubset(r) for r in rows):
            issues.append("记录字段缺失：" + name)
            continue
        datasets[name] = rows
    return manifest, datasets, issues
