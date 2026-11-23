"""离线准备章节JSON：保留来源，按专题整理可读文本，不调用模型或数据库。"""

import json
from collections import defaultdict
from pathlib import Path

from .tag_policy import aggregate_tags, prepare_tag_statistics, usable_records
from .topic_materials import prepare_topics

BANDS = ("0–10s", "10–30s", "30–60s", "60–180s", ">180s")


def duration_bands(calls):
    """五档右端包含；非法时长由主统计单独报告。"""
    counts = dict.fromkeys(BANDS, 0)
    for row in calls:
        value = row.get("duration")
        if not isinstance(value, (int, float)) or value < 0:
            continue
        index = next((i for i, end in enumerate((10, 30, 60, 180)) if value <= end), 4)
        counts[BANDS[index]] += 1
    return counts


def sample_limit(value):
    """环境配置和运行记录共用校验，禁止零、负数、小数或布尔值。"""
    text = str(value).strip()
    if not text.isascii() or not text.isdigit() or int(text) <= 0:
        raise ValueError("AUTO_WEEKLY2_TAG_ASR_SAMPLES必须是正整数")
    return int(text)


def tag_samples(calls, records, limit=10):
    """每tag从有效沟通中稳定选最多limit通；保留没有合格案例的tag。"""
    limit = sample_limit(limit)
    effective = {
        r["call_id"]
        for r in calls
        if isinstance(r.get("duration"), (int, float)) and r["duration"] > 10
    }
    groups = defaultdict(set)
    for row in usable_records(records):
        if str(row.get("tag_value") or "").strip():
            groups[row["tag_name"]]  # 确保零候选tag也有分析入口。
            if row["call_id"] in effective:
                groups[row["tag_name"]].add(row["call_id"])
    return [
        dict(tag_name=name, candidate_calls=len(ids), call_ids=sorted(ids)[:limit])
        for name, ids in sorted(groups.items())
    ]


def read_rows(directory, name):
    """必要源文件缺失时报错，不把缺失误当成业务空结果。"""
    with (directory / (name + ".jsonl")).open(encoding="utf-8") as file:
        return [json.loads(line) for line in file if line.strip()]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    temporary.replace(path)


def prepare_materials(directory):
    """仅重建prepared；历史源文件不变，旧运行未采集的新案例ASR明确标缺失。"""
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text())
    limit = sample_limit(manifest.get("sampling", {}).get("tag_asr_samples", 10))
    calls = read_rows(directory, "01_calls")
    records = usable_records(read_rows(directory, "02_tag_records"))
    details = read_rows(directory, "03_details")
    segments = read_rows(directory, "06_asr")
    intent = read_rows(directory, "04_intent_samples")
    speech = read_rows(directory, "05_speech_samples")
    groups = tag_samples(calls, records, limit)
    selected = {cid for group in groups for cid in group["call_ids"]} | {
        r["call_id"] for r in intent + speech
    }
    tags, detail_map, asr = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in records:
        if row["call_id"] in selected:
            tags[row["call_id"]].append({k: row[k] for k in ("tag_name", "tag_value")})
    for row in details:
        if row["call_id"] in selected:
            detail_map[row["call_id"]].append(row)
    for row in segments:
        if row["call_id"] in selected:
            asr[row["call_id"]].append(row)
    out = directory / "prepared"
    cases, mapping = [], []
    for cid in sorted(selected):
        texts, refs = [], []
        for number, row in enumerate(
            sorted(asr[cid], key=lambda r: (r["begin"], r["id"])), 1
        ):
            texts.append(
                dict(
                    segment_no=number,
                    **{k: row[k] for k in ("spk", "begin", "end", "text")},
                )
            )
            refs.append(dict(segment_no=number, id=row["id"], task_id=row["task_id"]))
        case_details = [
            dict(
                detail_no=i, **{k: r[k] for k in ("type", "label_name", "text_result")}
            )
            for i, r in enumerate(detail_map[cid], 1)
        ]
        cases.append(
            dict(
                call_id=cid,
                tags=tags[cid],
                details=case_details,
                asr=texts,
                asr_status="available" if texts else "missing",
            )
        )
        mapping.append(
            dict(
                call_id=cid,
                asr=refs,
                details=[
                    dict(detail_no=i, id=r.get("id"))
                    for i, r in enumerate(detail_map[cid], 1)
                ],
            )
        )
    clean = lambda rows: [
        {k: v for k, v in row.items() if k != "account_id"} for row in rows
    ]
    # 从来源记录按当前用途重算，旧运行的姓名/长文本统计不会带回prepared。
    tag_counts, coverage = aggregate_tags(records)
    stats = json.loads((directory / "statistics.json").read_text())
    stats["duration_bands"] = duration_bands({r["call_id"]: r for r in calls}.values())
    scope = json.loads((directory / "manifest.json").read_text())["scope"]
    write_json(
        out / "运行范围.json",
        dict(
            scope=scope,
            rules=dict(
                tag_sampling=f"duration>10; 每tag按call_id取前{limit}通",
                intent="detail type=2, label_name=客户意向; 0<=score<=10; low<5, middle_high>=5",
                funnel="总通话 -> duration>10 -> duration>10且合法意向>=5",
            ),
        ),
    )
    write_json(out / "统计.json", stats)
    write_json(out / "02-标签统计分析.json", prepare_tag_statistics(records))
    # 旧逐tag全量原值仅保留追溯，不再作为模型输入入口。
    old = out / "03-标签分析"
    if old.exists():
        archive = out / "archive/旧版逐标签材料"
        archive.parent.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            old.rename(archive)
    prepare_topics(
        out, groups, cases, coverage, speech, write_json, samples_per_tag=limit
    )
    write_json(
        out / "04-通话转化漏斗.json",
        dict(funnel=stats["funnel"], intent=stats["intent"], samples=clean(intent)),
    )
    write_json(
        out / "05-话术质量.json",
        dict(samples=clean(speech), topic_index="05-话术分析/索引.json"),
    )
    write_json(out / "案例文本.json", cases)
    write_json(out / "来源映射.json", mapping)
    return out
