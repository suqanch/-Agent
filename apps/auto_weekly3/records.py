"""即时落盘的 JSONL 日志与 TUI 提示桥接，不接管 TUI 输入。"""

import asyncio
import contextlib
import json
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from uuid import uuid4

from agentscope.event import HintBlockEvent
from agentscope.middleware import MiddlewareBase


class Records(MiddlewareBase):
    """将模型等待提示变为原生 HintBlockEvent，同时保存完整事件。"""

    def __init__(self, directory, secrets=()):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "events.jsonl"
        self.secrets = sorted({str(s) for s in secrets if s}, key=len, reverse=True)
        self.queue = None

    def clean(self, value):
        def encode(item):
            if is_dataclass(item):
                return asdict(item)
            if hasattr(item, "model_dump"):
                return item.model_dump(mode="json")
            return str(item)

        def redact(item):
            if isinstance(item, dict):
                return {k: redact(v) for k, v in item.items()}
            if isinstance(item, list):
                return [redact(v) for v in item]
            if isinstance(item, str):
                for secret in self.secrets:
                    item = item.replace(secret, "[REDACTED]")
            return item

        return redact(json.loads(json.dumps(value, ensure_ascii=False, default=encode)))

    def write(self, kind, **data):
        entry = self.clean(dict(time=datetime.now(UTC).isoformat(), kind=kind, **data))
        # 每个事件都独立打开/关闭，夜间中断后仍能查看已完成内容。
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def status(self, message, **data):
        self.write("status", message=message, **data)
        if self.queue is not None:
            self.queue.put_nowait(("status", self.clean(message)))

    async def on_reply(self, agent, input_kwargs, next_handler):
        """事件由单个任务顺序产生；等待期间也能刷新界面，取消会向下传递。"""
        queue = asyncio.Queue()
        self.queue = queue
        self.write("reply_input", inputs=input_kwargs.get("inputs"))

        async def produce():
            try:
                async for event in next_handler(**input_kwargs):
                    acknowledged = asyncio.get_running_loop().create_future()
                    await queue.put(("event", (event, acknowledged)))
                    # ReplyEnd 必须先交给框架消费，再让内部生成器继续判断是否结束。
                    # 无背压地预读会让框架误认为中间件吞掉了结束事件。
                    await acknowledged
            except Exception as exc:  # noqa: BLE001 - 跨任务转发原异常，由消费方重新抛出
                await queue.put(("error", exc))
            finally:
                await queue.put(("end", None))

        task = asyncio.create_task(produce())
        try:
            while True:
                kind, value = await queue.get()
                if kind == "end":
                    break
                if kind == "error":
                    raise value
                if kind == "status":
                    value = HintBlockEvent(
                        reply_id=agent.state.reply_id,
                        block_id=uuid4().hex,
                        source='{"label":"运行状态"}',
                        hint=value,
                    )
                acknowledged = None
                if kind == "event":
                    value, acknowledged = value
                if hasattr(value, "model_dump"):
                    self.write("agent_event", event=value.model_dump(mode="json"))
                try:
                    yield value
                finally:
                    if acknowledged is not None and not acknowledged.done():
                        acknowledged.set_result(None)
        finally:
            self.queue = None
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def on_check_permission(self, agent, input_kwargs, next_handler):
        """文件工具只允许本工作区；规则不会覆盖路径边界。"""
        from pathlib import Path

        from agentscope.permission import PermissionBehavior, PermissionDecision

        tool = input_kwargs["tool"]
        args = input_kwargs["tool_input"]
        if tool.name in {"Write", "Edit", "Grep", "Glob"}:
            path = Path(
                args.get("file_path") or args.get("path") or self.directory
            ).resolve()
            if not path.is_relative_to(self.directory.resolve()):
                return PermissionDecision(
                    behavior=PermissionBehavior.DENY, message="仅允许本次工作区文件"
                )
            if tool.name in {"Write", "Edit"} and not any(
                path.is_relative_to(self.directory.resolve() / "report" / folder)
                for folder in ("chapters", "analysis")
            ):
                return PermissionDecision(
                    behavior=PermissionBehavior.DENY,
                    message="只写章节与分析稿；原始材料和执行代码由宿主管理",
                )
            return PermissionDecision(
                behavior=PermissionBehavior.ALLOW, message="本次工作区操作"
            )
        return await next_handler(**input_kwargs)

    async def on_acting(self, agent, input_kwargs, next_handler):
        """更新分析稿前留存旧版本，失败和修改都可回查。"""
        from pathlib import Path

        tool_call = input_kwargs["tool_call"]
        if tool_call.name in {"Write", "Edit"}:
            args = json.loads(tool_call.input)
            path = Path(args["file_path"]).resolve()
            if path.is_file() and path.is_relative_to(
                self.directory.resolve() / "report"
            ):
                backup = (
                    self.directory
                    / "history"
                    / uuid4().hex
                    / path.relative_to(self.directory.resolve())
                )
                backup.parent.mkdir(parents=True, exist_ok=True)
                backup.write_bytes(path.read_bytes())
        async for event in next_handler(**input_kwargs):
            yield event
