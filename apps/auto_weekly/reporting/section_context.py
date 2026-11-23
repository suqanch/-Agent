"""本次运行的共享证据与章节视图；不使用跨运行记忆。"""

import json
from copy import deepcopy
from typing import Any

SECTIONS = {
    "lead_quality": (
        "线索质量",
        "intent customer_layer priority_pool business_valid",
        "意向与线索质量",
    ),
    "appointment": (
        "预约推进",
        "appointment next_step confirmed funnel",
        "预约与跟进推进",
    ),
    "customer_needs": (
        "需求与异议",
        "concern competitor finance replacement service_mention refusal",
        "客户需求与市场信号|客户异议与阻碍",
    ),
    "speech": ("话术洞察", "speech_action", "话术动作与客户回应"),
    "growth": (
        "增长卡点",
        "intent appointment funnel next_step",
        "客户异议与阻碍|预约与跟进推进",
    ),
    "team": (
        "团队能力",
        "quality_pass score emotion delivery_risk source_questioned",
        "表达风险与信任边界",
    ),
    "exploration": ("开放探索", "", "新线索与待验证假设"),
}


def compact_evidence(catalog, refs, scope=None):
    """只合并完全相同的口径；每个分组保留可独立理解的共享定义。"""
    groups = {}
    for ref in refs:
        # report 校验临时关闭时，汇总可能携带未知引用；保留原陈述，不伪造证据。
        if ref not in catalog:
            continue
        entry = deepcopy(catalog[ref])
        entry["ref"] = ref
        entry.pop("path", None)
        if scope is not None and entry.get("scope") == scope:
            entry.pop("scope", None)
        shared = {
            k: entry.pop(k)
            for k in ("kind", "group", "definition", "limitations", "unit")
            if k in entry
        }
        key = json.dumps(shared, ensure_ascii=False, sort_keys=True)
        groups.setdefault(key, {"shared": shared, "items": []})["items"].append(entry)
    return list(groups.values())


def build_report_context(run):
    """共享完整目录；模型只会看到按章节选择的视图。"""
    return dict(
        scope=run.meta["scope"],
        catalog=run.evidence,
        unavailable=run.unavailable,
        mapping=run.result["mapping"],
        asr=run.result["asr"],
        limitations=run.result["limitations"],
    )


def build_section_payload(context, section) -> dict[str, Any]:
    """按指标路径和已核对 ASR 维度选证，不重数、不推导业务率。"""
    catalog = context["catalog"]
    words = SECTIONS[section][1].split() if section in SECTIONS else []
    dimensions = SECTIONS[section][2].split("|") if section in SECTIONS else []
    observations, refs = [], []
    for record in context["asr"].get("reviews", []):
        if record.get("status") != "success":
            continue
        for item in record["review"].get("dimension_reviews", []):
            if item["dimension"] in dimensions:
                ids = [
                    q["evidence_id"]
                    for q in item["evidence"]
                    if q.get("evidence_id") in catalog
                ]
                observations.append(
                    dict(
                        dimension=item["dimension"],
                        status=item["status"],
                        description=item["description"],
                        evidence_refs=ids,
                        sampling=record.get("sampling"),
                    )
                )
                refs.extend(ids)
    labels = {
        "lead_quality": "意向 客户分层 优先",
        "appointment": "预约 邀约 同意到店 下一步",
        "customer_needs": "关注 需求 异议 竞品 金融 置换 拒绝",
        "speech": "话术",
        "growth": "意向 预约 下一步 流失",
        "team": "质检 评分 情绪 风险 质疑",
        "exploration": "",
    }
    for ref, entry in catalog.items():
        if section == "summary":
            selected = entry.get("group") == "basic"
        else:
            selected = any(word in ref.split("/") for word in words) or any(
                word in entry.get("name", "")
                for word in labels.get(section, "").split()
            )
        if selected:
            refs.append(ref)
    refs = list(dict.fromkeys(refs))
    features = context["mapping"].get("features", {})
    return dict(
        payload_version=3,
        section=section,
        scope=context["scope"],
        limitations=context["limitations"],
        mapping={
            k: {f: v.get(f) for f in ("label", "definition", "status", "reason")}
            for k, v in features.items()
            if k in words
        },
        unavailable_metrics=[
            v
            for v in context["unavailable"]
            if section == "summary" or any(w in v.get("path", "") for w in words)
        ],
        observations=observations,
        evidence_sets=compact_evidence(catalog, refs, context["scope"]),
        evidence_refs=refs,
        evidence_index=[
            dict(ref=r, name=catalog[r].get("name"), kind=catalog[r]["kind"])
            for r in refs[:32]
        ],
        retrieval="search_evidence 搜索本次证据；get_evidence 按引用获取。不得猜造引用。",
    )


