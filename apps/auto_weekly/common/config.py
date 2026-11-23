"""数据库及 SSH 配置加载；不要求模型凭证。"""

import os

from dotenv import dotenv_values

from apps.auto_weekly.common.paths import PROJECT_ROOT as ROOT


def load_config(path=ROOT / ".env", no_ssh=False):
    """加载并校验数据库与 SSH 配置。

    调用：data.live、reporting.cli。
    输入：path 为配置或目标文件路径；no_ssh 为是否跳过 SSH 隧道。
    输出：合并默认值、配置文件及环境变量后的配置字典。
    """
    values = {**dotenv_values(path), **os.environ}
    defaults = {
        "MYSQL_HOST": "127.0.0.1",
        "MYSQL_PORT": "13306",
        "MYSQL_REMOTE_PORT": "3306",
        "SSH_PORT": "22088",
        "MYSQL_SSL": "false",
    }
    values = {**defaults, **{k: v for k, v in values.items() if v is not None}}
    required = ["MYSQL_HOST", "MYSQL_DATABASE", "MYSQL_USER", "MYSQL_PASSWORD"]
    if not no_ssh:
        required += ["SSH_HOST", "SSH_USER", "SSH_KEY_PATH", "MYSQL_REMOTE_HOST"]
    missing = [key for key in required if not values.get(key)]
    if missing:
        raise ValueError("缺少配置：" + ", ".join(missing))
    for key in ("MYSQL_PORT", "MYSQL_REMOTE_PORT", "SSH_PORT"):
        try:
            valid = 1 <= int(values[key]) <= 65535
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise ValueError("端口配置错误：" + key)
    if values["MYSQL_SSL"].lower() != "false":
        raise ValueError("当前连接实现仅支持 MYSQL_SSL=false，不能忽略 TLS 要求。")
    return values
