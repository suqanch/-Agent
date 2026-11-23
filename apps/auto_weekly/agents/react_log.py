"""逐轮公开输出和工具执行日志；不读取请求配置或内部 thinking 事件。"""

import json
import sys
import time
from datetime import datetime


class ReactLog:
    """一次 analyze 调用的事件记录；终端限长，完整可见事件单独落盘。"""

    def __init__(self, kind, call, emit=None, path=None, secrets=()):
        self.kind, self.call = kind, call
        self.emit = emit or (lambda text: print(text, file=sys.stderr, flush=True))
        self.path, self.secrets = path, secrets
        self.round = 0
        self.started = time.monotonic()
        self.buffers = {}
        self.names = {}
        self.tool_started = {}
        self.pending = {}
        self.last_chunk = {}
        self.event_counts = {}

    def record(self, label, content):
        if isinstance(content, dict) and isinstance(content.get("text"), str):
            try:
                content = dict(content, text=json.loads(content["text"]))
            except (ValueError, TypeError):
                pass
        record = dict(
            time=datetime.now().astimezone().isoformat(),
            agent=self.kind,
            call=self.call,
            round=self.round,
            event=label,
            content=content,
        )
        serialized = json.dumps(record, ensure_ascii=False, default=str)
        for secret in self.secrets:
            if secret:
                serialized = serialized.replace(
                    json.dumps(secret, ensure_ascii=False)[1:-1], "[REDACTED]"
                )
        record = json.loads(serialized)
        try:
            self.emit(
                f"ReAct [{self.kind} 调用{self.call} 第{self.round}轮] {label}："
                + str(record["content"])[:2400]
                + (
                    "…[完整内容见 react.jsonl]"
                    if len(str(record["content"])) > 2400
                    else ""
                )
            )
        except Exception:
            # 终端故障不能阻止独立事件留档。
            pass
        if self.path:
            try:
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(serialized + "\n")
            except Exception:
                pass

    def delta(self, category, key, value):
        """仅缓存片段，块结束或取消时一次性记录完整内容。"""
        slot = (category, key)
        self.buffers.setdefault(slot, []).append(value)

    def event(self, event):
        data = event.model_dump()
        kind = data["type"]
        if "THINKING" in kind:
            return
        self.event_counts[kind] = self.event_counts.get(kind, 0) + 1
        if kind == "MODEL_CALL_START":
            self.round += 1
            self.started = time.monotonic()
            self.record("LLM开始", dict(model=data["model_name"]))
        elif kind == "MODEL_CALL_END":
            self.record(
                "LLM结束",
                dict(
                    seconds=round(time.monotonic() - self.started, 2),
                    input_tokens=data["input_tokens"],
                    output_tokens=data["output_tokens"],
                    reason=data["finished_reason"],
                ),
            )
        elif kind == "TOOL_CALL_START":
            key = data["tool_call_id"]
            self.names[key] = data["tool_call_name"]
            self.record("计划调用工具", dict(id=key, name=self.names[key]))
        elif kind in ("TEXT_BLOCK_DELTA", "TOOL_CALL_DELTA", "TOOL_RESULT_TEXT_DELTA"):
            category = {
                "TEXT_BLOCK_DELTA": "LLM输出",
                "TOOL_CALL_DELTA": "工具参数",
                "TOOL_RESULT_TEXT_DELTA": "工具结果",
            }[kind]
            key = data.get("block_id", data.get("tool_call_id"))
            self.delta(category, key, data["delta"])
        elif kind in ("TEXT_BLOCK_END", "TOOL_CALL_END", "TOOL_RESULT_END"):
            category = {
                "TEXT_BLOCK_END": "LLM输出",
                "TOOL_CALL_END": "工具参数",
                "TOOL_RESULT_END": "工具结果",
            }[kind]
            key = data.get("block_id", data.get("tool_call_id"))
            text = "".join(self.buffers.pop((category, key), []))
            self.pending.pop((category, key), None)
            self.last_chunk.pop((category, key), None)
            if category == "LLM输出":
                text = data.get("text") or text
            if text:
                self.record(category, dict(name=self.names.get(key), text=text))
            if kind == "TOOL_RESULT_END":
                self.record(
                    "工具执行结束",
                    dict(
                        id=key,
                        name=self.names.get(key),
                        state=data["state"],
                        seconds=round(
                            time.monotonic()
                            - self.tool_started.pop(key, time.monotonic()),
                            2,
                        ),
                    ),
                )
        elif kind == "TOOL_RESULT_START":
            self.tool_started[data["tool_call_id"]] = time.monotonic()
            self.record(
                "工具执行开始",
                dict(id=data["tool_call_id"], name=data["tool_call_name"]),
            )
        elif kind == "REPLY_END":
            self.record("本次ReAct结束", dict(reason=data["finished_reason"]))

    def finish(self, status):
        """取消或异常时保留尚未闭合的可见输出。"""
        for (category, key), parts in list(self.buffers.items()):
            self.record(category + "（未闭合）", dict(id=key, text="".join(parts)))
        self.buffers.clear()
        self.pending.clear()
        self.record("事件摘要", self.event_counts)
        self.record("调用结束", status)
