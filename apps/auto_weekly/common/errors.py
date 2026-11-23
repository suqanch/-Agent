"""固定错误分类，避免原始异常进入输出。"""

import asyncio
import traceback
from pathlib import Path
from typing import Any

from pydantic import ValidationError


def error_record(exc, stage, **location):
    """分类失败。调用：报告与核对流程；输入：异常、阶段及定位；输出：安全错误字典。"""
    specific = {
        "AuthenticationError": ("MODEL_AUTH_FAILED", "模型鉴权失败", False),
        "RateLimitError": ("MODEL_RATE_LIMIT", "模型请求限流", True),
        "APITimeoutError": ("MODEL_TIMEOUT", "模型请求超时", True),
        "APIConnectionError": ("MODEL_CONNECTION_FAILED", "模型连接失败", True),
    }
    if type(exc).__name__ == "EmbeddingConfigError":
        code, message, retry = (
            "EMBEDDING_CONFIG_INVALID",
            "请单独配置 EMBEDDING_API_KEY、EMBEDDING_BASE_URL、EMBEDDING_MODEL；可选 EMBEDDING_DIMENSIONS",
            False,
        )
    elif type(exc).__name__ == "InputBudgetError":
        code, message, retry = (
            "REPORT_INPUT_BUDGET",
            "报告输入预算不足或分词器未准备",
            False,
        )
    elif type(exc).__name__ in specific:
        code, message, retry = specific[type(exc).__name__]
    elif isinstance(exc, ModelOutputError):
        code, message, retry = "MODEL_OUTPUT_INCOMPLETE", "模型未完成结构化输出", False
    elif isinstance(exc, (TimeoutError, asyncio.CancelledError)):
        code, message, retry = "TASK_TIMEOUT", "任务超时或取消", False
    elif isinstance(exc, OSError):
        code, message, retry = "STORAGE_ERROR", "结果读写或连接失败", False
    elif isinstance(exc, ValidationError):
        code, message, retry = "MODEL_STRUCTURE_INVALID", "模型输出结构不合法", False
    elif isinstance(exc, ValueError):
        code = (
            "ASR_VALIDATION"
            if stage == "asr_reviews"
            else "REPORT_VALIDATION"
            if stage == "report_analysis"
            else "INPUT_INVALID"
        )
        fixed = {
            "原话或片段引用无效": "ASR_QUOTE_MISMATCH",
            "报告引用不存在": "REPORT_REFERENCE_INVALID",
            "指标名称与数值引用不匹配": "REPORT_QUANTITY_MISMATCH",
        }
        code = fixed.get(str(exc), code)
        allowed = {
            "报告引用不存在",
            "数值占位符引用无效",
            "指标名称与数值引用不匹配",
            "报告数字必须引用程序指标",
            "无比较期或总体准确率证据",
            "业务率缺少已确认口径的比例证据",
            "没有成交或到店证据",
            "没有接通率或有效通话比例的已确认统计口径",
            "报告占位符格式错误",
            "原话或片段引用无效",
            "原标签核对不完整或重复",
            "支持或冲突缺少原话",
            "遗漏、重复或任务错误",
            "快照完整性检查失败",
            "模型密钥、超时或重试配置无效",
        }
        message, retry = (
            str(exc) if str(exc) in allowed else "输入、结构或引用校验失败",
            False,
        )
    else:
        code, message, retry = "MODEL_CALL_FAILED", "模型调用失败", True
    record: dict[str, Any] = dict(
        code=code, stage=stage, message=message, retryable=retry, **location
    )
    record["exception_type"] = type(exc).__name__
    record["frames"] = [
        dict(file=Path(f.filename).name, function=f.name, line=f.lineno)
        for f in traceback.extract_tb(exc.__traceback__)[-8:]
    ]
    status = getattr(exc, "status_code", None)
    if type(status) is int:
        record["http_status"] = status
    if isinstance(exc, ModelOutputError):
        record["finished_reason"] = exc.reason
    if isinstance(exc, EvidenceValidationError):
        record["details"] = exc.details
    elif isinstance(exc, ValidationError):
        known = {
            "reviews",
            "labels",
            "discoveries",
            "tag_id",
            "verdict",
            "explanation",
            "evidence",
            "segment_id",
            "quote",
            "description",
            "overview",
            "findings",
            "section",
            "recommendations",
            "limitations",
            "text",
            "evidence_refs",
            "call_id",
            "task_id",
        }
        record["details"] = {
            "fields": [
                {
                    "path": [
                        part
                        if isinstance(part, int) or part in known
                        else "<unknown_field>"
                        for part in item["loc"]
                    ],
                    "type": item["type"],
                }
                for item in exc.errors(
                    include_url=False, include_context=False, include_input=False
                )[:20]
            ]
        }
    provider = getattr(exc, "safe_model_error", None) or model_error_details(exc)
    if provider:
        record.setdefault("details", {})["provider_error"] = provider
    return record


class EvidenceValidationError(ValueError):
    """带安全定位信息的引用错误，不携带模型陈述正文。"""

    def __init__(self, message, *, group, index, references):
        """初始化。调用：引用校验；输入：固定说明、位置及编号；输出：带定位的异常。"""
        super().__init__(message)
        import hashlib
        import re

        self.details = {
            "group": group,
            "index": index,
            "references": [
                ref
                if re.fullmatch(r"(?:M/|A/|Q[0-9]{3}/)[A-Za-z0-9_~/.:-]{1,150}", ref)
                else "sha256:" + hashlib.sha256(ref.encode()).hexdigest()[:16]
                for ref in references[:10]
            ],
        }


class ModelOutputError(ValueError):
    """模型结束状态的安全诊断。"""

    def __init__(self, reason):
        super().__init__("模型未完成结构化输出")
        self.reason = (
            reason
            if reason
            in ("completed", "error", "interrupted", "exceed_max_iters", "cancelled")
            else "unknown"
        )


def model_error_details(exc, secrets=()):
    """仅提取 API 错误字段，不保存请求正文、请求头或完整响应体。"""
    import re

    if not any(cls.__name__ == "APIError" for cls in type(exc).__mro__):
        return {}
    known = list(secrets)
    request = getattr(exc, "request", None)
    if request is not None:
        headers = getattr(request, "headers", {})
        for key in ("authorization", "api-key", "x-api-key"):
            value = headers.get(key)
            if value:
                known.extend([value, value.removeprefix("Bearer ")])

    def clean(value):
        text = str(value)
        for secret in known:
            if secret:
                text = text.replace(secret, "[REDACTED]")
        text = re.sub(r"(?i)Bearer\s+[^\s\"']+|sk-[A-Za-z0-9_-]+", "[REDACTED]", text)
        return text[:1000]

    body = getattr(exc, "body", None)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]
    result = {"message": clean(str(exc))}
    if isinstance(body, dict):
        for key in ("code", "type", "message", "request_id"):
            if isinstance(body.get(key), (str, int)):
                result[key] = clean(body[key])
    for key in ("status_code", "request_id"):
        value = getattr(exc, key, None)
        if isinstance(value, (str, int)):
            result[key] = clean(value)
    return result
