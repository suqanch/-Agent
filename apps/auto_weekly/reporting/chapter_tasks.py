"""章节任务规则与 Token 调度。程序决定流程，Agent 在章节内按需补查。"""

import json
from copy import deepcopy
from typing import Any

from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.reporting.report_output import report_output
from apps.auto_weekly.reporting.results import save_debug
from apps.auto_weekly.reporting.section_context import compact_evidence

# 每节的选证依据不同：tag 分层、主题探索、话术场景、时长档及跨章节训练。
CHAPTERS: dict[str, Any] = {
    "lead_quality": dict(
        title="线索质量与预约推进",
        queries=[
            "客户明确购车需求、比较方案、犹豫拒绝与购买顾虑",
            "试驾到店邀请、客户承诺、具体安排与下一次跟进",
        ],
        group_queries=True,
    ),
    "customer_needs": dict(
        title="需求与异议",
        queries=[
            "客户预算、付款、金融方案与价格异议",
            "车型配置、用车场景、品牌和竞品比较",
            "置换条件、购车时间安排、信任与拒绝原因",
        ],
        group_queries=False,
    ),
    "speech": dict(
        title="话术洞察",
        queries=[
            "销售如何回应客户问题，客户随后怎样回应，是否约定下一步",
            "需求追问、方案解释、价格回应、试驾邀约和结束表达",
        ],
        group_queries=True,
    ),
    "growth": dict(
        title="增长卡点：通话时长与推进深度",
        queries=[
            "通话是否快速结束、原因是什么、是否取得需求信息",
            "长时间沟通在讨论什么，是否形成明确下一步",
        ],
        group_queries=True,
    ),
    "team": dict(
        title="团队提升与待验证发现",
        queries=[
            "可用于团队训练的需求诊断、异议回应和下一步确认",
            "客户拒绝、信息来源质疑、承诺边界及尚未归纳的新信号",
        ],
        group_queries=False,
    ),
}


def request_payload(
    run, section, refs, *, task="分析本批资料", completed=None
) -> dict[str, Any]:
    """只装入本批完整证据；全量目录由取证工具提供，不重复发送全库。"""
    return dict(
        payload_version=4,
        section=section,
        task=task,
        scope=run.meta["scope"],
        limitations=run.result["limitations"],
        evidence_refs=list(dict.fromkeys(refs)),
        evidence_sets=compact_evidence(run.evidence, refs, run.meta["scope"]),
        completed_sections=completed or {},
        available_filter_fields=run.result.get("filter_fields", []),
    )


def pack_evidence(run, client, section, refs):
    """按完整请求预算拆批，不截断原话。每批附全局基数，保留输出与工具余量。"""
    limit = min(12000, int(client.input_budget.limit * 0.60))
    batches, current = [], []
    base = [
        r
        for r in ("M/all_calls", "M/chapter/text_calls", "M/chapter/asr_calls")
        if r in run.evidence
    ]
    for ref in dict.fromkeys(refs):
        proposal = list(dict.fromkeys(base + current + [ref]))
        payload = request_payload(run, section, proposal)
        size = client.input_budget.count(
            dict(
                prompt=client.report_prompt("report", payload),
                payload=payload,
                schema=ReportAnalysis.model_json_schema(),
            )
        )
        if size > limit:
            if not current:
                raise ValueError("单条证据超过章节输入软预算")
            batches.append(list(dict.fromkeys(base + current)))
            current = [ref]
            check = request_payload(run, section, list(dict.fromkeys(base + current)))
            if (
                client.input_budget.count(
                    dict(
                        prompt=client.report_prompt("report", check),
                        payload=check,
                        schema=ReportAnalysis.model_json_schema(),
                    )
                )
                > limit
            ):
                raise ValueError("单条证据超过章节输入软预算")
        else:
            current.append(ref)
    if current:
        batches.append(list(dict.fromkeys(base + current)))
    return batches or [base]


