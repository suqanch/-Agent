"""报告补丁组装、证据选择及严格合并；不修改输入原稿。"""

import hashlib
import json
import re
from copy import deepcopy
from typing import Literal

from pydantic import Field

from apps.auto_weekly.agents.models import Finding, Statement, StrictModel


class Replacement(StrictModel):
    group: Literal["overview", "findings", "recommendations", "limitations"]
    index: int = Field(ge=0)
    replacement: Statement | Finding | str


class ReportPatch(StrictModel):
    replacements: list[Replacement] = Field(min_length=1)


def draft_digest(draft):
    return hashlib.sha256(
        json.dumps(draft, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def repair_checks(original, evidence):
    """直接检查原句，给出未被首个错误覆盖的引用及数字位置，不自动改稿。"""
    from apps.auto_weekly.analysis.evidence import TOKEN, numeric_span

    text = original if isinstance(original, str) else original["text"]
    refs = [] if isinstance(original, str) else original["evidence_refs"]
    tokens = TOKEN.findall(text)
    cleaned = TOKEN.sub(lambda m: " " * len(m[0]), text)
    for match in re.finditer(r"\{\{([^{}]+)\}\}[%％]", text):
        if evidence.get(match[1], {}).get("kind") == "metric" and evidence[
            match[1]
        ].get("unit") in ("%", "百分比"):
            cleaned = cleaned[: match.end() - 1] + " " + cleaned[match.end() :]
    literals = []
    while (span := numeric_span(cleaned)) is not None:
        start = span["start"]
        match = re.match(
            r"[0-9]+(?:\.[0-9]+)?|[%％]|[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾]+",
            cleaned[start:],
        )
        end = start + len(match[0]) if match else span["end"]
        literals.append(dict(start=start, end=end, literal=text[start:end]))
        cleaned = cleaned[:start] + " " * (end - start) + cleaned[end:]
    return dict(
        unknown_references=[
            ref for ref in dict.fromkeys(refs + tokens) if ref not in evidence
        ],
        non_numeric_placeholders=[
            ref
            for ref in tokens
            if ref in evidence and evidence[ref]["kind"] != "metric"
        ],
        placeholders_missing_from_evidence_refs=[
            ref for ref in tokens if ref not in refs
        ],
        literal_quantities=literals,
        instruction="逐项修复整句中的所有引用和裸数字；不要只修首个错误。原话引用放 evidence_refs，不放数值占位符；limitations 只写定性限制。",
    )


def build_repair(draft, errors, base, evidence, feedback=None):
    """生成有原句、有值的修复输入；全部证据作为可裁剪候选。"""
    targets = []
    for error in errors:
        detail = error["details"]
        group, index = detail["group"], detail["index"]
        targets.append(
            dict(
                group=group,
                index=index,
                original=deepcopy(draft[group][index]),
                errors=[error],
                repair_checks=repair_checks(draft[group][index], evidence),
            )
        )
    return dict(
        evidence_groups={
            group: [
                dict(deepcopy(entry), ref=ref)
                for ref, entry in evidence.items()
                if entry.get(
                    "group", "asr_quotes" if entry["kind"] == "asr" else "basic"
                )
                == group
            ]
            for group in sorted(
                {
                    entry.get(
                        "group", "asr_quotes" if entry["kind"] == "asr" else "basic"
                    )
                    for entry in evidence.values()
                }
            )
        },
        asr_findings=deepcopy(base.get("asr_findings", [])),
        scope=base["scope"],
        mapping=base["mapping"],
        limitations=base["limitations"],
        draft_digest=draft_digest(draft),
        targets=targets,
        validation_feedback=feedback or errors[0],
        evidence=deepcopy(evidence),
        neighbors=[
            dict(group=t["group"], index=i, original=deepcopy(draft[t["group"]][i]))
            for t in targets
            for i in (t["index"] - 1, t["index"] + 1)
            if 0 <= i < len(draft[t["group"]])
        ],
    )


def merge_patch(draft, payload, raw):
    """目标必须精确匹配，原稿摘要必须一致；任何错误均不合并。"""
    if draft_digest(draft) != payload["draft_digest"]:
        raise ValueError("修复原稿已变化")
    patch = ReportPatch.model_validate(raw)
    expected = {(t["group"], t["index"]) for t in payload["targets"]}
    actual = [(p.group, p.index) for p in patch.replacements]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("修复目标遗漏、重复或越界")
    merged = deepcopy(draft)
    for p in patch.replacements:
        if p.group == "limitations":
            if not isinstance(p.replacement, str):
                raise ValueError("限制项必须是文本")
            value = p.replacement
        else:
            if not isinstance(p.replacement, Statement):
                raise ValueError("陈述必须包含文本及引用")
            value = p.replacement.model_dump(exclude_none=True)
            if p.group == "findings" and draft[p.group][p.index].get("section"):
                value.setdefault("section", draft[p.group][p.index]["section"])
        merged[p.group][p.index] = value
    return merged
