"""纯离线测试：范围约束、ASR、统计、429及正文保存。"""

import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
from openai import RateLimitError

from apps.auto_weekly2.__main__ import CHAPTERS, Log, generate
from apps.auto_weekly2.database import Database
from apps.auto_weekly2.model import Model, retry_seconds
from apps.auto_weekly2.statistics import calculate, read_stats


def normalized_sql(sql):
    """忽略注释和排版，验证SQL结构而不是文件的空格布局。"""
    return (
        re.sub(r"\s+", " ", re.sub(r"/\*.*?\*/", "", sql, flags=re.S))
        .strip()
        .replace(", ", ",")
    )


SCOPE = dict(
    tenant_id="tenant",
    account_id="account",
    industry="汽车",
    start="2026-10-26",
    end="2026-11-02",
)
CALL = dict(
    call_id="1",
    call_type="呼入",
    duration=30,
    start_time="2026-10-27 01:00:00",
    end_time="2026-10-27 01:00:30",
    time_period="夜间",
)


class Queries(unittest.TestCase):
    def test_scope_every_query_and_asr_merge(self):
        db = Database(None, SCOPE, lambda *a: None)
        seen = []

        def query(sql, params):
            seen.append((sql, params))
            if "a.task_id" in sql:
                return [
                    dict(
                        id=i,
                        task_id=f"call_{i}",
                        spk=i,
                        begin=i,
                        end=i + 1,
                        text=f"原文{i}",
                    )
                    for i in (1, 2)
                ]
            return [CALL]

        db.query = query
        result = db.get_call("1", limit=1)
        self.assertEqual(result["next_offset"], 1)
        self.assertIn("原文1", result["transcript"])
        self.assertNotIn("原文2", result["transcript"])
        self.assertIn("ORDER BY a.`begin`,a.id", normalized_sql(seen[-1][0]))
        db.search_calls(
            keyword="x%'",
            tag_name="意向",
            tag_value="高",
            label_name="情绪",
            text_result="平静",
            duration_min=0,
        )
        db.statistics_rows()
        for sql, params in seen:
            self.assertNotIn("2AND", sql)
            self.assertNotIn("%sAND", sql)
            self.assertNotIn("m.call_idAND", sql)
            for clause in (
                "m.tenant_id=%s",
                "m.account_id=%s",
                "m.industry=%s",
                "m.analyze_status=2",
                "m.start_time>=%s",
                "m.start_time<%s",
            ):
                self.assertIn(clause, sql)
            self.assertEqual(
                params[:5], ["tenant", "2026-10-26", "2026-11-02", "account", "汽车"]
            )
            self.assertNotIn("x%'", sql)

    def test_resource_templates_and_prompts_are_loaded(self):
        from apps.auto_weekly2.__main__ import COMMON
        from apps.auto_weekly2.model import TOOLS
        from apps.auto_weekly2.resources import load_prompt, load_sql, load_tools

        self.assertEqual(COMMON, load_prompt("common"))
        for key, _, task in CHAPTERS:
            self.assertEqual(task, load_prompt(key))
        self.assertEqual(TOOLS, load_tools())
        db = Database(None, SCOPE, lambda *a: None)
        self.assertEqual(
            normalized_sql(db.where),
            "m.tenant_id=%s AND m.start_time>=%s AND m.start_time<%s AND m.analyze_status=2 AND m.account_id=%s AND m.industry=%s",
        )
        self.assertIn("WHERE " + db.where, load_sql("calls", scope=db.where))
        self.assertIn("行动建议", load_prompt("summary"))

    def test_counts_original_values_and_pagination(self):
        stats = calculate(
            [CALL, CALL],
            [dict(type=1, label_name="标签", text_result="高,中", count=1)],
            [dict(tag_name="意向", tag_value=None, count=2)],
        )
        self.assertEqual(stats["calls"]["total"], 1)
        self.assertEqual(stats["calls"]["duration_total"], 30)
        self.assertEqual(stats["tag_records"], 2)
        self.assertEqual(
            read_stats(stats, "details")["items"][0]["text_result"], "高,中"
        )

    def test_secret_redaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Log(Path(tmp), ["private-key"])
            log("test", {"value": "private-key"})
            self.assertNotIn("private-key", (Path(tmp) / "run.log").read_text())


