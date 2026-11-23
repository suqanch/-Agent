"""新版入口：基础统计、五章取证、总览汇总。"""

import argparse
import asyncio
import json
import os
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from dotenv import dotenv_values

from .database import Database, connect
from .model import Model
from .render import render, save_json, write
from .resources import load_prompt
from .statistics import calculate, read_stats, related_stats

ROOT = Path(__file__).resolve().parents[2]
CHAPTERS = [
    ("lead_quality", "线索质量与预约推进", load_prompt("lead_quality")),
    ("customer_needs", "客户需求与异议", load_prompt("customer_needs")),
    ("speech", "话术洞察", load_prompt("speech")),
    ("growth", "通话时长与增长卡点", load_prompt("growth")),
    ("team", "团队提升与待验证发现", load_prompt("team")),
]
COMMON = load_prompt("common")


class Log:
    def __init__(self, directory, secrets):
        self.directory, self.secrets = directory, [str(x) for x in secrets if x]

    def __call__(self, event, value):
        text = json.dumps(
            dict(time=datetime.now().astimezone().isoformat(), event=event, data=value),
            ensure_ascii=False,
            default=str,
        )
        for secret in self.secrets:
            text = text.replace(secret, "[REDACTED]")
        print(text, flush=True)
        for filename in ("run.log", "events.jsonl"):
            with (self.directory / filename).open("a", encoding="utf-8") as f:
                f.write(text + "\n")


async def generate(db, model, directory, scope, log):
    stats = {}
    state = dict(scope=scope, status="running", chapters={}, summary="", errors=[])
    render(directory, state, stats)
    try:
        stats = calculate(*db.statistics_rows())
        save_json(directory / "stats.json", stats)
        functions = dict(
            search_calls=db.search_calls,
            get_call=db.get_call,
            read_stats=lambda **kw: read_stats(stats, **kw),
        )
        memory = {}
        for key, title, task in CHAPTERS:
            state["chapters"][key] = dict(title=title, text="")

            def progress(text, key=key):
                state["chapters"][key]["text"] = text
                write(directory / (key + ".md"), text)
                render(directory, state, stats)

            payload = dict(
                scope=scope,
                statistics=related_stats(stats, key),
                memory=memory,
                task=task,
            )
            try:
                text = await model.chapter(
                    COMMON + "\n当前章节：" + title + "\n" + task,
                    payload,
                    functions,
                    progress,
                )
                if not text:
                    raise RuntimeError("模型没有返回正文")
            except Exception as exc:
                state["errors"].append(
                    title + "：" + type(exc).__name__ + " " + str(exc)
                )
                log("chapter_error", state["errors"][-1])
            # 只取每章开头的工作摘要；完整正文始终保留在独立文件。
            memory[key] = dict(
                title=title,
                summary=state["chapters"][key]["text"][:3000],
                excerpt=len(state["chapters"][key]["text"]) > 3000,
            )
            save_json(directory / "memory.json", memory)
            render(directory, state, stats)

        def summary_progress(text):
            state["summary"] = text
            render(directory, state, stats)

        try:
            text = await model.chapter(
                load_prompt("summary"),
                dict(scope=scope, calls=stats["calls"], chapters=state["chapters"]),
                {},
                summary_progress,
            )
            if not text:
                raise RuntimeError("汇总没有返回正文")
        except Exception as exc:
            state["errors"].append("汇总：" + type(exc).__name__ + " " + str(exc))
        state["status"] = "partial" if state["errors"] else "success"
    except Exception as exc:
        state["status"] = "failed"
        state["errors"].append(type(exc).__name__ + " " + str(exc))
        log("run_error", state["errors"][-1])
    finally:
        render(directory, state, stats)
    return state["status"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("tenant-id", "start", "end"):
        p.add_argument("--" + name, required=True)
    for name in ("account-id", "industry"):
        p.add_argument("--" + name)
    p.add_argument("--env-file", type=Path, default=ROOT / ".env")
    p.add_argument("--output-dir", type=Path, default=ROOT / "outputs/auto_weekly2")
    p.add_argument("--no-ssh", action="store_true")
    args = p.parse_args()
    if date.fromisoformat(args.start) >= date.fromisoformat(args.end):
        p.error("start 必须早于 end，结束日期不包含")
    v = {**dotenv_values(args.env_file, interpolate=False), **os.environ}
    scope = {
        k: getattr(args, k)
        for k in ("tenant_id", "account_id", "industry", "start", "end")
    }
    directory = args.output_dir / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )
    directory.mkdir(parents=True)
    print("本次报告目录：" + str(directory), flush=True)
    log = Log(
        directory,
        [v.get(k) for k in ("OPENAI_API_KEY", "MYSQL_PASSWORD", "SSH_PASSWORD")],
    )

    async def run():
        model = None
        try:
            with connect(v, args.no_ssh) as connection:
                model = Model(v, log)
                return await generate(
                    Database(connection, scope, log), model, directory, scope, log
                )
        except Exception as exc:
            state = dict(
                scope=scope,
                status="failed",
                chapters={},
                summary="",
                errors=[type(exc).__name__],
            )
            log("setup_error", dict(type=type(exc).__name__, message=str(exc)))
            render(directory, state, {})
            return "failed"
        finally:
            if model:
                await model.close()

    status = asyncio.run(run())
    print(f"状态：{status}；报告：{directory / 'report.html'}")
    return 0 if status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
