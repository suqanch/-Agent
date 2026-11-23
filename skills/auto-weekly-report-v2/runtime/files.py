"""Skill 文件与 SQL 模板的纯标准库基础操作。"""

import json
import re
from pathlib import Path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    """使用同目录临时文件原子替换，避免留下半份 JSON。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(path)


def read_jsonl_parts(folder):
    """按文件名顺序读取 part-*.jsonl；零个分片表示空结果。"""
    folder = Path(folder)
    return [
        json.loads(line)
        for part in sorted(folder.glob("part-*.jsonl"))
        for line in part.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def sql_literal(value):
    if value is None:
        return "NULL"
    if type(value) is int:
        return str(value)
    return "CONVERT(X'" + str(value).encode().hex() + "' USING utf8mb4)"


def bind_sql(template, params):
    """绑定受控命名参数；列表展开为 IN (...) 所需的逗号分隔字面量。"""

    def replace(match):
        value = params[match[1]]
        if isinstance(value, (list, tuple)):
            return ", ".join(sql_literal(item) for item in value) or "NULL"
        return sql_literal(value)

    return re.sub(r"%\((\w+)\)s", replace, template)


def response_data(run, name):
    """直接读取已保存的接口 data，不执行回执或业务范围复核。"""
    return read_json(Path(run) / "raw" / name / "response.json")["data"]
