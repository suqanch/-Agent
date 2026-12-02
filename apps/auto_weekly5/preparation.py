"""Deterministic data collection and preprocessing before app5 builds agents."""

import asyncio
import json
import logging
import os
import shlex
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from opentelemetry import trace

from .config import option, positive
from .database import connection

logger = logging.getLogger(__name__)
tracer = trace.get_tracer(__name__)
HTTP_MARKER = b"\n__WEEKLY_HTTP_STATUS__="

# `tag_intent` 同时含多个标签的原值，当前 chart-data 不支持按
# tag_name 过滤，因此不分配给章节，避免把不同标签混成一张图。
_CHART_EXPORTS = (
    {
        "chapter": "01",
        "filename": "call-direction.json",
        "insert_after": "## 核心经营判断",
        "chart_spec": {
            "id": "chapter01_call_direction",
            "purpose": "对比本期呼入与呼出通话量",
            "type": "doughnut",
            "dataset_id": "call_direction",
            "category": "direction",
            "category_label": "呼叫方向",
            "series": [{"field": "call_count", "label": "通话量", "unit": "通"}],
        },
        "interpretation_rules": ["呼入与呼出只表示通话方向结构，不代表转化质量。"],
    },
    {
        "chapter": "02",
        "filename": "tag-coverage.json",
        "insert_after": "## 核心统计观察",
        "chart_spec": {
            "id": "chapter02_tag_coverage",
            "purpose": "比较各标签的非空覆盖通话量",
            "type": "horizontal-bar",
            "dataset_id": "tag_coverage",
            "category": "tag_name",
            "category_label": "标签",
            "series": [
                {"field": "call_count", "label": "覆盖通话量", "unit": "通"}
            ],
        },
        "interpretation_rules": [
            "覆盖通话量不是去重客户数，不同标签可以覆盖同一通通话。"
        ],
    },
    {
        "chapter": "03",
        "filename": "customer-intent.json",
        "insert_after": "## 核心用户洞察",
        "chart_spec": {
            "id": "chapter03_customer_intent",
            "purpose": "比较不同客户意向档的客户数量",
            "type": "horizontal-bar",
            "dataset_id": "customer_intent",
            "category": "intent_label",
            "category_label": "客户意向档",
            "series": [{"field": "cnt", "label": "客户数", "unit": "位"}],
        },
        "interpretation_rules": ["该数据使用客户口径，不是通话数。"],
    },
    {
        "chapter": "03",
        "filename": "wechat-intent.json",
        "insert_after": "## 核心用户洞察",
        "chart_spec": {
            "id": "chapter03_wechat_intent",
            "purpose": "比较有加微标签记录客户的意向档数量",
            "type": "horizontal-bar",
            "dataset_id": "wechat_intent",
            "category": "intent_label",
            "category_label": "客户意向档",
            "series": [{"field": "cnt", "label": "客户数", "unit": "位"}],
        },
        "interpretation_rules": [
            "加微标签记录不代表已实际添加微信，也不代表转化成功。"
        ],
    },
    {
        "chapter": "03",
        "filename": "time-intent.json",
        "insert_after": "## 核心用户洞察",
        "chart_spec": {
            "id": "chapter03_time_intent",
            "purpose": "观察不同时段的客户意向率差异",
            "type": "line",
            "dataset_id": "time_intent",
            "category": "range_name",
            "category_label": "通话时段",
            "series": [
                {"field": "high_intent_rate", "label": "高意向率"},
                {"field": "medium_intent_rate", "label": "中意向率"},
                {"field": "positive_rate", "label": "综合正推率"},
            ],
        },
        "interpretation_rules": ["时段与意向率只能解释为关联，不能解释为因果。"],
    },
    {
        "chapter": "04",
        "filename": "call-funnel.json",
        "insert_after": "## 核心判断",
        "chart_spec": {
            "id": "chapter04_call_funnel",
            "purpose": "展示总通话、应答通话与业务分析池的阶段数量",
            "type": "auto",
            "dataset_id": "call_funnel",
            "category": "stage",
            "category_label": "阶段",
            "series": [{"field": "call_count", "label": "通话量", "unit": "通"}],
        },
        "interpretation_rules": [
            "第三阶段是SQL业务分析池，不得与接口统计的30秒以上通话口径混同。",
            "阶段数量不单调时不解释为转化漏斗。",
        ],
    },
    {
        "chapter": "05",
        "filename": "duration-intent.json",
        "insert_after": "## 核心判断",
        "chart_spec": {
            "id": "chapter05_duration_intent",
            "purpose": "观察不同时长档与客户意向率的关系，作为话术复盘背景",
            "type": "grouped-bar",
            "dataset_id": "duration_intent",
            "category": "range_name",
            "category_label": "通话时长档",
            "series": [
                {"field": "high_intent_rate", "label": "高意向率"},
                {"field": "medium_intent_rate", "label": "中意向率"},
                {"field": "positive_rate", "label": "综合正推率"},
            ],
        },
        "interpretation_rules": ["通话时长不能单独证明话术质量，也不能证明因果。"],
    },
    {
        "chapter": "05",
        "filename": "keyword-intent.json",
        "insert_after": "## 核心判断",
        "chart_spec": {
            "id": "chapter05_keyword_intent",
            "purpose": "观察高频热词与客户意向率的关系",
            "type": "horizontal-bar",
            "dataset_id": "keyword_intent",
            "category": "word",
            "category_label": "高频热词",
            "series": [{"field": "positive_rate", "label": "综合正推率"}],
        },
        "interpretation_rules": [
            "热词与意向率只能解释为关联，不得声称热词带来意向。"
        ],
    },
    {
        "chapter": "06",
        "filename": "touch-intent.json",
        "insert_after": "## 执行主线",
        "chart_spec": {
            "id": "chapter06_touch_intent",
            "purpose": "观察不同触达频次的客户意向率，为跟进复盘提供依据",
            "type": "grouped-bar",
            "dataset_id": "touch_intent",
            "category": "range_name",
            "category_label": "触达频次",
            "series": [
                {"field": "high_intent_rate", "label": "高意向率"},
                {"field": "medium_intent_rate", "label": "中意向率"},
                {"field": "positive_rate", "label": "综合正推率"},
            ],
        },
        "interpretation_rules": [
            "触达频次与意向率只能解释为关联，不得据此制定未验证的拨打次数目标。"
        ],
    },
)


