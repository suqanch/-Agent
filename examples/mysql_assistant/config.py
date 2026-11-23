# -*- coding: utf-8 -*-
"""Load local credentials without embedding them in source code."""
import os
from pathlib import Path

from dotenv import dotenv_values


ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def load_config(path: Path = ENV_PATH) -> dict:
    """Read the root .env; existing environment variables take precedence."""
    values = {**dotenv_values(path, encoding="utf-8"), **os.environ}
    model = {
        "name": values.get("OPENAI_MODEL", "Qwen3-235B-A22B-Private"),
        "base_url": values.get(
            "OPENAI_BASE_URL", "https://openai.uniin.cn/openapi/v2",
        ),
        "api_key": values.get("OPENAI_API_KEY"),
        "timeout": float(values.get("OPENAI_TIMEOUT", "600")),
        "max_retries": int(values.get("OPENAI_MAX_RETRIES", "2")),
    }
    if not model.get("api_key"):
        raise ValueError(
            "缺少模型密钥：请在根目录 .env 或环境中设置 OPENAI_API_KEY。",
        )
    if not model.get("name") or not model.get("base_url"):
        raise ValueError("model.name 和 model.base_url 不能为空。")
    if model["timeout"] <= 0 or model["max_retries"] < 0:
        raise ValueError("超时必须大于零，重试次数不能为负数。")
    return {
        "model": model,
        "database": {
            "host": values.get("MYSQL_HOST", "127.0.0.1"),
            "port": int(values.get("MYSQL_PORT", "13306")),
            "remote_host": values.get("MYSQL_REMOTE_HOST", "10.41.81.170"),
            "remote_port": int(values.get("MYSQL_REMOTE_PORT", "3306")),
            "database": values.get("MYSQL_DATABASE", ""),
            "username": values.get("MYSQL_USER", ""),
            "password": values.get("MYSQL_PASSWORD", ""),
            "ssl": str(values.get("MYSQL_SSL", "false")).lower() == "true",
        },
        "ssh": {
            "host": values.get("SSH_HOST", ""),
            "port": int(values.get("SSH_PORT", "22088")),
            "username": values.get("SSH_USER", ""),
            "key_path": values.get("SSH_KEY_PATH", ""),
        },
    }
