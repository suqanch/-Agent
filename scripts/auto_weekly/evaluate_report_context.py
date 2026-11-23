"""离线对比历史首次输入、无损压缩及分章输入；不调用模型或数据库。"""

import argparse
import json
from pathlib import Path

from apps.auto_weekly.agents.client import AnalysisClient
from apps.auto_weekly.agents.input_budget import InputBudget
from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.reporting.section_context import (
    SECTIONS,
    build_section_payload,
    compact_evidence,
    fit_section_payload,
    render_context_markdown,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    run = args.run_dir
    result = json.loads((run / "analysis.json").read_text())
    catalog = json.loads((run / "evidence.json").read_text())
    attempts = sorted((run / "report_attempts").glob("*.json"))
    original = json.loads(attempts[0].read_text())["input_payload"]
    budget = InputBudget({})
    client = object.__new__(AnalysisClient)
    client.input_budget = budget
    context = dict(
        scope=result["meta"]["scope"],
        catalog=catalog,
        asr=result["asr"],
        mapping=result["mapping"],
        unavailable=original.get("unavailable_metrics", []),
        limitations=result["limitations"],
    )
    args.output_dir.mkdir(parents=True, exist_ok=False)
    rows = {}
    for section in (*SECTIONS, "summary"):
        payload = build_section_payload(context, section)
        if section != "summary" and not payload["evidence_refs"]:
            rows[section] = {"status": "skipped"}
            continue
        payload = fit_section_payload(context, payload, client)
        prepared = client.prepare_report_input("report", payload, ReportAnalysis)
        rows[section] = dict(
            payload_tokens=budget.count(prepared),
            prompt_payload_schema_tokens=client.last_budget["input_tokens"],
            evidence_count=len(payload["evidence_refs"]),
        )
        (args.output_dir / f"{section}.json").write_text(
            json.dumps(prepared, ensure_ascii=False, indent=2)
        )
        (args.output_dir / f"{section}.md").write_text(
            render_context_markdown(prepared)
        )
    compact = dict(
        scope=context["scope"],
        evidence_sets=compact_evidence(catalog, catalog, context["scope"]),
    )
    summary = dict(
        estimated=True,
        tokenizer=budget.identity,
        original_payload_tokens=budget.count(original),
        full_evidence_tokens=budget.count(catalog),
        compact_full_evidence_tokens=budget.count(compact),
        chapters=rows,
        limitations="离线输入估算；汇总未包含真实生成章节；未测服务 usage、质量和耗时，所有实际 API 请求仍独立执行硬预算检查。",
    )
    (args.output_dir / "comparison.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2)
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
