"""只读取现有 .env；不向模型、Skill 或日志传递凭据。"""

import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "AUTO_WEEKLY3_"
SCOPE_KEYS = (
    "AUTO_WEEKLY2_ACCOUNT_ID",
    "AUTO_WEEKLY2_START_DATE",
    "AUTO_WEEKLY2_END_DATE",
    "AUTO_WEEKLY2_TAG_ASR_SAMPLES",
)


@dataclass(repr=False)
class Settings:
    """保留连接配置在宿主程序内；scope 可以安全交给 Skill。"""

    values: dict
    scope: dict
    retries: int
    retry_seconds: float
    timeout: float
    context_size: int
    max_iters: int
    no_ssh: bool = False

    def public(self):
        """供 --check-config 展示，不包含任何密钥。"""
        return {
            "model": self.values["OPENAI_MODEL"],
            "base_url": self.values["OPENAI_BASE_URL"],
            "scope": self.scope,
            "max_retries": self.retries,
            "retry_seconds": self.retry_seconds,
            "timeout": self.timeout,
            "context_size": self.context_size,
            "max_iters": self.max_iters,
            "stream": False,
            "no_ssh": self.no_ssh,
        }


def load_settings(path=ROOT / ".env", *, no_ssh=False):
    """环境变量优先于 .env。缺失任务参数直接报错，不使用包内样例。"""
    values = {**dotenv_values(path, encoding="utf-8"), **os.environ}
    required = (*SCOPE_KEYS, "OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_BASE_URL")
    for key in required:
        if not str(values.get(key) or "").strip():
            raise ValueError(f"缺少配置 {key}")
    scope = {key: values[key] for key in SCOPE_KEYS}
    try:
        scope[SCOPE_KEYS[3]] = int(scope[SCOPE_KEYS[3]])
        start, end = (date.fromisoformat(scope[key]) for key in SCOPE_KEYS[1:3])
        retries = int(values.get(PREFIX + "MODEL_MAX_RETRIES", "-1"))
        seconds = float(values.get(PREFIX + "MODEL_RETRY_SECONDS", "120"))
        timeout = float(values.get(PREFIX + "MODEL_TIMEOUT", "600"))
        context = int(values.get(PREFIX + "CONTEXT_TOKENS", "32768"))
        iters = int(values.get(PREFIX + "MAX_ITERS", "200"))
        if not (
            start < end
            and scope[SCOPE_KEYS[3]] > 0
            and retries >= -1
            and 0 < seconds < float("inf")
            and 0 < timeout < float("inf")
            and context >= 4096
            and iters > 0
        ):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("报告日期、抽样量或 AUTO_WEEKLY3 数值配置无效") from None
    return Settings(values, scope, retries, seconds, timeout, context, iters, no_ssh)
