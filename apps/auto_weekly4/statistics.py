"""在 SSH 主机执行固定统计请求；不依赖模型或 TUI。"""

import asyncio
import json
import shlex
import time
from datetime import datetime
from pathlib import Path

from .config import option, positive

MARKER = b"\n__WEEKLY_HTTP_STATUS__="


def atomic_bytes(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(path.suffix + ".tmp")
    staging.write_bytes(body)
    staging.replace(path)


async def collect_statistics(values, records, request, source, output):
    """JSON 通过 stdin 传入 curl，stdout 仅用于原件与 HTTP 状态。"""
    if source not in ("overview", "labelValueStats"):
        raise ValueError("未知统计接口")
    json.loads(request)
    target = Path(output) / source / "response.json"
    if target.exists():
        return {"path": str(target), "reused": True}
    for key in ("SSH_HOST", "SSH_USER"):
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
        MARKER.decode() + "%{http_code}",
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
    started = time.monotonic()
    process = None
    body, stderr, status = b"", b"", None
    stage = "ssh"
    try:
        process = await asyncio.create_subprocess_exec(
            *command,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(
            process.communicate(request.encode("utf-8")),
            timeout=positive(values, "STATISTICS_PROCESS_TIMEOUT"),
        )
        body = stdout
        if MARKER in stdout:
            body, raw_status = stdout.rsplit(MARKER, 1)
            if len(raw_status) == 3 and raw_status.isdigit():
                status = int(raw_status)
        if process.returncode:
            stage = "ssh" if process.returncode == 255 else "curl"
            raise RuntimeError(f"{stage} 退出码 {process.returncode}")
        stage = "http"
        if status is None or not 200 <= status < 300:
            raise RuntimeError(f"HTTP 状态 {status}")
        stage = "json"
        json.loads(body)
        atomic_bytes(target, body)
    except (Exception, asyncio.CancelledError) as exc:
        if process is not None and process.returncode is None:
            process.kill()
            await process.communicate()
        failure = target.with_name(f"failed-{datetime.now():%Y%m%dT%H%M%S%f}.txt")
        if body:
            atomic_bytes(failure, body)
        records.write(
            "statistics_failed",
            source=source,
            transport="ssh",
            stage=stage,
            error=type(exc).__name__ + ": " + str(exc),
            returncode=process.returncode if process else None,
            status_code=status,
            elapsed_seconds=time.monotonic() - started,
            stderr=stderr.decode(errors="replace"),
            partial_path=str(failure) if body else None,
        )
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise RuntimeError(
            records.clean(
                f"统计接口 {source} {stage} 失败：{exc}; {stderr.decode(errors='replace')}"
            )
        ) from exc
    records.write(
        "statistics_http",
        source=source,
        transport="ssh",
        status_code=status,
        returncode=process.returncode,
        elapsed_seconds=time.monotonic() - started,
        stderr=stderr.decode(errors="replace"),
    )
    return {"path": str(target), "bytes": len(body)}
