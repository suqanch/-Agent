"""用离线测试样本完整运行报告流程，生成 HTML；不连接真实模型或数据库。"""

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/auto_weekly")]
from report_test import write_fixture
from stratified_test import ObservingClient, fixture
from snapshot_test import MetricsTest

from apps.auto_weekly.common.files import new_id
from apps.auto_weekly.reporting.weekly import run_legacy_report as run_report


class PreviewClient(ObservingClient):
    async def analyze(self, kind, payload, schema):
        if kind == "asr":
            return await super().analyze(kind, payload, schema)

        def item(text, ref, section=None):
            result = dict(text=text, evidence_refs=[ref])
            if section:
                result["section"] = section
            return result

        findings = [
            item(
                "高意向映射分组计数为 {{M/sample_metrics/intent/values/0/calls}}，仅代表本次映射观察。",
                "M/sample_metrics/intent/values/0/calls",
                "lead_quality",
            ),
            item(
                "日期、时段与客户确认的交集计数为 {{M/sample_metrics/appointment/calls}}，不代表实际到店。",
                "M/sample_metrics/appointment/calls",
                "appointment",
            ),
            item(
                "通话时长分布可用于选择后续复核样本，不能据此判断业务效果。",
                "M/duration_bands/values/0/calls",
                "growth",
            ),
        ]
        summary = [r for r in payload["asr_sampling_summary"] if r["kind"] == "value" and r["value"] == "强"]
        first, second = summary
        prefix = "S/" + first["stratum_id"] + "/"
        first_ref, second_ref = prefix + "1/success_calls", prefix + "2/success_calls"
        findings.append(dict(
            text="原值“强”层首轮成功样本计数为 {{" + first_ref + "}}，后轮成功样本计数为 {{" + second_ref + "}}。固定配额仅供样本观察，不能外推总体。",
            evidence_refs=[first_ref, second_ref], section="lead_quality",
        ))
        quotes = payload["evidence_groups"]["asr_quotes"]
        repeated = [q for q in quotes if q.get("sampling", {}).get("value") == "强"]
        if repeated:
            first_quote = next(q for q in repeated if q["sampling"]["round"] == 1)
            second_quote = next(q for q in repeated if q["sampling"]["round"] == 2)
            findings.append(dict(text="该意向层的不同抽样轮次均出现购车时间表达，属于样本内重复观察，仍需后续确认计划。", evidence_refs=[first_quote["ref"], second_quote["ref"]], section="lead_quality"))
        if quotes:
            findings.append(
                item(
                    "核对样本包含问候表达，仅说明该片段，不能推断员工身份或整体话术水平。",
                    quotes[0]["ref"],
                    "speech",
                )
            )
        return dict(
            overview=[
                item(
                    "离线演示样本：通话总数为 {{M/all_calls}}，平均时长为 {{M/duration/mean_seconds}} 秒。",
                    "M/all_calls",
                )
                | {"evidence_refs": ["M/all_calls", "M/duration/mean_seconds"]},
                item(
                    "预约数据需区分条件交集与实际到店，本报告仅描述已观察证据。",
                    "M/sample_metrics/appointment/calls",
                ),
            ],
            findings=findings,
            recommendations=[
                item(
                    "建议核对预约条件的记录与后续到店数据，再检验预约跟进流程。",
                    "M/sample_metrics/appointment/calls",
                )
            ],
            limitations=["这是固定虚构数据的离线版式演示，不代表真实经营情况。"],
        )


async def main():
    root = ROOT / "outputs/auto_weekly" / ("html-preview-" + new_id())
    root.mkdir(parents=True)
    _, mapping = MetricsTest().fixture()
    data = fixture((("强", 12), ("一般", 11), ("待联系", 3), (None, 2), (("强", "一般"), 2)))
    write_fixture(root, data)
    mapping_file = root / "preview_mapping.json"
    import json

    mapping_file.write_text(json.dumps(mapping, ensure_ascii=False))
    directory, status = await run_report(
        root,
        "fixture",
        mapping_file,
        root / "unused",
        client_factory=lambda _: PreviewClient(),
    )
    print(directory / "report.html")
    assert status != "failed"


if __name__ == "__main__":
    asyncio.run(main())
