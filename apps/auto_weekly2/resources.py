"""从应用目录读取 SQL 模板、章节提示词及工具定义。"""

import json
from pathlib import Path

RESOURCE_ROOT = Path(__file__).resolve().parent / "resources"


def load_sql(name, **fragments):
    """仅替换程序生成的 SQL 结构；业务值始终使用 %s 绑定。"""
    # 会话设置由新旧取数共用；旧报告查询已归档，保持原调用接口。
    directory = RESOURCE_ROOT / "sql"
    if name not in {"session_isolation", "session_readonly", "session_timeout"}:
        directory = directory / "archive" / "旧版查询"
    return (
        (directory / (name + ".sql"))
        .read_text(encoding="utf-8")
        .rstrip()
        .format(**fragments)
    )


def load_prompt(name):
    """兼容现有五章入口：读取已归档的旧提示词，新版中文MD暂未接入。"""
    return (
        (RESOURCE_ROOT / "prompts" / "archive" / "旧版运行提示词" / (name + ".txt"))
        .read_text(encoding="utf-8")
        .strip()
    )


def load_tools():
    return json.loads(
        (RESOURCE_ROOT / "prompts" / "tools.json").read_text(encoding="utf-8")
    )
