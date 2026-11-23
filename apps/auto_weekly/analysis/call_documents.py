"""从不可变快照构建销售通话资料；统计字段与模型解释材料分别保存。"""

import hashlib
import json
import math
from collections import defaultdict

TEXT_LABELS = {"摘要", "通话小结", "AI总结"}
FILTER_LABELS = {
    "营销意向",
    "用户购买意向",
    "客户意向",
    "客户情绪",
    "员工情绪",
    "顾客态度",
    "试驾意愿",
    "客户是否同意到店看车",
    "客户到店预约时间",
    "客户是否同意邀约到店看车",
    "客户邀约到店看车预约时间",
    "关注点",
    "意向品牌",
    "付款方式",
    "用车场景",
    "旧车处理方式",
    "客户消费力",
}
VERSION = "call-documents-v1"


def digest(value):
    """稳定摘要用于资料、片段及索引身份；不依赖文件修改时间。"""
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()


def sales_data(data):
    """仅创建销售子集视图，不修改输入；所有关联表一并按 call_id 过滤。"""
    calls = [r for r in data["calls"] if r.get("call_category") == "car_sales"]
    ids = {r["call_id"] for r in calls}
    return {
        name: calls if name == "calls" else [r for r in rows if r.get("call_id") in ids]
        for name, rows in data.items()
    }


def duration_band(value):
    """细分时长用于选案例和画图，不作为有效性或意向判定。"""
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        return "缺失或无效"
    for edge, label in (
        (20, "不足20秒"),
        (40, "20–39秒"),
        (60, "40–59秒"),
        (120, "60–119秒"),
    ):
        if value < edge:
            return label
    return "120秒及以上"


def build_documents(data):
    """一通电话一份资料：摘要、小结、AI总结，然后是左右声道合并片段。

    parts 保留逐条来源，text 为拼接阅读视图。tag 与其他 detail 仅作为元数据，
    不把原有情绪或建议伪装为客户原话，也不生成新的业务标签。
    """
    tags, details, segments = (defaultdict(list) for _ in range(3))
    for name, target in (
        ("tags", tags),
        ("details", details),
        ("asr_segments", segments),
    ):
        for row in data.get(name, []):
            target[row["call_id"]].append(row)
    documents = []
    for call in sorted(data["calls"], key=lambda r: r["call_id"]):
        if call.get("call_category") != "car_sales":
            continue
        call_id = call["call_id"]
        fields = defaultdict(set)
        for row in tags[call_id]:
            value = row.get("tag_value")
            if value is not None and str(value).strip():
                fields["tag:" + row["tag_name"]].add(str(value).strip())
        for row in details[call_id]:
            value = row.get("text_result")
            if (
                row["label_name"] not in TEXT_LABELS
                and value is not None
                and str(value).strip()
            ):
                # type 是来源的一部分；同名不同 type 不能擅自合并为同一指标。
                fields[f"detail:{row['type']}:{row['label_name']}"].add(
                    str(value).strip()
                )
        parts = []
        for row in sorted(
            details[call_id], key=lambda r: (r["label_name"], str(r["id"]))
        ):
            text = row.get("text_result")
            if (
                row["label_name"] in TEXT_LABELS
                and isinstance(text, str)
                and text.strip()
            ):
                parts.append(
                    dict(
                        source="analysis_text",
                        label=row["label_name"],
                        record_id=str(row["id"]),
                        detail_type=row["type"],
                        text=text,
                    )
                )
        invalid_segments = 0
        valid_segments = []
        for row in segments[call_id]:
            if not isinstance(row.get("text"), str) or not row["text"].strip():
                continue
            if type(row.get("begin")) not in (int, float) or not math.isfinite(
                row["begin"]
            ):
                invalid_segments += 1
                continue
            valid_segments.append(row)
        for row in sorted(
            valid_segments,
            key=lambda r: (
                r["begin"],
                (0, r["id"]) if type(r["id"]) is int else (1, str(r["id"])),
            ),
        ):
            parts.append(
                dict(
                    source="asr",
                    label="ASR片段",
                    record_id=str(row["id"]),
                    task_id=row.get("task_id"),
                    spk=row.get("spk"),
                    begin=row["begin"],
                    end=row.get("end"),
                    text=row["text"],
                )
            )
        metadata = dict(
            call_category="car_sales",
            start_time=call.get("start_time"),
            duration=call.get("duration"),
            duration_band=duration_band(call.get("duration")),
            fields={k: sorted(v) for k, v in sorted(fields.items())},
            has_asr=bool(valid_segments),
            invalid_segments=invalid_segments,
        )
        documents.append(
            dict(
                call_id=call_id,
                metadata=metadata,
                parts=parts,
                text="\n\n".join(
                    f"【{p['label']}｜{p['record_id']}】\n{p['text']}" for p in parts
                ),
            )
        )
    return documents


def chunk_documents(documents, token_budget, max_tokens=640):
    """按来源片段切块；超长片段逐段二分，保留原文字符位置而不摘要。

    分块不会跨来源，因而即使混合文档入库，ASR 引用仍能准确回到原片段。
    """
    chunks = []
    for doc in documents:
        for part in doc["parts"]:
            pending = [(0, len(part["text"]))]
            while pending:
                start, end = pending.pop(0)
                text = part["text"][start:end]
                if token_budget.count(text) > max_tokens:
                    if end - start <= 1:
                        raise ValueError("单字符超过资料分块预算")
                    middle = (start + end) // 2
                    pending[0:0] = [(start, middle), (middle, end)]
                    continue
                identity = [VERSION, doc["call_id"], part, start, end]
                ref = ("A/" if part["source"] == "asr" else "D/") + digest(identity)[
                    :24
                ]
                chunks.append(
                    dict(
                        ref=ref,
                        call_id=doc["call_id"],
                        text=text,
                        source=part["source"],
                        label=part["label"],
                        provenance={k: v for k, v in part.items() if k != "text"},
                        start=start,
                        end=end,
                        metadata=doc["metadata"],
                    )
                )
    return chunks


def text_evidence(chunk, scope):
    """程序登记原始文本引用；只证明来源一致，不声称内容已人工核实。"""
    return dict(
        kind=chunk["source"],
        group="asr" if chunk["source"] == "asr" else "analysis_text",
        name=chunk["label"],
        quote=chunk["text"],
        call_id=chunk["call_id"],
        scope=scope,
        **chunk["provenance"],
        source_start=chunk["start"],
        source_end=chunk["end"],
        context=dict(
            duration_band=chunk["metadata"]["duration_band"],
            raw_fields={
                k: v
                for k, v in chunk["metadata"]["fields"].items()
                if k.split(":")[-1] in FILTER_LABELS
            },
        ),
        definition="快照已有转写原文"
        if chunk["source"] == "asr"
        else "快照已有分析文本，并非客户原话",
        limitations="来源可定位；检索样本不能外推总体，已有总结可能存在误差。",
    )
