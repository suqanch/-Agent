"""Execute manifest SQL sequentially and persist flat JSONL results."""

import hashlib
import json
import re
from datetime import date, datetime, time as datetime_time, timezone
from decimal import Decimal
from pathlib import Path
from time import monotonic

from runtime.files import read_json, write_json


class CollectionError(RuntimeError):
    """The SQL collection stage cannot safely continue."""


def _now():
    return datetime.now(timezone.utc).isoformat()


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _json_default(value):
    if isinstance(value, (Decimal, date, datetime, datetime_time)):
        return str(value)
    raise TypeError(type(value).__name__)


def _validate_sql(sql, key):
    """Accept one generated SELECT statement and reject additional statements."""
    candidate = re.sub(r"\A(?:\s|/\*.*?\*/|--[^\n]*(?:\n|\Z))*", "", sql, flags=re.S)
    if not re.match(r"SELECT\b", candidate, flags=re.I):
        raise CollectionError(f"{key}: 仅允许单条SELECT查询")
    if ";" in candidate:
        raise CollectionError(f"{key}: 不允许分号或多语句")


def _load_plan(run, only=None):
    manifest_path = run / "manifest.json"
    if not manifest_path.is_file():
        raise CollectionError("缺少 manifest.json，请先执行init")
    manifest = read_json(manifest_path)
    queries = manifest.get("queries")
    if not isinstance(queries, list) or not queries:
        raise CollectionError("manifest.json.queries必须是非空数组")

    seen = set()
    plan = []
    for item in queries:
        key = item.get("key") if isinstance(item, dict) else None
        if not isinstance(key, str) or not key or Path(key).name != key:
            raise CollectionError("manifest包含非法query key")
        if key in seen:
            raise CollectionError(f"manifest包含重复query key: {key}")
        seen.add(key)
        sql_path = run / "queries" / f"{key}.sql"
        if not sql_path.is_file():
            raise CollectionError(f"缺少SQL文件: queries/{key}.sql")
        sql = sql_path.read_text(encoding="utf-8")
        _validate_sql(sql, key)
        plan.append(
            {
                "key": key,
                "record_type": item.get("record_type"),
                "sql": sql,
                "sql_sha256": _sha256(sql),
            }
        )

    if only is not None:
        if only not in seen:
            raise CollectionError(f"query不在manifest中: {only}")
        plan = [item for item in plan if item["key"] == only]
    return manifest, plan


def _initial_state(path, total):
    if not path.is_file():
        return {
            "version": 1,
            "status": "pending",
            "total_queries": total,
            "queries": {},
        }
    state = read_json(path)
    if not isinstance(state, dict) or not isinstance(state.get("queries"), dict):
        raise CollectionError("raw/sql_collection.json格式无效")
    if state.get("version") != 1:
        raise CollectionError("raw/sql_collection.json版本不支持")
    state["total_queries"] = total
    return state


def _is_complete(run, state, item):
    receipt = state["queries"].get(item["key"], {})
    target = run / "raw" / item["key"] / "part-0001.jsonl"
    return (
        target.is_file()
        and receipt.get("status") == "succeeded"
        and receipt.get("sql_sha256") == item["sql_sha256"]
    )


def _validate_row(row, expected_record_type, key):
    if not isinstance(row, dict):
        raise CollectionError(f"{key}: 数据库结果行不是对象")
    if any(isinstance(value, (dict, list, tuple)) for value in row.values()):
        raise CollectionError(f"{key}: 结果必须是扁平对象")
    if (
        expected_record_type is not None
        and row.get("record_type") != expected_record_type
    ):
        raise CollectionError(
            f"{key}: record_type应为{expected_record_type!r}，"
            f"实际为{row.get('record_type')!r}"
        )


def _collection_complete(run, state, manifest):
    for item in manifest["queries"]:
        key = item["key"]
        sql_path = run / "queries" / f"{key}.sql"
        current = {
            "key": key,
            "sql_sha256": _sha256(sql_path.read_text(encoding="utf-8")),
        }
        if not _is_complete(run, state, current):
            return False
    return True


def collect_sql(
    run_dir,
    connection_factory,
    *,
    only=None,
    resume=True,
    sanitize_error=None,
    progress=None,
):
    """Execute selected manifest queries through an injected DB connection."""
    run = Path(run_dir)
    manifest, plan = _load_plan(run, only=only)
    state_path = run / "raw" / "sql_collection.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = _initial_state(state_path, len(manifest["queries"]))
    state.update(status="running", started_at=state.get("started_at") or _now())
    state.pop("finished_at", None)
    state.pop("error", None)
    write_json(state_path, state)

    def report(message):
        if progress is not None:
            progress(message)

    try:
        with connection_factory() as db:
            with db.cursor() as cursor:
                cursor.execute(
                    "SET SESSION TRANSACTION ISOLATION LEVEL REPEATABLE READ"
                )
                cursor.execute("START TRANSACTION READ ONLY")

            for index, item in enumerate(plan, 1):
                key = item["key"]
                target = run / "raw" / key / "part-0001.jsonl"
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if resume and _is_complete(run, state, item):
                        state["queries"][key]["reused"] = True
                        report(f"SQL {index}/{len(plan)} {key}: reused")
                        write_json(state_path, state)
                        continue
                    raise CollectionError(
                        f"{key}: 结果文件已存在但缺少匹配的成功收据，拒绝覆盖"
                    )

                receipt = {
                    "status": "running",
                    "sql_sha256": item["sql_sha256"],
                    "started_at": _now(),
                    "reused": False,
                }
                state["queries"][key] = receipt
                write_json(state_path, state)
                report(f"SQL {index}/{len(plan)} {key}: running")

                temporary = target.with_suffix(".jsonl.tmp")
                if temporary.exists():
                    temporary.unlink()
                rows = 0
                query_started = monotonic()
                try:
                    with (
                        db.cursor() as cursor,
                        temporary.open("w", encoding="utf-8") as output,
                    ):
                        cursor.execute(item["sql"])
                        for row in cursor:
                            _validate_row(row, item["record_type"], key)
                            output.write(
                                json.dumps(
                                    row,
                                    allow_nan=False,
                                    ensure_ascii=False,
                                    default=_json_default,
                                    separators=(",", ":"),
                                )
                                + "\n"
                            )
                            rows += 1
                    temporary.replace(target)
                except BaseException:
                    if temporary.exists():
                        temporary.unlink()
                    raise

                receipt.update(
                    status="succeeded",
                    rows=rows,
                    elapsed_seconds=round(monotonic() - query_started, 6),
                    finished_at=_now(),
                )
                write_json(state_path, state)
                report(f"SQL {index}/{len(plan)} {key}: {rows} rows")
            db.rollback()
    except BaseException as exc:
        message = sanitize_error(exc) if sanitize_error is not None else str(exc)
        state.update(
            status="failed",
            failed_at=_now(),
            error={"type": type(exc).__name__, "message": message},
        )
        running = next(
            (
                value
                for value in state["queries"].values()
                if value.get("status") == "running"
            ),
            None,
        )
        if running is not None:
            running.update(status="failed", failed_at=_now())
        write_json(state_path, state)
        raise

    state["status"] = (
        "complete" if _collection_complete(run, state, manifest) else "partial"
    )
    state["finished_at"] = _now()
    write_json(state_path, state)
    return state
