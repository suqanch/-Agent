"""每专题生成一份“元数据＋文本”；通话编号供引用，数据库ID另存映射。"""

import json
from pathlib import Path

ROUTES = Path(__file__).resolve().parents[1] / "resources/topic_routes.json"


def clip_asr(case, max_chars):
    """按完整片段截取ASR前缀，保留原片段编号和时间以便回查。"""
    kept, size = [], 0
    original = case["asr"]
    for segment in original:
        length = len(segment["text"])
        if size + length > max_chars:
            break
        kept.append(segment)
        size += length
    return dict(
        case,
        asr=kept,
        asr_status="truncated" if len(kept) < len(original) else case["asr_status"],
        asr_excerpt=dict(
            max_chars=max_chars,
            original_chars=sum(len(s["text"]) for s in original),
            kept_chars=size,
            original_segments=len(original),
            kept_segments=len(kept),
            truncated=len(kept) < len(original),
        ),
    )


def assign_topics(pools, limit):
    """同章一通只分配一个专题；逐轮填槽，优先相关标签，再用候选补位。

    增广分配可把占用的候选移到其他空位，避免一个专题先取满导致另一专题无样本。
    每轮先处理候选较少的专题，分配和输出顺序均稳定。
    """
    owners, assigned = {}, {}
    order = sorted(range(len(pools)), key=lambda i: (len(pools[i]), i))

    def claim(slot, seen):
        candidates = pools[slot[0]]
        # 先用空闲通话；只有没有空闲时才调整已有分配。
        for cid in candidates:
            if cid not in owners:
                owners[cid] = slot
                assigned[slot] = cid
                return True
        for cid in candidates:
            if cid in seen:
                continue
            seen.add(cid)
            if claim(owners[cid], seen):
                owners[cid] = slot
                assigned[slot] = cid
                return True
        return False

    for round_no in range(limit):
        changed = False
        for topic in order:
            changed |= claim((topic, round_no), set())
        if not changed:
            break
    return [
        {cid for (topic, _), cid in assigned.items() if topic == i}
        for i in range(len(pools))
    ]


def topic_cases(cases, names, samples, speech, is_speech):
    """合并既有tag样本，员工专题再加入优秀候选；内部ID去重，不补选通话。"""
    ids = {cid for name in names for cid in samples.get(name, [])}
    if is_speech:
        ids.update(r["call_id"] for r in speech)
    relevant = set(names) | {"是否本人", "营销通话小结"}
    labels = {"客户意向判断依据"}
    if is_speech:
        relevant |= {"客户问题清单", "用户异议分析", "客户情绪", "是否同意添加微信"}
        labels |= {"客户情绪", "沟通建议"}
    # 排序使每次重建的通话序号稳定；不依赖传入列表顺序。
    unique = {c["call_id"]: c for c in cases if c["call_id"] in ids}
    return [
        dict(
            c,
            tags=[t for t in c["tags"] if t["tag_name"] in relevant],
            details=[
                d
                for d in c["details"]
                if (d["type"] == 2 and d["label_name"] == "客户意向")
                or d["label_name"] in labels
            ],
        )
        for _, c in sorted(unique.items())
    ]


def format_call(number, case, candidate_groups):
    """整通格式化：标签、既有分析、建议、原文分开；不推测说话人角色。"""
    lines = [f"【通话{number}】"]
    if candidate_groups:
        lines.append("优秀候选入选依据（仍需原文核验）：" + "、".join(candidate_groups))
    lines.append("标签：")
    lines.extend(f"- {t['tag_name']}：{t['tag_value']}" for t in case["tags"])
    if not case["tags"]:
        lines.append("无相关标签")
    lines.append("已有AI分析与建议（不等于原话或已证实事实）：")
    for detail in case["details"]:
        lines.append(
            f"[明细{detail['detail_no']}，type={detail['type']}] "
            f"{detail['label_name']}：{detail['text_result']}"
        )
    if not case["details"]:
        lines.append("未提供")
    lines.append("ASR原文：")
    for segment in case["asr"]:
        lines.append(
            f"[片段{segment['segment_no']}，说话人{segment['spk']}，"
            f"{segment['begin']}—{segment['end']}] {segment['text']}"
        )
    excerpt = case.get("asr_excerpt", {})
    if excerpt.get("truncated"):
        lines.append(
            f"[ASR已截断：仅保留开头{excerpt['kept_chars']}字符、"
            f"{excerpt['kept_segments']}/{excerpt['original_segments']}个完整片段；"
            "后续原文未输入，不能据此断言后续未发生回应或约定。]"
        )
    elif not case["asr"]:
        lines.append("ASR缺失，不能将标签或AI分析当作原话")
    return "\n".join(lines)