class PreparationError(RuntimeError):
    """The host could not produce a complete prepared handoff."""


def _clean(settings, value):
    text = str(value)
    for key, secret in settings.values.items():
        if secret and any(
            word in key.upper() for word in ("PASSWORD", "TOKEN", "SECRET", "API_KEY")
        ):
            text = text.replace(str(secret), "[REDACTED]")
    return text


def _atomic_bytes(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(body)
    temporary.replace(path)


def write_chapter_chart_inputs(report):
    """Write one bounded model input per App5-assigned chart."""
    report = Path(report)
    source = report / "chart_data/datasets.json"
    if not source.is_file():
        raise PreparationError("缺少 chart_data/datasets.json")
    try:
        document = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreparationError(f"图表数据无法读取：{exc}") from exc
    datasets = document.get("datasets")
    if not isinstance(datasets, dict):
        raise PreparationError("chart_data/datasets.json 缺少 datasets 对象")

    outputs = []
    for definition in _CHART_EXPORTS:
        spec = definition["chart_spec"]
        dataset_id = spec["dataset_id"]
        dataset = datasets.get(dataset_id)
        if not isinstance(dataset, dict):
            raise PreparationError(f"图表数据集缺失：{dataset_id}")
        rows = dataset.get("rows")
        if not isinstance(rows, list):
            raise PreparationError(f"图表数据集 rows 无效：{dataset_id}")
        payload = {
            "schema_version": 1,
            "chapter": definition["chapter"],
            "data_revision": document.get("data_revision"),
            "status": "available" if rows else "empty",
            "insert_after": definition["insert_after"],
            "chart_spec": spec,
            "dataset": dataset,
            "interpretation_rules": definition["interpretation_rules"],
        }
        output = (
            report
            / "prepared/章节图表"
            / definition["chapter"]
            / definition["filename"]
        )
        _atomic_bytes(
            output,
            (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode(),
        )
        outputs.append(output)
    return outputs


async def _collect_statistics_impl(settings, request, source, raw_dir):
    """Call one fixed statistics endpoint through the configured SSH host."""
    if source not in ("overview", "labelValueStats"):
        raise ValueError("未知统计接口")
    json.loads(request)
    target = raw_dir / source / "response.json"
    if target.exists():
        return {"path": str(target), "reused": True}

    values = settings.values
    for key in ("SSH_HOST", "SSH_USER", "SSH_PORT"):
        if not values.get(key):
            raise ValueError(f"缺少配置 {key}")
    curl = [
        "curl",
        "--noproxy",
        "*",
        "--location",
        "--silent",
        "--show-error",
        "--connect-timeout",
        str(positive(values, "HTTP_CONNECT_TIMEOUT")),
        "--max-time",
        str(positive(values, "HTTP_TIMEOUT")),
        "--header",
        "Content-Type: application/json",
        "--data-binary",
        "@-",
        "--write-out",
        HTTP_MARKER.decode() + "%{http_code}",
        f"{option(values, 'STATISTICS_API_ROOT').rstrip('/')}/{source}",
    ]
    command = [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"ConnectTimeout={positive(values, 'SSH_CONNECT_TIMEOUT', int)}",
    ]
    if values.get("SSH_KEY_PATH"):
        command += ["-i", values["SSH_KEY_PATH"]]
    command += [
        "-p",
        str(values["SSH_PORT"]),
        f"{values['SSH_USER']}@{values['SSH_HOST']}",
        shlex.join(curl),
    ]
    process = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(request.encode("utf-8")),
            timeout=positive(values, "STATISTICS_PROCESS_TIMEOUT"),
        )
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.communicate()
        raise
    body = stdout
    status = None
    if HTTP_MARKER in stdout:
        body, raw_status = stdout.rsplit(HTTP_MARKER, 1)
        if len(raw_status) == 3 and raw_status.isdigit():
            status = int(raw_status)
    if process.returncode:
        raise PreparationError(
            _clean(
                settings,
                f"统计接口 {source} SSH/curl 失败："
                f"exit={process.returncode}; {stderr.decode(errors='replace')}",
            )
        )
    if status is None or not 200 <= status < 300:
        raise PreparationError(f"统计接口 {source} HTTP状态 {status}")
    try:
        json.loads(body)
    except json.JSONDecodeError as exc:
        failure = target.with_name(f"failed-{datetime.now():%Y%m%dT%H%M%S%f}.txt")
        _atomic_bytes(failure, body)
        raise PreparationError(f"统计接口 {source} 返回非JSON：{failure.name}") from exc
    _atomic_bytes(target, body)
    return {"path": str(target), "bytes": len(body)}


async def _collect_statistics(settings, request, source, raw_dir):
    with tracer.start_as_current_span(f"host.statistics {source}") as span:
        span.set_attribute("weekly.statistics.source", source)
        return await _collect_statistics_impl(settings, request, source, raw_dir)


def _encode(value):
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    raise TypeError(type(value).__name__)


def _export_query_impl(settings, report, query):
    manifest = json.loads((report / "manifest.json").read_text(encoding="utf-8"))
    allowed = {item["key"] for item in manifest["queries"]}
    if query not in allowed or Path(query).name != query:
        raise ValueError("只能导出manifest中的查询")
    target = report / "raw" / query / "part-0001.jsonl"
    if target.exists():
        return {"path": str(target), "reused": True}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".jsonl.tmp")
    count = 0
    with (
        connection(settings) as db,
        db.cursor() as cursor,
        temporary.open("w", encoding="utf-8") as output,
    ):
        cursor.execute((report / "queries" / f"{query}.sql").read_text())
        for row in cursor:
            output.write(json.dumps(row, ensure_ascii=False, default=_encode) + "\n")
            count += 1
    temporary.replace(target)
    return {"path": str(target), "rows": count}