class Workflow(unittest.IsolatedAsyncioTestCase):
    async def test_chapter_order_partial_output_and_html_escape(self):
        class DB:
            def statistics_rows(self):
                return [CALL], [], []

            def search_calls(self, **kw):
                return {}

            def get_call(self, **kw):
                return {}

        class Chat:
            def __init__(self):
                self.calls = []

            async def chapter(self, prompt, payload, functions, progress):
                self.calls.append(payload)
                progress("极氪001，预算30万，<script>alert(1)</script>")
                if len(self.calls) == 2:
                    raise RuntimeError("失败")
                return "正文"

        chat = Chat()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            status = await generate(DB(), chat, root, SCOPE, lambda *a: None)
            self.assertEqual(status, "partial")
            self.assertEqual(
                [x["task"] for x in chat.calls[:5]], [c[2] for c in CHAPTERS]
            )
            self.assertIn("lead_quality", chat.calls[1]["memory"])
            self.assertIn("极氪001", (root / "customer_needs.md").read_text())
            self.assertNotIn("<script>", (root / "report.html").read_text())
            self.assertEqual(
                len(json.loads((root / "state.json").read_text())["chapters"]), 5
            )

    async def test_429_wait_and_success(self):
        response = httpx.Response(
            429,
            headers={"retry-after": "120"},
            request=httpx.Request("POST", "https://example.invalid"),
        )
        error = RateLimitError("busy", response=response, body={})
        self.assertEqual(retry_seconds(error), 120)
        model = Model.__new__(Model)
        model.name = "fake"
        model.log = lambda *a: None
        model.sleep = AsyncMock()
        reply = SimpleNamespace(
            choices=[SimpleNamespace(message="ok")],
            model_dump=lambda **kw: {"result": "ok"},
        )
        create = AsyncMock(side_effect=[error, reply])
        model.client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        self.assertEqual(await model.request([], []), "ok")
        self.assertEqual(sum(c.args[0] for c in model.sleep.call_args_list), 120)
        self.assertEqual(create.await_count, 2)

    async def test_actual_tool_loop_sends_results_and_keeps_text(self):
        from openai.types.chat import ChatCompletionMessage

        model = Model.__new__(Model)
        events = []
        model.log = lambda event, value: events.append(event)
        first = ChatCompletionMessage(
            role="assistant",
            content="先查看转写",
            tool_calls=[
                dict(
                    id="q1",
                    type="function",
                    function=dict(name="get_call", arguments='{"call_id":"1"}'),
                )
            ],
        )
        final = ChatCompletionMessage(
            role="assistant", content="客户表达购车需求，建议约定试驾时间。"
        )
        model.request = AsyncMock(side_effect=[first, final])
        saved = []
        result = await model.chapter(
            "分析",
            {},
            dict(get_call=lambda call_id: dict(transcript="原文", next_offset=None)),
            saved.append,
        )
        self.assertIn("客户表达购车需求", result)
        messages = model.request.call_args.args[0]
        self.assertTrue(
            any(m.get("role") == "tool" and "原文" in m["content"] for m in messages)
        )
        self.assertIn("tool_input", events)
        self.assertIn("tool_output", events)
        self.assertEqual(saved[-1], result)

    async def test_429_exhaustion_is_bounded(self):
        response = httpx.Response(
            429,
            headers={"retry-after": "0"},
            request=httpx.Request("POST", "https://example.invalid"),
        )
        error = RateLimitError("busy", response=response, body={})
        model = Model.__new__(Model)
        model.name = "fake"
        model.log = lambda *a: None
        model.sleep = AsyncMock()
        create = AsyncMock(side_effect=error)
        model.client = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=create))
        )
        with self.assertRaises(RateLimitError):
            await model.request([], [])
        self.assertEqual(create.await_count, 3)
