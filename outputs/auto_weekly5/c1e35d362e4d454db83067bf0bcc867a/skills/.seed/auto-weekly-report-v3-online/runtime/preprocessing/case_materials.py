"""合并限量案例查询，保留来源定位；图表聚合查询不进入本模块。"""

from runtime.files import read_jsonl_parts


ANALYSIS_QUERY_KINDS = {"tag", "speech"}
MATERIAL_TYPES = ("sample", "tag", "detail", "asr")


def ingest(run, query):
    rows = read_jsonl_parts(run / "raw" / query["key"])
    expected = query.get("record_type")
    if expected is not None and any(row.get("record_type") != expected for row in rows):
        raise ValueError("JSONL记录类型与manifest不一致: " + query["key"])
    selected = {row["call_id"]: row for row in rows if row["record_type"] == "sample"}
    return rows, selected


def analysis_bundles(queries):
    """把新版四查询bundle合并为一份逻辑材料；兼容旧版单查询manifest。"""
    plans, positions = [], {}
    for query in queries:
        query_kind = query.get("kind")
        if query_kind == "chart":
            continue
        if query_kind not in ANALYSIS_QUERY_KINDS:
            raise ValueError("未知查询用途: " + str(query_kind))
        bundle = query.get("bundle")
        if bundle is None:
            plans.append(dict(query=query, members=[query]))
            continue
        if bundle not in positions:
            positions[bundle] = len(plans)
            plans.append(dict(query=query, members=[]))
        plan = plans[positions[bundle]]
        head = plan["query"]
        if query.get("kind") != head.get("kind") or query.get("group") != head.get(
            "group"
        ):
            raise ValueError("同一bundle的用途或分组不一致: " + bundle)
        plan["members"].append(query)

    for plan in plans:
        members = plan["members"]
        if plan["query"].get("bundle") is None:
            continue
        types = [member.get("record_type") for member in members]
        if len(types) != len(MATERIAL_TYPES) or set(types) != set(MATERIAL_TYPES):
            raise ValueError("bundle必须各含一份sample/tag/detail/asr查询")
    return plans


def collect_case_materials(run, queries, routes):
    """返回专题材料、来源映射、标签候选与话术候选。"""
    cases, sources, seen, groups, speech = {}, {}, {}, [], []
    for plan in analysis_bundles(queries):
        query = plan["query"]
        query_kind = query["kind"]
        rows, selected = [], {}
        for member in plan["members"]:
            member_rows, member_selected = ingest(run, member)
            rows.extend(member_rows)
            selected.update(member_selected)
        material_calls = {
            row["call_id"] for row in rows if row["record_type"] != "sample"
        }
        if material_calls - set(selected):
            raise ValueError("bundle材料包含未出现在sample结果中的call_id，请重新取数")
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
