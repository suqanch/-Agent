"""普通取数 CLI，由原生 Bash 调用；不注册 Agent 工具，不加载模型。"""

import argparse
import asyncio
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from .config import ROOT, boolean, option, read_values
from .database import connection
from .statistics import collect_statistics


class Notices:
    """只输出取数状态，不建立事件日志；错误信息过滤连接密钥。"""

    def __init__(self, values):
        self.secrets = [
            str(v)
            for k, v in values.items()
            if v
            and any(s in k.upper() for s in ("PASSWORD", "TOKEN", "SECRET", "API_KEY"))
        ]

    def clean(self, value):
        text = str(value)
        for secret in self.secrets:
            text = text.replace(secret, "[REDACTED]")
        return text

    def write(self, kind, **data):
        print(self.clean(json.dumps(dict(kind=kind, **data), ensure_ascii=False)))


def encode(value):
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    raise TypeError(type(value).__name__)


def export_query(run, query, settings):
    manifest = json.loads((run / "manifest.json").read_text())
    if query not in {q["key"] for q in manifest["queries"]}:
        raise ValueError("只能导出 manifest 中的查询")
    target = run / "raw" / query / "part-0001.jsonl"
    if target.exists():
        return {"path": str(target), "reused": True}
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".jsonl.tmp")
    count = 0
    with (
        connection(settings) as db,
        db.cursor() as cursor,
        temporary.open("w", encoding="utf-8") as output,
    ):
        cursor.execute((run / "queries" / f"{query}.sql").read_text())
        for row in cursor:
            output.write(json.dumps(row, ensure_ascii=False, default=encode) + "\n")
            count += 1
    temporary.replace(target)
    return {"path": str(target), "rows": count}


def aggregate(run, topics):
    path = run / "evidence/引用目录.json"
    if not path.exists():
        path = run / "model_inputs/引用目录.json"  # 兼容未重建的旧会话。
    references = json.loads(path.read_text())["topics"]
    if not topics or any(t not in references for t in topics):
        raise ValueError("专题必须存在于引用目录")
    return {
        "topics": topics,
        "unique_calls": len({r["call_id"] for t in topics for r in references[t]}),
    }


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["collect", "export", "aggregate"])
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--no-ssh", dest="no_ssh", action="store_true", default=None)
    parser.add_argument("--ssh", dest="no_ssh", action="store_false", default=None)
    parser.add_argument(
        "--source", choices=["overview", "labelValueStats", "all"], default="all"
    )
    parser.add_argument("--query")
    parser.add_argument("--topics", nargs="+")
    args = parser.parse_args()
    values = read_values(args.env_file)
    no_ssh = option(values, "NO_SSH", boolean) if args.no_ssh is None else args.no_ssh
    notices = Notices(values)
    run = args.run_dir.resolve()
    try:
        if args.action == "collect":
            request = (run / "request.json").read_text()
            result = [
                await collect_statistics(values, notices, request, source, run / "raw")
                for source in (
                    ["overview", "labelValueStats"]
                    if args.source == "all"
                    else [args.source]
                )
            ]
        elif args.action == "export":
            result = export_query(
                run, args.query, SimpleNamespace(values=values, no_ssh=no_ssh)
            )
        else:
            result = aggregate(run, args.topics)
        print(json.dumps(result, ensure_ascii=False))
    except Exception as exc:  # noqa: BLE001 - CLI 边界统一脱敏错误并返回非零退出码
        parser.exit(1, notices.clean(f"{type(exc).__name__}: {exc}") + "\n")


if __name__ == "__main__":
    asyncio.run(main())
