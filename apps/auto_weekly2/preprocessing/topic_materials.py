"""每专题生成一份“元数据＋文本”；通话编号供引用，数据库ID另存映射。"""

import json
from pathlib import Path

ROUTES = Path(__file__).resolve().parents[1] / "resources/topic_routes.json"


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
    if not case["asr"]:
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
    out, groups, cases, coverage, speech, write_json, samples_per_tag=10
):
    """五个用户专题和五个员工专题各一份文本；不按数量/长度再次拆批。"""
    routes = json.loads(ROUTES.read_text(encoding="utf-8"))
    samples = {g["tag_name"]: g["call_ids"] for g in groups}
    coverage_map = {r["tag_name"]: r["nonempty_calls"] for r in coverage}
    all_known, references = set(routes["背景用途"]), {}
    for section, folder in (("用户洞察", "03-用户洞察"), ("话术分析", "05-话术分析")):
        index = []
        for number, (topic, names) in enumerate(routes[section].items(), 1):
            all_known.update(names)
            selected = topic_cases(cases, names, samples, speech, section == "话术分析")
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
                去重通话数=len(selected),
                有ASR通话数=sum(bool(c["asr"]) for c in selected),
                文本字符数=sum(len(t) for t in text),
                标签全量非空覆盖={n: coverage_map.get(n, 0) for n in names},
                统计边界="全量标签覆盖不是样本特征，抽样观察不能外推总体",
                样本说明="已有抽样案例"
                if selected
                else "本专题没有符合条件的已采集案例",
            )
            write_json(out / folder / filename, {"元数据": metadata, "文本": text})
            index.append(
                dict(
                    专题=topic,
                    文件=filename,
                    通话数=len(selected),
                    文本字符数=sum(len(t) for t in text),
                )
            )
            references[f"{folder}/{filename}"] = refs
        archive_obsolete(out, folder, {t["文件"] for t in index})
        write_json(out / folder / "索引.json", index)
    write_json(out / "专题引用映射.json", references)
    write_json(
        out / "标签用途.json",
        dict(
            routes=routes,
            unclassified=[
                dict(tag_name=n, coverage=coverage_map[n])
                for n in sorted(set(coverage_map) - all_known)
            ],
            rules=dict(
                samples_per_tag=samples_per_tag,
                sampling="每tag抽样，专题去重后一次分析，不拆批",
            ),
        ),
    )