async def select_chapter_evidence(run, index, section, groups):
    """主题检索＋分组检索＋普通案例；缺失组也保留，绝不补造高中低组。"""
    spec = CHAPTERS[section]
    refs, records = [], []
    for query in spec["queries"]:
        hits = await index.search(query, limit=4)
        refs.extend(h["ref"] for h in hits)
        records.append(dict(query=query, refs=[h["ref"] for h in hits]))
    if spec["group_queries"]:
        for group in groups.get(section, []):
            if not group["call_ids"]:
                continue
            query = spec["queries"][0]
            hits = await index.search(query, group["call_ids"], limit=2)
            refs.extend(h["ref"] for h in hits)
            # 普通案例采用稳定排序，避免只分析语义相似度最高的案例。
            representative = next(
                (c for c in index.chunks.values() if c["call_id"] in group["call_ids"]),
                None,
            )
            if representative:
                refs.append(representative["ref"])
            records.append(
                dict(
                    field=group["field"],
                    value=group["value"],
                    candidate_calls=len(group["call_ids"]),
                    refs=[h["ref"] for h in hits],
                    representative=representative["ref"] if representative else None,
                )
            )
    run.result.setdefault("retrieval", {})[section] = records
    run.checkpoint()
    return list(dict.fromkeys(refs))


async def analyze_task(run, client, budget, tools, payload, label):
    """发送可复查请求；失败只重试当前任务，不丢弃其他已完成章节。"""
    failure = None
    for attempt in range(1, 4):
        budget.check()
        tools.seen = set(payload["evidence_refs"])
        tools.records = []
        record = dict(
            section=payload["section"],
            label=label,
            attempt=attempt,
            input=deepcopy(payload),
            status="running",
        )
        filename = f"chapter_attempts/{payload['section']}-{label}-{attempt:02}.json"
        try:
            request = client.prepare_report_request("report", payload, ReportAnalysis)
            record.update(
                prompt=request.prompt,
                input=deepcopy(request.payload),
                prepared_budget=request.token_budget,
                output_schema=request.schema.model_json_schema(),
            )
            save_debug(run.directory, filename, record)
            run.meta["report_attempts"] += 1
            raw = await client.analyze_request(request)
            record["candidate"] = deepcopy(raw)
            result = report_output(raw)
            if payload["section"] in CHAPTERS:
                for item in result["findings"]:
                    item["section"] = payload["section"]
            record["status"] = "success"
            return result
        except ValueError as exc:
            failure = exc
            record.update(status="failed", error=error_record(exc, "chapter_analysis"))
            payload = dict(
                payload,
                validation_feedback=dict(
                    message="上次生成未完成，请依据原证据继续生成正文"
                ),
            )
        except BaseException as exc:
            record.update(status="failed", error=error_record(exc, "chapter_analysis"))
            raise
        finally:
            record.update(
                retrieval=deepcopy(tools.records),
                token_budget=deepcopy(client.last_budget),
            )
            save_debug(run.directory, filename, record)
            run.checkpoint()
    assert failure is not None
    raise failure


def combine(parts):
    """合并独立批次并去重；不把案例频次改写为总体发生率。"""
    result = dict(overview=[], findings=[], recommendations=[], limitations=[])
    for key in result:
        seen = set()
        for part in parts:
            for item in part[key]:
                identity = json.dumps(item, ensure_ascii=False, sort_keys=True)
                if identity not in seen:
                    result[key].append(deepcopy(item))
                    seen.add(identity)
    return result


def synthesis_payload(run, section, items):
    """汇总只携带工作记录和引用索引，完整原证据仍可通过工具取回。"""
    refs = list(
        dict.fromkeys(
            r
            for part in items.values()
            for group in ("overview", "findings", "recommendations")
            for item in part[group]
            for r in item["evidence_refs"]
        )
    )
    payload = request_payload(run, section, [], completed=items)
    payload["evidence_refs"] = list(dict.fromkeys(refs + ["M/all_calls"]))
    payload["evidence_sets"] = compact_evidence(
        run.evidence, ["M/all_calls"], run.meta["scope"]
    )
    payload["task"] = "综合已完成工作记录，不重新统计，不复述重复建议。"
    return payload