class EvidenceTools:
    """受限只读取证；返回完整条目，不切断 JSON 或原话。"""

    def __init__(self, catalog, scope, budget):
        self.catalog, self.scope, self.budget = catalog, scope, budget
        self.seen = set()
        self.records = []
        self.conversations: Any = None

    def get_evidence(self, ref_ids: list[str]) -> dict:
        """按证据 ID 获取完整口径，最多八条；未返回条目可另行请求。"""
        selected, missing, remaining = [], [], list(ref_ids[8:])
        for ref in dict.fromkeys(ref_ids[:8]):
            if ref not in self.catalog:
                missing.append(ref)
                continue
            candidate = dict(
                scope=self.scope,
                evidence_sets=compact_evidence(
                    self.catalog, selected + [ref], self.scope
                ),
            )
            if self.budget.count(candidate) > 3000:
                remaining.append(ref)
                continue
            selected.append(ref)
        self.seen.update(selected)
        result = dict(
            scope=self.scope,
            evidence_sets=compact_evidence(self.catalog, selected, self.scope),
            not_found=missing,
            not_returned=remaining,
        )
        self.records.append(
            dict(tool="get_evidence", refs=selected, not_returned=remaining)
        )
        return result

    def search_evidence(self, query: str, section: str = "", cursor: int = 0) -> dict:
        """按关键词搜索证据索引；section 可限定业务章节，cursor 为分页起点。"""
        words = query.lower().split()
        section_words = SECTIONS[section][1].split() if section in SECTIONS else []
        matches = []
        for ref, entry in self.catalog.items():
            text = json.dumps(entry, ensure_ascii=False).lower()
            if (
                section_words
                and entry["kind"] != "asr"
                and not any(w in ref.split("/") for w in section_words)
            ):
                continue
            if words and not all(w in text for w in words):
                continue
            matches.append(dict(ref=ref, name=entry.get("name"), kind=entry["kind"]))
        cursor = max(0, cursor)
        page = matches[cursor : cursor + 8]
        result = dict(
            results=page, next_cursor=cursor + 8 if cursor + 8 < len(matches) else None
        )
        self.records.append(
            dict(tool="search_evidence", query=query, section=section, results=page)
        )
        return result


def build_summary_payload(context, completed):
    """汇总只读取通过章节的陈述与基础统计，不重复逐通原始输入。"""
    payload = build_section_payload(context, "summary")
    payload["completed_sections"] = deepcopy(completed)
    payload["evidence_refs"] = list(
        dict.fromkeys(
            payload["evidence_refs"]
            + [
                ref
                for chapter in completed.values()
                for group in ("overview", "findings", "recommendations")
                for item in chapter.get(group, [])
                for ref in item["evidence_refs"]
            ]
        )
    )
    return payload


def fit_section_payload(context, payload, client):
    """移出可检索证据以达到软目标，始终保留本章原话和必要元数据。"""
    from apps.auto_weekly.agents.models import ReportAnalysis

    payload = deepcopy(payload)
    if (
        "M/all_calls" in context["catalog"]
        and "M/all_calls" not in payload["evidence_refs"]
    ):
        payload["evidence_refs"].append("M/all_calls")
    required = {
        r
        for observation in payload.get("observations", [])
        for r in observation["evidence_refs"]
    }
    required.add("M/all_calls")
    if payload["section"] == "summary":
        required.update(payload["evidence_refs"])
    prompt = (
        client.report_prompt("report", payload)
        if hasattr(client, "report_prompt")
        else ""
    )

    def estimate():
        return client.input_budget.count(
            dict(
                prompt=prompt,
                payload=payload,
                schema=ReportAnalysis.model_json_schema(),
            )
        )

    payload["evidence_sets"] = compact_evidence(
        context["catalog"], payload["evidence_refs"], context["scope"]
    )
    optional = [r for r in reversed(payload["evidence_refs"]) if r not in required]
    while estimate() > 12000 and optional:
        payload["evidence_refs"].remove(optional.pop(0))
        payload["evidence_sets"] = compact_evidence(
            context["catalog"], payload["evidence_refs"], context["scope"]
        )
    return payload


def render_context_markdown(payload):
    """为人工排查提供任务、证据和口径导航，末尾保留实际完整输入。"""
    section = payload["section"]
    title = SECTIONS[section][0] if section in SECTIONS else "概况与汇总建议"
    lines = [
        f"# {title}：模型输入",
        "",
        "## 范围与任务",
        "",
        json.dumps(payload.get("scope", {}), ensure_ascii=False),
        "",
        "共享字段适用于同组所有证据；特殊范围保留在条目中。取证索引本身不能替代原话正文。",
        "",
    ]
    if payload.get("targets"):
        lines += [
            "## 本次修复目标",
            "",
            json.dumps(payload["targets"], ensure_ascii=False, indent=2),
            "",
        ]
    for group in payload.get("evidence_sets", []):
        shared = group["shared"]
        lines += [
            "## " + str(shared.get("definition", shared.get("kind", "证据"))),
            "",
            "单位：" + str(shared.get("unit", "原话")),
            "",
            "限制：" + str(shared.get("limitations", "见全局限制")),
            "",
        ]
        for item in group["items"]:
            lines += [
                "- "
                + str(item.get("name", item["ref"]))
                + "："
                + str(item.get("value", item.get("quote", "")))
                + "；引用 `"
                + item["ref"]
                + "`"
            ]
        lines.append("")
    lines += [
        "## 实际输入 JSON",
        "",
        "```json",
        json.dumps(payload, ensure_ascii=False, indent=2),
        "```",
        "",
    ]
    return "\n".join(lines)
