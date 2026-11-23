"""本地会话检查点；旧目录可从完整模型输入和最终回复重建上下文。"""

import json
from pathlib import Path

from agentscope.message import Msg
from agentscope.middleware import MiddlewareBase
from agentscope.state import AgentState


def write_json(path, value):
    """同目录原子替换，失败时保留上一份完整检查点。"""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class SessionStore(MiddlewareBase):
    """保存真实状态，不把展示用、已脱敏的事件日志当后续检查点。"""

    def __init__(self, directory, scope):
        self.directory = Path(directory).resolve()
        self.path = self.directory / "agent_state.json"
        self.scope = dict(scope)
        self.source = "new"

    def load(self):
        if self.path.exists():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            if saved["directory"] != str(self.directory):
                raise ValueError("会话工作区已移动，原上下文含绝对路径，不能直接恢复")
            self.scope = saved["scope"]
            self.source = "checkpoint"
            return AgentState.model_validate(saved["state"])
        return self._recover_log()

    def _recover_log(self):
        """只迁移已完成的旧对话；不猜测未结束工具的执行状态。"""
        rows = []
        for line in (self.directory / "events.jsonl").read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        inputs = [(i, row) for i, row in enumerate(rows) if row["kind"] == "model_input"]
        if not inputs:
            raise ValueError("旧目录没有完整模型输入，不能重建对话")
        index, last = inputs[-1]
        messages = [Msg.model_validate(m) for m in last["messages"] if m["role"] != "system"]
        replies = [
            row["event"] for row in rows[index + 1:]
            if row["kind"] == "agent_event" and row["event"].get("role") == "assistant"
        ]
        if not replies:
            raise ValueError("最后一轮没有完整回复记录，不能安全重建；原工作区保持不变")
        reply = Msg.model_validate(replies[-1])
        # 最终消息可能只包含本次模型输出，而输入中已有同一回复的工具调用。
        previous = next((m for m in messages if m.id == reply.id), None)
        if previous is None:
            messages.append(reply)
        else:
            seen = {(b.type, b.id) for b in previous.content}
            previous.content.extend(b for b in reply.content if (b.type, b.id) not in seen)
        configuration = next(row for row in rows if row["kind"] == "configuration")
        self.scope = configuration["scope"]
        starts = [row["event"] for row in rows if row["kind"] == "agent_event" and row["event"].get("type") == "REPLY_START"]
        state = AgentState(session_id=starts[-1]["session_id"], context=messages)
        self.source = "legacy_log"
        return state

    def save(self, agent):
        write_json(self.path, {
            "format": 1,
            "directory": str(self.directory),
            "scope": self.scope,
            "state": agent.state.model_dump(mode="json"),
        })

    async def on_reply(self, agent, input_kwargs, next_handler):
        try:
            async for event in next_handler(**input_kwargs):
                try:
                    yield event
                finally:
                    self.save(agent)
        finally:
            self.save(agent)
