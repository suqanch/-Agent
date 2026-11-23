"""逐轮可见日志与完整事件留存，不访问模型或数据库。"""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from apps.auto_weekly.agents.react_log import ReactLog


def event(kind, **kwargs):
    return SimpleNamespace(model_dump=lambda: dict(type=kind, **kwargs))


class ReactLogTest(unittest.TestCase):
    def test_rounds_visible_outputs_and_partial_flush(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = []
            path = Path(tmp) / "react.jsonl"
            trace = ReactLog("report", 2, lines.append, path, ("private-key",))
            trace.event(event("MODEL_CALL_START", model_name="fixture"))
            trace.event(
                event(
                    "TEXT_BLOCK_DELTA", block_id="b", delta="核验查询结果 private-key"
                )
            )
            trace.event(event("TEXT_BLOCK_END", block_id="b", text=None))
            trace.event(
                event("THINKING_BLOCK_DELTA", block_id="t", delta="hidden-thinking")
            )
            trace.event(
                event(
                    "TOOL_CALL_START", tool_call_id="q", tool_call_name="query_analysis"
                )
            )
            trace.event(
                event(
                    "TOOL_CALL_DELTA", tool_call_id="q", delta='{"purpose":"核验分布"}'
                )
            )
            trace.event(event("TOOL_CALL_END", tool_call_id="q"))
            trace.event(
                event(
                    "TOOL_RESULT_START",
                    tool_call_id="q",
                    tool_call_name="query_analysis",
                )
            )
            trace.event(
                event(
                    "TOOL_RESULT_TEXT_DELTA",
                    tool_call_id="q",
                    delta='{"status":"success"}',
                )
            )
            trace.event(event("TOOL_RESULT_END", tool_call_id="q", state="success"))
            trace.event(
                event(
                    "MODEL_CALL_END",
                    input_tokens=10,
                    output_tokens=20,
                    finished_reason="completed",
                )
            )
            trace.event(event("MODEL_CALL_START", model_name="fixture"))
            trace.event(
                event(
                    "TEXT_BLOCK_DELTA",
                    block_id="unfinished",
                    delta="尚未完成的公开回复",
                )
            )
            trace.finish("cancelled")
            raw = path.read_text()
            records = [json.loads(line) for line in raw.splitlines()]
            self.assertEqual(
                [e["round"] for e in records if e["event"] == "LLM开始"], [1, 2]
            )
            self.assertNotIn("hidden-thinking", raw)
            self.assertNotIn("private-key", raw)
            self.assertIn("[REDACTED]", raw)
            self.assertIn("未闭合", raw)
            self.assertIn("核验分布", raw)
            self.assertIn("工具结果", raw)
            self.assertTrue(lines)

    def test_full_trace_and_bounded_terminal(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = []
            path = Path(tmp) / "react.jsonl"
            trace = ReactLog("asr", 1, lines.append, path)
            trace.record("LLM输出", "文" * 6000)
            self.assertLess(len(lines[0]), 2600)
            self.assertEqual(len(json.loads(path.read_text())["content"]), 6000)


class StreamSafetyTest(unittest.TestCase):
    def test_public_chunks_redact_split_secret_and_ignore_thinking(self):
        with tempfile.TemporaryDirectory() as tmp:
            lines = []
            trace = ReactLog(
                "report", 1, lines.append, Path(tmp) / "react.jsonl", ("private-key",)
            )
            trace.event(event("TEXT_BLOCK_DELTA", block_id="b", delta="开头 private"))
            trace.last_chunk.clear()
            trace.event(event("TEXT_BLOCK_DELTA", block_id="b", delta="-key 结尾"))
            trace.event(
                event("THINKING_BLOCK_DELTA", block_id="t", delta="hidden-thinking")
            )
            trace.event(
                event("TEXT_BLOCK_END", block_id="b", text="开头 private-key 结尾")
            )
            trace.finish("completed")
            raw = (Path(tmp) / "react.jsonl").read_text()
            self.assertNotIn("private", raw)
            self.assertNotIn("hidden-thinking", raw)
            self.assertIn("[REDACTED]", raw)
            self.assertFalse(any("片段" in line for line in lines))

    def test_terminal_failure_does_not_drop_event_file(self):
        with tempfile.TemporaryDirectory() as tmp:

            def broken(_):
                raise OSError("closed")

            path = Path(tmp) / "react.jsonl"
            ReactLog("report", 1, broken, path).record(
                "模型结构化输出", {"overview": []}
            )
            self.assertIn("模型结构化输出", path.read_text())
