"""把受控 SQL 模板加入 manifest，不执行查询。"""

from runtime.files import bind_sql, read_json


def add_chart_queries(run, root, manifest, routes):
    catalog = read_json(root / "runtime/resources/chart_queries.json")
    tag_names = sorted(set(routes["统计用途"]["分布统计"])) or [None]
    for item in catalog:
        query_id = item["query_id"]
        key = "chart-" + query_id
        params = dict(manifest["scope"])
        if item.get("uses_tag_names"):
            params["tag_names"] = tag_names
        template = (root / "sql/charts" / (query_id + ".sql")).read_text(
            encoding="utf-8"
        )
        sql = bind_sql(template, params).strip().rstrip(";")
        (run / "queries" / (key + ".sql")).write_text(sql, encoding="utf-8")
        (run / "raw" / key).mkdir(parents=True, exist_ok=True)
        manifest["queries"].append(
            dict(
                key=key,
                kind="chart",
                query_id=query_id,
                title=item["title"],
            )
        )
    manifest["chart_plan"] = {
        "schema_version": 1,
        "storage": "chart_data",
        "model_input": False,
        "query_count": len(catalog),
    }
    return manifest
