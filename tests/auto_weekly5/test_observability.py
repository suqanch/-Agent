"""app5 agent 事件流日志的离线测试。"""

import json
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agentscope.event import (
    ModelCallEndEvent,
    ModelCallStartEvent,
    ReplyEndEvent,
    ReplyStartEvent,
    TextBlockDeltaEvent,
    TextBlockEndEvent,
    TextBlockStartEvent,
    ToolCallDeltaEvent,
    ToolCallEndEvent,
    ToolCallStartEvent,
    ToolResultEndEvent,
    ToolResultStartEvent,
    ToolResultTextDeltaEvent,
)
from agentscope.message import (
    AssistantMsg,
    ToolCallBlock,
    ToolResultBlock,
    ToolResultState,
    UserMsg,
)
from agentscope.state import AgentState, Task
from apps.auto_weekly5.observability import (
    CompressionLoggingMiddleware,
    EventLoggingMiddleware,
)


class FakeAgent:
    def __init__(self, name="leader"):
        self.name = name
        self.state = AgentState(session_id="session-1")
        self.state.cur_iter = 2
        self.state.tasks_context.tasks = [
            Task(
                id="1",
                subject="one",
                description="one",
                metadata={},
                state="completed",
            ),
            Task(
                id="2",
                subject="two",
                description="two",
                metadata={},
                state="in_progress",
            ),
            Task(
                id="3",
                subject="three",
                description="three",
                metadata={},
            ),
        ]


class FakeCompressionModel:
    context_size = 100

    @staticmethod
    async def count_tokens(messages, tools):
        del tools
        return sum(
            len(block.text) if hasattr(block, "text") else len(block.model_dump_json())
            for msg in messages
            for block in msg.content
        )


class FakeCompressionAgent:
    def __init__(self):
        self.name = "leader"
        self.model = FakeCompressionModel()
        self.context_config = SimpleNamespace(trigger_ratio=0.5)
        self.state = AgentState(session_id="session-1")
        self.state.reply_id = "reply-1"
        self.state.cur_iter = 3
        self.state.context = [
            UserMsg("user", "A" * 60),
            UserMsg("user", "B" * 20),
        ]

    async def _prepare_model_input(self):
        messages = list(self.state.context)
        if self.state.summary:
            messages = [UserMsg("user", self.state.summary), *messages]
        return {"messages": messages, "tools": []}


class FakeSpan:
    def __init__(self, name):
        self.name = name
        self.attributes = {}
        self.status = None
        self.exceptions = []

    def is_recording(self):
        return True

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def set_attributes(self, values):
        self.attributes.update(values)

    def set_status(self, status, description=None):
        self.status = (status, description)

    def record_exception(self, exception):
        self.exceptions.append(exception)


class FakeTracer:
    def __init__(self):
        self.spans = []

    @contextmanager
    def start_as_current_span(self, name, attributes):
        span = FakeSpan(name)
        span.attributes.update(attributes)
        self.spans.append(span)
        yield span


async def drain(middleware, agent, events, inputs):
    async def next_handler(**kwargs):
        for event in events:
            yield event

    return [
        event
        async for event in middleware.on_reply(
            agent,
            {"inputs": inputs, "structured_schema": None},
            next_handler,
        )
    ]


def parse_event(record):
    message = record.getMessage()
    if not message.startswith("agent_event "):
        return None
    return json.loads(message.removeprefix("agent_event "))


class EventLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_records_full_lifecycle_without_payload_contents(self):
        secret_input = '{"path":"/secret/customer-list.json"}'
        secret_output = "secret customer payload"
        events = [
            ReplyStartEvent(
                session_id="session-1",
                reply_id="reply-1",
                name="leader",
            ),
            ModelCallStartEvent(reply_id="reply-1", model_name="model-a"),
            ToolCallStartEvent(
                reply_id="reply-1",
                tool_call_id="call-1",
                tool_call_name="Read",
            ),
            ToolCallDeltaEvent(
                reply_id="reply-1",
                tool_call_id="call-1",
                delta=secret_input,
            ),
            ToolCallEndEvent(reply_id="reply-1", tool_call_id="call-1"),
            ModelCallEndEvent(
                reply_id="reply-1",
                input_tokens=120,
                output_tokens=12,
            ),
            ToolResultStartEvent(
                reply_id="reply-1",
                tool_call_id="call-1",
                tool_call_name="Read",
            ),
            ToolResultTextDeltaEvent(
                reply_id="reply-1",
                tool_call_id="call-1",
                delta=secret_output,
            ),
            ToolResultEndEvent(
                reply_id="reply-1",
                tool_call_id="call-1",
                state=ToolResultState.SUCCESS,
            ),
            TextBlockStartEvent(reply_id="reply-1", block_id="text-1"),
            TextBlockDeltaEvent(
                reply_id="reply-1",
                block_id="text-1",
                delta="final answer",
            ),
            TextBlockEndEvent(reply_id="reply-1", block_id="text-1"),
            ReplyEndEvent(session_id="session-1", reply_id="reply-1"),
        ]
        middleware = EventLoggingMiddleware()
        agent = FakeAgent()

        with self.assertLogs("apps.auto_weekly5.events", level="INFO") as logs:
            observed = await drain(
                middleware,
                agent,
                events,
                UserMsg("user", "run"),
            )

        self.assertEqual(observed, events)
        records = [parse_event(record) for record in logs.records]
        records = [record for record in records if record is not None]
        by_type = {record["type"]: record for record in records}
        self.assertEqual(by_type["TOOL_CALL_START"]["tool"], "Read")
        self.assertEqual(
            by_type["TOOL_CALL_END"]["input_chars"],
            len(secret_input),
        )
        self.assertEqual(by_type["TOOL_RESULT_START"]["state"], "running")
        self.assertEqual(by_type["TOOL_RESULT_END"]["state"], "success")
        self.assertEqual(
            by_type["TOOL_RESULT_END"]["output_chars"],
            len(secret_output),
        )
        self.assertEqual(by_type["MODEL_CALL_END"]["input_tokens"], 120)
        self.assertEqual(by_type["TEXT_BLOCK_END"]["content_chars"], 12)
        self.assertEqual(by_type["REPLY_END"]["tasks_pending"], 1)
        self.assertEqual(by_type["REPLY_END"]["tasks_in_progress"], 1)
        self.assertEqual(by_type["REPLY_END"]["tasks_completed"], 1)
        serialized = "\n".join(logs.output)
        self.assertNotIn(secret_input, serialized)
        self.assertNotIn(secret_output, serialized)

    async def test_worker_events_keep_worker_ownership(self):
        events = [
            ReplyStartEvent(
                session_id="worker-session",
                reply_id="worker-reply",
                name="ConversationWorker",
            ),
            ModelCallStartEvent(
                reply_id="worker-reply",
                model_name="worker-model",
            ),
            ModelCallEndEvent(
                reply_id="worker-reply",
                input_tokens=10,
                output_tokens=5,
            ),
            ReplyEndEvent(
                session_id="worker-session",
                reply_id="worker-reply",
            ),
        ]
        middleware = EventLoggingMiddleware()
        agent = FakeAgent("ConversationWorker")
        agent.state.session_id = "worker-session"
        agent.state.cur_iter = 4

        with self.assertLogs("apps.auto_weekly5.events", level="INFO") as logs:
            _ = await drain(
                middleware,
                agent,
                events,
                UserMsg("user", "run"),
            )

        records = [parse_event(record) for record in logs.records]
        worker_model = next(
            record
            for record in records
            if record is not None
            and record["type"] == "MODEL_CALL_END"
            and record["reply_id"] == "worker-reply"
        )
        self.assertEqual(worker_model["agent"], "ConversationWorker")


class CompressionLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_automatic_compression_is_one_tool_span_with_token_breakdown(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = FakeCompressionAgent()
        removed_message_id = agent.state.context[0].id
        removed_block_id = agent.state.context[0].content[0].id
        tracer = FakeTracer()

        async def next_handler(**kwargs):
            del kwargs
            agent.state.context = [agent.state.context[-1]]
            agent.state.summary = (
                "S" * 10 + "\n<system-reminder>The compressed context is offloaded to "
                "'sessions/session-1/context.jsonl', you can refer to it when "
                "needed.</system-reminder>"
            )

        middleware = CompressionLoggingMiddleware(root, save_summary=True)
        with (
            patch(
                "apps.auto_weekly5.observability.trace.get_tracer",
                return_value=tracer,
            ),
            patch(
                "apps.auto_weekly5.observability.trace.get_current_span",
                return_value=SimpleNamespace(is_recording=lambda: False),
            ),
            self.assertLogs("apps.auto_weekly5.events", level="INFO") as logs,
        ):
            await middleware.on_compress_context(
                agent,
                {"context_config": None, "instructions": None},
                next_handler,
            )

        self.assertEqual(len(tracer.spans), 1)
        span = tracer.spans[0]
        self.assertEqual(span.name, "execute_tool CompressContext")
        self.assertEqual(span.attributes["gen_ai.operation.name"], "execute_tool")
        self.assertEqual(span.attributes["gen_ai.tool.name"], "CompressContext")
        self.assertEqual(span.attributes["agentscope.compression.trigger"], "automatic")
        self.assertEqual(
            span.attributes["agentscope.compression.stage"],
            "before_reasoning",
        )
        self.assertTrue(span.attributes["agentscope.compression.synthetic"])
        result = json.loads(span.attributes["gen_ai.tool.call.result"])
        self.assertEqual(result["outcome"], "compressed")
        self.assertEqual(result["before_tokens"], 80)
        self.assertEqual(result["compressed_tokens"], 60)
        self.assertEqual(result["reserved_tokens"], 20)
        self.assertGreater(result["summary_tokens"], 10)
        self.assertEqual(result["after_tokens"], 20 + result["summary_tokens"])
        self.assertEqual(result["saved_tokens"], 80 - result["after_tokens"])
        self.assertEqual(result["offload_path"], "sessions/session-1/context.jsonl")
        self.assertEqual(
            result["compressed_parts"][0]["message_id"], removed_message_id
        )
        self.assertEqual(result["compressed_parts"][0]["block_id"], removed_block_id)
        self.assertEqual(result["compressed_parts"][0]["tokens"], 60)
        summary_path = Path(result["summary_path"])
        self.assertTrue(summary_path.is_file())
        self.assertEqual(summary_path.name, "001-summary.md")
        self.assertIn("leader/session-1", summary_path.as_posix())
        serialized_logs = "\n".join(logs.output)
        self.assertNotIn("A" * 20, serialized_logs)
        self.assertNotIn("S" * 10, serialized_logs)

    async def test_below_threshold_does_not_create_compression_span(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = FakeCompressionAgent()
        agent.state.context = [UserMsg("user", "short")]
        tracer = FakeTracer()
        called = False

        async def next_handler(**kwargs):
            nonlocal called
            del kwargs
            called = True

        middleware = CompressionLoggingMiddleware(root, save_summary=True)
        with patch(
            "apps.auto_weekly5.observability.trace.get_tracer",
            return_value=tracer,
        ):
            await middleware.on_compress_context(
                agent,
                {"context_config": None, "instructions": None},
                next_handler,
            )

        self.assertTrue(called)
        self.assertEqual(tracer.spans, [])
        self.assertEqual(list(root.rglob("*-summary.md")), [])

    async def test_explicit_tool_path_reuses_official_span(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = FakeCompressionAgent()
        tracer = FakeTracer()
        official_span = FakeSpan("execute_tool CompressContext")
        official_span.attributes["gen_ai.tool.call.result"] = "official-result"

        async def next_handler(**kwargs):
            del kwargs
            agent.state.context = [agent.state.context[-1]]
            agent.state.summary = "summary"

        middleware = CompressionLoggingMiddleware(root, save_summary=False)
        with (
            patch(
                "apps.auto_weekly5.observability.trace.get_tracer",
                return_value=tracer,
            ),
            patch(
                "apps.auto_weekly5.observability.trace.get_current_span",
                return_value=official_span,
            ),
        ):
            await middleware.on_compress_context(
                agent,
                {"context_config": agent.context_config, "instructions": None},
                next_handler,
            )

        self.assertEqual(tracer.spans, [])
        self.assertEqual(
            official_span.attributes["agentscope.compression.trigger"],
            "tool",
        )
        self.assertFalse(official_span.attributes["agentscope.compression.synthetic"])
        self.assertEqual(
            official_span.attributes["gen_ai.tool.call.result"],
            "official-result",
        )

    async def test_tool_call_and_result_with_same_id_are_not_merged(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = FakeCompressionAgent()
        message = AssistantMsg(
            "leader",
            [
                ToolCallBlock(id="call-1", name="Read", input="{}"),
                ToolResultBlock(
                    id="call-1",
                    name="Read",
                    output="ok",
                    state=ToolResultState.SUCCESS,
                ),
            ],
        )
        agent.state.context = [message]
        tracer = FakeTracer()

        async def next_handler(**kwargs):
            del kwargs
            agent.state.context = [
                message.model_copy(update={"content": [message.content[1]]}, deep=True)
            ]
            agent.state.summary = "summary"

        middleware = CompressionLoggingMiddleware(root, save_summary=False)
        with (
            patch(
                "apps.auto_weekly5.observability.trace.get_tracer",
                return_value=tracer,
            ),
            patch(
                "apps.auto_weekly5.observability.trace.get_current_span",
                return_value=SimpleNamespace(is_recording=lambda: False),
            ),
        ):
            await middleware.on_compress_context(
                agent,
                {"context_config": None, "instructions": None},
                next_handler,
            )

        result = json.loads(tracer.spans[0].attributes["gen_ai.tool.call.result"])
        self.assertEqual(len(result["compressed_parts"]), 1)
        self.assertEqual(result["compressed_parts"][0]["block_type"], "tool_call")

    async def test_metric_failure_does_not_change_successful_compression(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        agent = FakeCompressionAgent()
        tracer = FakeTracer()
        calls = 0

        async def count_tokens(messages, tools):
            nonlocal calls
            del messages, tools
            calls += 1
            if calls > 1:
                raise RuntimeError("metric failed")
            return 80

        agent.model.count_tokens = count_tokens

        async def next_handler(**kwargs):
            del kwargs
            agent.state.context = [agent.state.context[-1]]
            agent.state.summary = "compression succeeded"

        middleware = CompressionLoggingMiddleware(root, save_summary=False)
        with (
            patch(
                "apps.auto_weekly5.observability.trace.get_tracer",
                return_value=tracer,
            ),
            patch(
                "apps.auto_weekly5.observability.trace.get_current_span",
                return_value=SimpleNamespace(is_recording=lambda: False),
            ),
            self.assertLogs("apps.auto_weekly5.events", level="ERROR"),
        ):
            await middleware.on_compress_context(
                agent,
                {"context_config": None, "instructions": None},
                next_handler,
            )

        self.assertEqual(agent.state.summary, "compression succeeded")
        self.assertTrue(
            tracer.spans[0].attributes["agentscope.compression.metrics_error"]
        )


if __name__ == "__main__":
    unittest.main()