def archive_obsolete(out, folder, active):
    """迁移旧批次及改名前的专题文件，保留历史；当前入口只认索引。"""
    for old in (out / folder).glob("*.json"):
        if old.name != "索引.json" and old.name not in active:
            target = out / "archive" / folder / old.name
            target.parent.mkdir(parents=True, exist_ok=True)
            # 名称已被历史占用时不覆盖旧证据。
            if target.exists():
                if target.read_bytes() == old.read_bytes():
                    old.unlink()
                    continue
                suffix = 2
                while target.with_name(f"{target.stem}-{suffix}.json").exists():
                    suffix += 1
                target = target.with_name(f"{target.stem}-{suffix}.json")
            old.rename(target)


def prepare_topics(
    out,
    groups,
    cases,
    coverage,
    speech,
    write_json,
    samples_per_tag=10,
    calls_per_topic=10,
    asr_max_chars=1500,
):
    """同章专题去重且每专题限量；只落盘写作材料。"""
    routes = json.loads(ROUTES.read_text(encoding="utf-8"))
    samples = {g["tag_name"]: g["call_ids"] for g in groups}
    coverage_map = {r["tag_name"]: r["nonempty_calls"] for r in coverage}
    references = {}
    for section, folder in (("用户洞察", "03-用户洞察"), ("话术分析", "05-话术分析")):
        index = []
        topics = list(routes[section].items())
        material = [
            topic_cases(cases, names, samples, speech, section == "话术分析")
            for _, names in topics
        ]
        pools = []
        for (_, names), candidates in zip(topics, material):
            own = {cid for name in names for cid in samples.get(name, [])}
            pools.append(
                [
                    c["call_id"]
                    for c in sorted(
                        candidates,
                        key=lambda c: (
                            c["call_id"] not in own,
                            -sum(t["tag_name"] in names for t in c["tags"]),
                            c["call_id"],
                        ),
                    )
                ]
            )
        allocations = assign_topics(pools, calls_per_topic)
        for number, ((topic, names), candidates, allocation) in enumerate(
            zip(topics, material, allocations), 1
        ):
            original = [c for c in candidates if c["call_id"] in allocation]
            selected = [clip_asr(c, asr_max_chars) for c in original]
            texts, refs = [], []
            for call_number, case in enumerate(selected, 1):
                reasons = sorted(
                    {
                        r["sample_group"]
                        for r in speech
                        if r["call_id"] == case["call_id"]
                    }
                )
                texts.append(
                    format_call(
                        call_number, case, reasons if section == "话术分析" else []
                    )
                )
                refs.append(dict(通话序号=call_number, call_id=case["call_id"]))
            text = texts  # 每通一个字符串；空样本就是空数组，不伪造通话。
            filename = f"{number:02}-{topic}-{routes['文件名标签简称'][topic]}.json"
            metadata = dict(
                章节=folder,
                专题=topic,
                标签范围=names,
                每标签抽样上限=samples_per_tag,
                每专题通话上限=calls_per_topic,
                去重前候选通话数=len(candidates),
                去重通话数=len(selected),
                去重范围="本章五个专题；每通只分配一次，03与05按不同分析用途独立分配",
                有ASR通话数=sum(bool(c["asr"]) for c in selected),
                ASR字符上限=asr_max_chars,
                ASR截断通话数=sum(c["asr_excerpt"]["truncated"] for c in selected),
                文本字符数=sum(len(t) for t in text),
                接口全量非空覆盖={n: coverage_map.get(n) for n in names},
                统计边界="全量标签覆盖不是样本特征，抽样观察不能外推总体",
                样本说明="已有抽样案例"
                if selected
                else "本专题在去重及限量后没有可用案例，不额外取数",
            )
            write_json(out / folder / filename, {"元数据": metadata, "文本": text})
            index.append(
                dict(
                    专题=topic,
                    文件=filename,
                    通话数=len(selected),
                    文本字符数=sum(len(t) for t in text),
                    ASR截断通话数=metadata["ASR截断通话数"],
                )
            )
            references[f"{folder}/{filename}"] = refs
        archive_obsolete(out, folder, {t["文件"] for t in index})
        write_json(out / folder / "索引.json", index)
    return references
