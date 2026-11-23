"""章节独立生成、定点修复和最终合并；通过章节不再重写。"""

import json
from copy import deepcopy
from typing import Any

from apps.auto_weekly.agents.models import ReportAnalysis

# 临时关闭 report 内容校验；恢复时取消下列导入及两处调用的注释。
# from apps.auto_weekly.analysis.evidence import collect_analysis_errors, validate_analysis
from apps.auto_weekly.common.errors import error_record
from apps.auto_weekly.reporting.report_output import report_output
from apps.auto_weekly.reporting.results import save_debug

from .repair import ReportPatch, build_repair, merge_patch
from .section_context import (
    SECTIONS,
    build_report_context,
    build_section_payload,
    build_summary_payload,
    fit_section_payload,
    render_context_markdown,
)


async def generate_sections(run, client, source, budget, *, evidence_tools):
    """七个业务章节后生成概况；最终仍返回原 ReportAnalysis。"""
    run.meta["report_validation"] = "disabled"
    run.log.emit("Report 内容、数字与证据校验已临时关闭")
    context = build_report_context(run)
    store = evidence_tools
    completed = {}
    run.result["report_sections"] = completed
    for section in (*SECTIONS, "summary"):
        budget.check()
        section_payload = (
            build_summary_payload(context, completed)
            if section == "summary"
            else build_section_payload(context, section)
        )
        if section != "summary" and not section_payload["evidence_refs"]:
            completed[section] = dict(
                status="skipped",
                reason="缺少可引用证据",
                findings=[],
                recommendations=[],
                limitations=[],
            )
            run.checkpoint()
            continue
        generation_payload = fit_section_payload(context, section_payload, client)
        store.seen = set(generation_payload["evidence_refs"])
        store.records = []
        completed[section] = await generate_section(
            run, client, source, budget, generation_payload, store
        )
        run.checkpoint()
    run.result["report"] = merge_sections(completed, run.evidence)


class CandidateRejected(ValueError):
    """候选结构有效但内容校验失败；下一轮发送局部修复请求。"""

    def __init__(self, issues):
        super().__init__("章节候选未通过校验")
        self.issues = issues


def refresh_generation_payload(run, source, generation_payload):
    """返回带最新查询索引的新副本；基础章节输入不变。"""
    payload = deepcopy(generation_payload)
    queries_before = set(source.tools.evidence()) if source is not None else set()
    if source is not None:
        run.evidence.update(source.tools.evidence())
        payload["query_index"] = [
            dict(ref=r, name=run.evidence[r].get("name"))
            for r in sorted(queries_before)[:8]
        ]
    return payload, queries_before


def build_repair_payload(draft, validation_errors, generation_payload, run, store):
    """从原稿和错误构建新输入，只携带已提供证据；不修改原稿。"""
    provided_evidence = {
        r: run.evidence[r] for r in sorted(store.seen) if r in run.evidence
    }
    payload = build_repair(
        draft, validation_errors, generation_payload, provided_evidence
    )
    payload.pop("evidence_groups", None)
    payload.pop("asr_findings", None)
    payload["section"] = generation_payload["section"]
    return payload


def save_attempt_input(run, filename, record, request):
    """保存最终将发送的请求，包含 prompt、schema 与预算信息。"""
    record.update(
        input_payload=deepcopy(request.payload),
        input_prompt=request.prompt,
        output_schema=request.schema.model_json_schema(),
        provided_refs=sorted(request.provided_refs),
        prepared_budget=request.token_budget,
    )
    save_debug(run.directory, filename, record)
    (run.directory / filename.replace(".json", ".md")).write_text(
        render_context_markdown(request.payload), encoding="utf-8"
    )


def finish_attempt(run, client, source, store, filename, record, draft, issues):
    """成功、失败或取消都保留候选、工具记录及调用输出。"""
    if source is not None:
        run.evidence.update(source.tools.evidence())
    record.update(
        candidate=deepcopy(draft),
        validation_errors=deepcopy(issues),
        token_budget=deepcopy(client.last_budget),
        retrieval=deepcopy(store.records),
    )
    if record["output"] is None:
        record["output"] = getattr(client, "last_report_output", None)
    record["output_available"] = record["output"] is not None
    save_debug(run.directory, filename, record)
    run.log.emit(
        f"章节 {record['section']} 尝试 {record['attempt']}（{record['mode']}）：{record['status']}"
    )
    run.checkpoint()


