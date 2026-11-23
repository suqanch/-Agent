"""合并限量案例查询，保留来源定位；图表聚合查询不进入本模块。"""

from runtime.files import read_jsonl_parts


ANALYSIS_QUERY_KINDS = {"tag", "speech"}


def ingest(run, query):
    rows = read_jsonl_parts(run / "raw" / query["key"])
    selected = {row["call_id"]: row for row in rows if row["record_type"] == "sample"}
    return rows, selected


def collect_case_materials(run, queries, routes):
    """返回专题材料、来源映射、标签候选与话术候选。"""
    cases, sources, seen, groups, speech = {}, {}, {}, [], []
    for query in queries:
        query_kind = query.get("kind")
        if query_kind == "chart":
            continue
        if query_kind not in ANALYSIS_QUERY_KINDS:
            raise ValueError("未知查询用途: " + str(query_kind))
        rows, selected = ingest(run, query)
        if query_kind == "tag":
            groups.append(dict(tag_name=query["group"], call_ids=sorted(selected)))
        else:
            speech.extend(
                {
                    key: value
                    for key, value in row.items()
                    if key
                    in (
                        "call_id",
                        "duration",
                        "score",
                        "positive_emotion",
                        "sample_group",
                    )
                }
                for row in selected.values()
            )
        for row in rows:
            call_id = row["call_id"]
            case = cases.setdefault(
                call_id, dict(call_id=call_id, tags=[], details=[], asr=[])
            )
            reference = sources.setdefault(
                call_id,
                dict(call_id=call_id, details=[], asr=[], tags=[], selections=[]),
            )
            reason = dict(kind=query_kind, group=query["group"])
            if reason not in reference["selections"]:
                reference["selections"].append(reason)
            record_type = row["record_type"]
            if record_type == "sample":
                continue
            prefix = {"tag": "tag", "detail": "detail", "asr": "asr"}.get(record_type)
            if prefix is None:
                raise ValueError("未知材料类型")
            source_id = row[prefix + "_id"]
            if type(source_id) is not int:
                raise ValueError("来源ID须为整数")
            token = (record_type, source_id)
            payload = {
                key: row.get(key)
                for key in {
                    "tag": ["tag_name", "tag_value"],
                    "detail": ["detail_type", "label_name", "text_result"],
                    "asr": ["task_id", "spk", "begin", "end", "asr_text"],
                }[record_type]
            }
            fingerprint = dict(call_id=call_id, **payload)
            if token in seen:
                if seen[token] != fingerprint:
                    raise ValueError("同来源ID内容冲突，请重新取数")
                continue
            seen[token] = fingerprint
            if record_type == "tag":
                if row["tag_name"] in routes["统计用途"]["不参与统计与抽样"]:
                    continue
                case["tags"].append(
                    dict(tag_name=row["tag_name"], tag_value=row["tag_value"])
                )
                reference["tags"].append(dict(id=source_id, tag_name=row["tag_name"]))
            elif record_type == "detail":
                case["details"].append(
                    dict(
                        id=source_id,
                        type=row["detail_type"],
                        label_name=row["label_name"],
                        text_result=row["text_result"],
                    )
                )
            else:
                case["asr"].append(
                    dict(
                        id=source_id,
                        task_id=row["task_id"],
                        spk=row["spk"],
                        begin=row["begin"],
                        end=row["end"],
                        text=row["asr_text"],
                    )
                )

    for call_id, case in cases.items():
        for kind, number_field in (("details", "detail_no"), ("asr", "segment_no")):
            case[kind].sort(
                key=(
                    (lambda row: (row["begin"], row["id"]))
                    if kind == "asr"
                    else (lambda row: (row["type"], row["label_name"], row["id"]))
                )
            )
            for number, row in enumerate(case[kind], 1):
                sources[call_id][kind].append(
                    dict(
                        **{number_field: number},
                        id=row.pop("id"),
                        **({"task_id": row.pop("task_id")} if kind == "asr" else {}),
                    )
                )
                row[number_field] = number
        case["asr_status"] = "available" if case["asr"] else "missing"

    return [cases[key] for key in sorted(cases)], sources, groups, speech
