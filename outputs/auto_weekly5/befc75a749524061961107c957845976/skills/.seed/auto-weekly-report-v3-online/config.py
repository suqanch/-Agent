"""V3 Online defaults; credentials must be supplied by the runtime environment."""

import os


def _value(name, default, cast=str):
    raw = os.environ.get(name, default)
    return cast(raw)


AUTO_WEEKLY3_ACCOUNT_ID = _value(
    "AUTO_WEEKLY3_ACCOUNT_ID", "8aa9ae929ed5c056019ef8c602a60653"
)
AUTO_WEEKLY3_START_DATE = _value("AUTO_WEEKLY3_START_DATE", "2026-11-02")
AUTO_WEEKLY3_END_DATE = _value("AUTO_WEEKLY3_END_DATE", "2026-11-08")
AUTO_WEEKLY3_TAG_ASR_SAMPLES = _value("AUTO_WEEKLY3_TAG_ASR_SAMPLES", 5, int)
AUTO_WEEKLY3_ASR_MAX_CHARS = _value("AUTO_WEEKLY3_ASR_MAX_CHARS", 1500, int)

MYSQL_REMOTE_HOST = _value("MYSQL_REMOTE_HOST", "10.41.81.170")
MYSQL_REMOTE_PORT = _value("MYSQL_REMOTE_PORT", "3306")
MYSQL_HOST = _value("MYSQL_HOST", MYSQL_REMOTE_HOST)
MYSQL_PORT = _value("MYSQL_PORT", MYSQL_REMOTE_PORT)
MYSQL_DATABASE = _value("MYSQL_DATABASE", "cop_aisalesassist")
MYSQL_USER = _value("MYSQL_USER", "root")
MYSQL_PASSWORD = _value("MYSQL_PASSWORD", "")
MYSQL_SSL = _value("MYSQL_SSL", "false")

# 保留旧配置名便于环境迁移；V3 collect 不使用 SSH 隧道。
SSH_HOST = _value("SSH_HOST", "10.41.14.89")
SSH_PORT = _value("SSH_PORT", "22088")
SSH_USER = _value("SSH_USER", "cop_hadoop")