def _export_query(settings, report, query):
    with tracer.start_as_current_span(f"host.sql {query}") as span:
        span.set_attribute("weekly.query.key", query)
        result = _export_query_impl(settings, report, query)
        span.set_attribute("weekly.query.reused", bool(result.get("reused")))
        if "rows" in result:
            span.set_attribute("weekly.query.rows", result["rows"])
        return result


async def _run_workflow_impl(skill_dir, report, action):
    environment = {
        "PATH": "/opt/homebrew/bin:" + os.defpath,
        "LANG": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        "-B",
        str(skill_dir / "scripts/workflow.py"),
        action,
        "--run-dir",
        str(report),
        cwd=skill_dir,
        env=environment,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    if process.returncode:
        raise PreparationError(
            f"workflow {action} 失败：{stderr.decode(errors='replace')}"
        )
    return stdout.decode(errors="replace").strip()


async def _run_workflow(skill_dir, report, action):
    with tracer.start_as_current_span(f"host.workflow {action}") as span:
        span.set_attribute("weekly.workflow.action", action)
        return await _run_workflow_impl(skill_dir, report, action)


def _read_index(report, relative):
    path = report / relative
    if not path.is_file() or path.stat().st_size == 0:
        raise PreparationError(f"prepared材料缺失：{relative}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or len(value) != 5:
        raise PreparationError(f"专题索引必须恰好5项：{relative}")
    for item in value:
        filename = item.get("文件") if isinstance(item, dict) else None
        if not filename or Path(filename).name != filename:
            raise PreparationError(f"专题索引文件名无效：{relative}")
        material = path.parent / filename
        if not material.is_file() or material.stat().st_size == 0:
            raise PreparationError(f"专题材料缺失：{material.relative_to(report)}")
    return value


def assert_prepared(report, scope):
    """Validate the exact handoff consumed by the report agents."""
    manifest_path = report / "manifest.json"
    if not manifest_path.is_file():
        raise PreparationError("缺少 report/manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("status") != "prepared":
        raise PreparationError(
            f"manifest未完成prepare：status={manifest.get('status')}"
        )
    expected = {
        "account_id": scope["AUTO_WEEKLY3_ACCOUNT_ID"],
        "start": scope["AUTO_WEEKLY3_START_DATE"],
        "end": scope["AUTO_WEEKLY3_END_DATE"],
    }
    actual = {key: manifest.get("scope", {}).get(key) for key in expected}
    if actual != expected:
        raise PreparationError(f"prepared范围不一致：{actual} != {expected}")
    required = ["prepared/统计.json", "prepared/02-标签统计分析.json"]
    if manifest.get("preprocessing", {}).get("sql_analysis_handoff"):
        required += [
            "prepared/SQL聚合分析/02.json",
            "prepared/SQL聚合分析/03.json",
        ]
    for relative in required:
        path = report / relative
        if not path.is_file() or path.stat().st_size == 0:
            raise PreparationError(f"prepared材料缺失：{relative}")
    index03 = _read_index(report, "prepared/03-用户洞察/索引.json")
    index05 = _read_index(report, "prepared/05-话术分析/索引.json")
    return manifest, index03, index05


async def _prepare_report_data(settings, workdir, skill_dir):
    """Prepare or reuse all data before any model client is constructed."""
    report = Path(workdir) / "report"
    manifest_path = report / "manifest.json"
    if not manifest_path.is_file():
        if report.exists():
            raise PreparationError("report已存在但缺少manifest，拒绝覆盖")
        logger.info("宿主数据准备：init")
        await _run_workflow(skill_dir, report, "init")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    reused = manifest.get("status") == "prepared"
    if not reused:
        request = (report / "request.json").read_text(encoding="utf-8")
        for source in ("overview", "labelValueStats"):
            logger.info("宿主数据准备：统计接口 %s", source)
            await _collect_statistics(settings, request, source, report / "raw")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        queries = manifest["queries"]
        for index, query in enumerate(queries, 1):
            logger.info(
                "宿主数据准备：SQL %d/%d %s",
                index,
                len(queries),
                query["key"],
            )
            task = asyncio.create_task(
                asyncio.to_thread(
                    _export_query,
                    settings,
                    report,
                    query["key"],
                )
            )
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                try:
                    await task
                except Exception:
                    logger.exception("取消SQL导出时收尾失败")
                raise
        logger.info("宿主数据准备：charts")
        await _run_workflow(skill_dir, report, "charts")
        logger.info("宿主数据准备：prepare")
        await _run_workflow(skill_dir, report, "prepare")

    write_chapter_chart_inputs(report)
    result = assert_prepared(report, settings.scope)
    logger.info("宿主数据准备完成：reused=%s", reused)
    return result


async def prepare_report_data(settings, workdir, skill_dir):
    """Trace the complete deterministic host preparation as one operation."""
    with tracer.start_as_current_span("host.prepare_report_data") as span:
        span.set_attribute("weekly.session.workdir", str(Path(workdir)))
        result = await _prepare_report_data(settings, workdir, skill_dir)
        span.set_attribute("weekly.prepared", True)
        return result
