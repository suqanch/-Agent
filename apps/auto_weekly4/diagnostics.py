"""模型请求的脱敏诊断；仅写已有日志，不改变请求与重试行为。"""

import json
import logging
import re
import time
import traceback

logger = logging.getLogger(__name__)


def safe_error(exc, api_key="", *, secrets=()):
    """保留白名单错误字段和各级 Request ID，不保存任意响应正文。"""
    sensitive = sorted(
        {str(value) for value in (api_key, *secrets) if value},
        key=len,
        reverse=True,
    )

    def clean(value):
        text = str(value)
        for secret in sensitive:
            text = text.replace(secret, "[REDACTED]")
        text = re.sub(r"(?i)Bearer\s+[^\s\"']+", "Bearer [REDACTED]", text)
        return re.sub(r"(https?://)[^/\s@]+@", r"\1[REDACTED]@", text)

    result = {"type": type(exc).__name__}
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        result["http_status"] = status
    body = getattr(exc, "body", None)
    fields = None
    if isinstance(body, dict):
        fields = body["error"] if isinstance(body.get("error"), dict) else body
    if isinstance(fields, dict):
        for key in ("code", "type", "message", "msg", "lid", "request_id"):
            if isinstance(fields.get(key), (str, int)):
                result[f"provider_{key}"] = clean(fields[key])[:1000]
        # SDK 的 str(exc) 可能包含整个响应对象；有结构化正文时仅选错误字段。
        result["message"] = clean(
            fields.get("message") or fields.get("msg") or "Provider returned an error"
        )[:1000]
    else:
        result["message"] = clean(exc)[:1000]
    request_id = getattr(exc, "request_id", None)
    if not request_id:
        response = getattr(exc, "response", None)
        if response is not None:
            request_id = response.headers.get("x-request-id")
    if request_id:
        result["request_id"] = clean(request_id)[:1000]
    # 从未截断但已脱敏的文本中提取 ID，避免长错误末尾的内层 ID 被截掉。
    id_text = clean(exc) + " " + clean(fields or "")
    ids = re.findall(
        r"(?i)(?:request[ _-]?id[\"']?\s*[:=]?\s*[\"']?|"
        r"[\"']lid[\"']\s*:\s*[\"'])([0-9a-z_-]{16,})",
        id_text,
    )
    if ids:
        result["request_ids"] = list(dict.fromkeys(ids))[:16]
    return result


def log_model_request(
    event,
    *,
    attempt_id,
    started,
    model,
    stream,
    session_id,
    messages=None,
    tools=None,
    error=None,
    secrets=(),
    stage="api",
    model_role="work",
):
    """记录元数据；字段提取或 handler 故障不能影响模型调用和原异常。"""
    try:
        level = {"failed": logging.ERROR, "cancelled": logging.INFO}.get(
            event, logging.DEBUG
        )
        if not logger.isEnabledFor(level):
            return
        record = {
            "event": event,
            "attempt_id": attempt_id,
            "session_id": session_id,
            "model": model,
            "model_role": model_role,
            "stream": stream,
            "stage": stage,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "message_count": len(messages) if messages is not None else 0,
            "tool_count": len(tools) if tools is not None else 0,
        }
        if error is not None and event == "failed":
            record["error"] = safe_error(error, secrets=secrets)
            # 只存代码位置，不存 traceback 源码行或局部变量、未经脱敏的异常文本。
            record["stack"] = [
                {
                    "file": frame.filename.rsplit("/", 1)[-1],
                    "line": frame.lineno,
                    "function": frame.name,
                }
                for frame in traceback.extract_tb(error.__traceback__)[-16:]
            ]
            causes = []
            seen = {id(error)}
            cause = error.__cause__ or (
                None if error.__suppress_context__ else error.__context__
            )
            while cause is not None and id(cause) not in seen and len(causes) < 4:
                seen.add(id(cause))
                causes.append(safe_error(cause, secrets=secrets))
                cause = cause.__cause__ or (
                    None if cause.__suppress_context__ else cause.__context__
                )
            if causes:
                record["causes"] = causes
        logger.log(level, "模型请求诊断：%s", json.dumps(record, ensure_ascii=False))
    except Exception:  # noqa: BLE001, S110 - 诊断失败必须旁路，不能递归写同一日志
        # 不在失败的日志通道内递归记录，也不掩盖业务结果或取消。
        pass
