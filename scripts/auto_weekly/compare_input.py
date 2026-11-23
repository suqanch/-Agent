"""离线比较输入层 v1/v2；只使用仓库测试样本，不访问数据库或模型。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests/auto_weekly")]

from report_test import MAPPING, SCOPE, data_fixture
from snapshot_test import MetricsTest

from apps.auto_weekly.analysis.metrics import calculate
from apps.auto_weekly.analysis.model_input import build_metric_catalog, build_payload
from apps.auto_weekly.reporting.results import mapping_summary


def legacy_refs(value, path=""):
    if isinstance(value, dict):
        if value.get("status") == "pending_mapping":
            return []
        return [
            r
            for k, child in sorted(value.items())
            if k
            not in (
                "call_ids",
                "unknown_call_ids",
                "conflict_call_ids",
                "feature_sets",
                "value",
            )
            for r in legacy_refs(
                child, path + "/" + k.replace("~", "~0").replace("/", "~1")
            )
        ]
    if isinstance(value, list):
        return [
            r
            for i, child in enumerate(value)
            for r in legacy_refs(child, path + "/" + str(i))
        ]
    return ["M" + path] if type(value) in (int, float) else []


def compare(data, mapping):
    metrics = calculate(data, mapping)
    limits = metrics.pop("issues", [])
    summary = mapping_summary(mapping, "fixture")
    result = dict(
        meta=dict(scope=SCOPE),
        metrics=metrics,
        mapping=summary,
        asr=dict(reviews=[], coverage={}),
        limitations=limits,
    )
    refs = legacy_refs(metrics)
    old = dict(
        scope=SCOPE,
        metrics=metrics,
        pending_features=summary["pending_features"],
        mapping=summary,
        asr_reviews=[],
        asr_coverage={},
        limitations=limits,
        available_numeric_refs=refs,
        available_quote_refs=[],
    )
    catalog, unavailable, diagnostics = build_metric_catalog(metrics, summary, SCOPE)
    new = build_payload(result, catalog, unavailable, diagnostics)
    byte_size = lambda value: len(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    )
    # 正常原始分布每行的 counts/percent 必须保留，不能为缩短输入删业务分布。
    for path in refs:
        if "/values/" in path and path.endswith(("/calls", "/percent")):
            assert path in catalog or any(
                path.startswith("M" + e.get("path", "") + "/values/")
                for e in unavailable
                if e["status"] == "no_observations"
            )
    for ref in refs:
        if ref.startswith("M/cross/") and ref.endswith(
            (
                "/calls",
                "/date_calls",
                "/slot_calls",
                "/confirmed_calls",
                "/date_slot_calls",
                "/locked_calls",
                "/locked_percent",
                "/next_step_calls",
                "/next_step_percent",
                "/high_calls",
                "/high_percent",
            )
        ):
            assert ref in catalog
    return dict(
        v1_bytes=byte_size(old),
        v2_bytes=byte_size(new),
        v1_refs=len(refs),
        v2_refs=len(catalog),
        filtered=diagnostics["filtered"],
        missing_definitions=diagnostics["missing_definitions"],
    )


def main():
    default = json.loads(MAPPING.read_text())
    data, mapped = MetricsTest().fixture()
    result = dict(
        default_mapping=compare(data_fixture(), default),
        confirmed_mapping=compare(data, mapped),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