async def synthesize(run, client, budget, tools, section, completed, label):
    """按预算分层归纳全部工作记录，不隐式丢弃章节或截断陈述。"""
    nodes = list(completed.items())
    soft_limit = min(12000, int(client.input_budget.limit * 0.60))

    def fits(items):
        payload = synthesis_payload(run, section, items)
        return (
            client.input_budget.count(
                dict(
                    prompt=client.report_prompt("report", payload),
                    payload=payload,
                    schema=ReportAnalysis.model_json_schema(),
                )
            )
            <= soft_limit
        )

    for level in range(6):
        # 先检查每个独立节点；超大记录按完整陈述拆开，禁止把超大末节点漏检。
        normalized = []
        for key, node in nodes:
            if fits({key: node}):
                normalized.append((key, node))
                continue
            for group in ("overview", "findings", "recommendations", "limitations"):
                for index, item in enumerate(node[group]):
                    atom = dict(
                        overview=[], findings=[], recommendations=[], limitations=[]
                    )
                    atom[group] = [item]
                    atom_key = f"{key}_{group}_{index}"
                    if not fits({atom_key: atom}):
                        raise ValueError("单条汇总陈述超过上下文预算")
                    normalized.append((atom_key, atom))
        packages, current = [], {}
        for key, node in normalized:
            proposed = dict(current, **{key: node})
            if current and not fits(proposed):
                packages.append(current)
                current = {key: node}
            else:
                current = proposed
        if current:
            packages.append(current)
        if not packages:
            raise ValueError("没有可汇总的工作记录")
        reduced = []
        for index, package in enumerate(packages):
            output = await analyze_task(
                run,
                client,
                budget,
                tools,
                synthesis_payload(run, section, package),
                f"{label}-L{level}-{index}",
            )
            reduced.append((f"batch_{index}", output))
        if len(reduced) == 1:
            return reduced[0][1]
        nodes = reduced
    raise ValueError("汇总在预算内未收敛；已保存全部阶段结果")


async def generate_chapters(run, client, index, budget, tools, charts, groups):
    """五个业务章节 → 行动建议 → 经营总览，章节间通过工作记录交换结果。"""
    completed = run.result["report_sections"] = {}
    run.result["section_charts"] = charts
    for section in CHAPTERS:
        run.set_stage("chapter_" + section)
        try:
            text_refs = await select_chapter_evidence(run, index, section, groups)
            metric_refs = list(
                dict.fromkeys(
                    r["ref"] for chart in charts.get(section, []) for r in chart["rows"]
                )
            )
            if section == "growth" and "M/chapter/duration_median" in run.evidence:
                metric_refs.append("M/chapter/duration_median")
            packs = pack_evidence(run, client, section, metric_refs + text_refs)
            parts = []
            for i, refs in enumerate(packs):
                payload = request_payload(run, section, refs)
                if section == "team":
                    payload["prior_chapter_index"] = list(completed)
                parts.append(
                    await analyze_task(
                        run, client, budget, tools, payload, f"batch-{i}"
                    )
                )
            if section == "team":
                result = await synthesize(
                    run,
                    client,
                    budget,
                    tools,
                    section,
                    dict(completed, current=combine(parts)),
                    "team-integrate",
                )
            else:
                result = (
                    parts[0]
                    if len(parts) == 1
                    else await synthesize(
                        run,
                        client,
                        budget,
                        tools,
                        section,
                        {str(i): p for i, p in enumerate(parts)},
                        "merge",
                    )
                )
            completed[section] = result
        except (ValueError, RuntimeError) as exc:
            run.result["errors"].append(error_record(exc, "chapter_" + section))
            run.result.setdefault("failed_sections", []).append(section)
        save_debug(run.directory, "work_ledger.json", completed)
        run.checkpoint()
    if not completed:
        raise ValueError("没有成功完成的业务章节")
    run.set_stage("action_summary")
    actions = await synthesize(
        run, client, budget, tools, "actions", completed, "actions"
    )
    run.result["action_summary"] = actions
    run.checkpoint()
    run.set_stage("executive_overview")
    overview = await synthesize(
        run,
        client,
        budget,
        tools,
        "summary",
        dict(completed, actions=actions),
        "overview",
    )
    final = combine(list(completed.values()))
    final["overview"] = overview["overview"]
    final["recommendations"] = actions["recommendations"]
    final["limitations"] = list(
        dict.fromkeys(
            final["limitations"] + actions["limitations"] + overview["limitations"]
        )
    )
    run.result["report"] = final
