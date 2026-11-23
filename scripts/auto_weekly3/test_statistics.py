"""独立统计取数：不加载模型，不进入 TUI，不改原运行目录。"""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values

from apps.auto_weekly3.statistics import collect_statistics


class Records:
    """独立JSONL记录器，不导入AgentScope或模型。"""

    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "events.jsonl"

    def clean(self, value):
        return value

    def write(self, kind, **data):
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(
                json.dumps(
                    dict(time=datetime.now(UTC).isoformat(), kind=kind, **data),
                    ensure_ascii=False,
                )
                + "\n"
            )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument(
        "--source", choices=("overview", "labelValueStats", "all"), default="all"
    )
    args = parser.parse_args()
    run, output = args.run_dir.resolve(), args.output_dir.resolve()
    if output == run or output.is_relative_to(run):
        parser.error("测试输出目录必须在原运行目录之外")
    # 仅取 SSH 配置，不要求 OPENAI_* 或数据库配置。
    values = {
        k: v
        for k, v in {**dotenv_values(args.env_file), **os.environ}.items()
        if k in {"SSH_HOST", "SSH_PORT", "SSH_USER", "SSH_KEY_PATH"}
    }
    request = (run / "request.json").read_text(encoding="utf-8")
    records = Records(output)
    failed = False
    for source in (
        ("overview", "labelValueStats") if args.source == "all" else (args.source,)
    ):
        try:
            print(
                await collect_statistics(
                    values, records, request, source, output / "raw"
                )
            )
        except RuntimeError as exc:
            failed = True
            print(str(exc))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
