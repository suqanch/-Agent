"""将模型输出整理为展示字段，不校验内容、数字、引用或单位。"""

import json
from typing import Any


def report_output(raw):
    """宽容接收文本或结构化草稿，缺失字段补空以便渲染。"""
    if not isinstance(raw, dict):
        raw = {"overview": raw}
    result = {}
    for group in ("overview", "findings", "recommendations"):
        items = raw.get(group) or []
        if not isinstance(items, list):
            items = [items]
        result[group] = []
        for item in items:
            entry: dict[str, Any] = (
                dict(item) if isinstance(item, dict) else {"text": str(item)}
            )
            if "text" not in entry:
                entry["text"] = json.dumps(item, ensure_ascii=False)
            elif not isinstance(entry["text"], str):
                entry["text"] = str(entry["text"])
            refs = entry.get("evidence_refs") or []
            entry["evidence_refs"] = (
                [str(r) for r in refs] if isinstance(refs, list) else [str(refs)]
            )
            result[group].append(entry)
    limitations = raw.get("limitations") or []
    result["limitations"] = (
        [str(x) for x in limitations]
        if isinstance(limitations, list)
        else [str(limitations)]
    )
    return result
