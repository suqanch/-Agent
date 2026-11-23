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
        "account_id": scope["AUTO_WEEKLY2_ACCOUNT_ID"],
        "start": scope["AUTO_WEEKLY2_START_DATE"],
        "end": scope["AUTO_WEEKLY2_END_DATE"],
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