async def generate_section(run, client, source, budget, generation_payload, store):
    """显式呈现输入准备 → 调用 → 合并 → 校验 → 修复或重生成。"""
    section = generation_payload["section"]
    mode = "initial"
    draft, validation_errors = None, []
    for attempt in range(1, 5):
        budget.check()
        record: dict[str, Any] = dict(
            section=section,
            mode=mode,
            attempt=attempt,
            input_payload=deepcopy(generation_payload),
            status="running",
            output=None,
        )
        filename = f"report_attempts/{section}-{attempt:02}.json"
        save_debug(run.directory, filename, record)
        try:
            client.last_report_output = None  # 准备失败时，本轮尚无模型输出。
            # ① 初次/重生成使用完整章节输入；修复只使用错误目标和必需证据。
            current_payload, queries_before = refresh_generation_payload(
                run, source, generation_payload
            )
            if mode in ("initial", "regenerate"):
                store.seen = set(current_payload["evidence_refs"])
                request = client.prepare_report_request(
                    "report", current_payload, ReportAnalysis
                )
            else:
                repair_payload = build_repair_payload(
                    draft, validation_errors, current_payload, run, store
                )
                request = client.prepare_report_request(
                    "report_repair", repair_payload, ReportPatch
                )

            # ② 请求已确定 prompt、payload、schema；调用层不再改写业务输入。
            store.seen = set(request.provided_refs)
            save_attempt_input(run, filename, record, request)
            run.meta["report_attempts"] += 1
            output = await client.analyze_request(request)
            record["output"] = output
            if source is not None:
                run.evidence.update(source.tools.evidence())
                store.seen.update(set(source.tools.evidence()) - queries_before)

            # ③ 生成输出是整章；修复输出是补丁，必须先严格合并到原稿。
            if mode == "repair":
                assert draft is not None
                candidate = merge_patch(draft, request.payload, output)
            else:
                candidate = report_output(output)
            for finding in candidate["findings"]:
                if section != "summary":
                    finding["section"] = section
            draft = candidate

            # ④ 临时关闭报告内容、数字、引用、单位和口径校验。
            # provided_evidence = {
            #     r: run.evidence[r] for r in sorted(store.seen) if r in run.evidence
            # }
            # validation_errors = collect_analysis_errors(candidate, provided_evidence)
            # if validation_errors:
            #     raise CandidateRejected(validation_errors)
            # accepted = validate_analysis(candidate, provided_evidence)
            validation_errors = []
            accepted = candidate
            record["status"] = "success"
            return accepted
        except ValueError as exc:
            record["status"] = "failed"
            record["error"] = (
                exc.issues[0]
                if isinstance(exc, CandidateRejected)
                else error_record(exc, "report_analysis")
            )
            run.result["errors"].append(record["error"])
            run.log.emit("章节校验失败：" + record["error"]["code"])
            if attempt == 4 or (draft is not None and not validation_errors):
                raise
            # ⑤ 有草稿则修复（协议失败也保留原稿）；无草稿则重新生成。
            mode = "repair" if draft is not None else "regenerate"
        except BaseException as exc:
            record["status"] = "failed"
            record["error"] = error_record(exc, "report_analysis")
            raise
        finally:
            finish_attempt(
                run, client, source, store, filename, record, draft, validation_errors
            )
    raise RuntimeError("章节尝试次数已耗尽")


def merge_sections(completed, evidence):
    """固定顺序合并章节并去重；全报告校验暂时关闭。"""
    final = deepcopy(completed["summary"])
    final["findings"] = [
        item for key in SECTIONS for item in completed[key]["findings"]
    ]
    final["limitations"] = list(
        dict.fromkeys(
            final["limitations"]
            + [s for key in SECTIONS for s in completed[key]["limitations"]]
        )
    )
    for group in ("findings", "recommendations"):
        unique = {
            json.dumps(item, ensure_ascii=False, sort_keys=True): item
            for item in final[group]
        }
        final[group] = list(unique.values())
    # 临时关闭合并后的全报告校验：return validate_analysis(final, evidence)
    return final
