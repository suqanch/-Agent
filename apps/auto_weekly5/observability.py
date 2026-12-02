"""app5 的会话日志落盘配置。"""

import asyncio
import json
import logging
import re
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from pathlib import Path

from opentelemetry import trace
from opentelemetry.trace import StatusCode

from agentscope.message import UserMsg
from agentscope.middleware import MiddlewareBase

event_logger = logging.getLogger("apps.auto_weekly5.events")


def _value(value):
    """Convert enums and other scalar-like values into log-safe values."""
    return getattr(value, "value", value)


def _emit_agent_event(level, **fields):
    """Write one bounded structured event without copying payload bodies."""
    clean = {key: _value(value) for key, value in fields.items() if value is not None}
    attributes = {
        f"agent_{key}": value
        for key, value in clean.items()
        if isinstance(value, (str, bool, int, float))
    }
    event_logger.log(
        level,
        "agent_event %s",
        json.dumps(clean, ensure_ascii=False, separators=(",", ":")),
        extra=attributes,
    )


class EventLoggingMiddleware(MiddlewareBase):
    """Mirror one agent's bounded execution lifecycle into Python logging."""

    def __init__(self):
        self._reply_names = {}
        self._started = {}
        self._sizes = Counter()
        self._tool_names = {}
        self._states = {}

    async def on_reply(self, agent, input_kwargs, next_handler):
        """Log events before yielding them to the outer tracing middleware."""
        inputs = input_kwargs.get("inputs")
        self._states[agent.name] = agent.state
        self._log_input(inputs, agent.name)
        try:
            async for event in next_handler(**input_kwargs):
                self._record(event, agent.name)
                yield event
        except asyncio.CancelledError:
            event_logger.warning(
                "agent_stream_cancelled agent=%s input_type=%s",
                agent.name,
                type(inputs).__name__,
                extra={
                    "agent_event_type": "STREAM_CANCELLED",
                    "agent_name": agent.name,
                },
            )
            raise
        except GeneratorExit:
            event_logger.info(
                "agent_stream_closed agent=%s input_type=%s",
                agent.name,
                type(inputs).__name__,
                extra={
                    "agent_event_type": "STREAM_CLOSED",
                    "agent_name": agent.name,
                },
            )
            raise
        except BaseException as exc:
            event_logger.exception(
                "agent_stream_failed agent=%s input_type=%s error_type=%s",
                agent.name,
                type(inputs).__name__,
                type(exc).__name__,
                extra={
                    "agent_event_type": "STREAM_FAILED",
                    "agent_name": agent.name,
                    "agent_error_type": type(exc).__name__,
                },
            )
            raise

    @staticmethod
    def _event_type(event):
        raw = getattr(event, "type", type(event).__name__)
        return str(_value(raw))

    @staticmethod
    def _reply_id(event):
        reply_id = getattr(event, "reply_id", None)
        if reply_id is None and isinstance(getattr(event, "value", None), dict):
            reply_id = event.value.get("reply_id")
        return reply_id

    def _log_input(self, inputs, agent_name):
        values = inputs if isinstance(inputs, list) else [inputs]
        input_chars = 0
        for value in values:
            get_text = getattr(value, "get_text_content", None)
            if callable(get_text):
                input_chars += len(get_text() or "")
        fields = {
            "type": "STREAM_INPUT",
            "input_type": type(inputs).__name__,
            "input_count": len(values),
            "input_chars": input_chars,
            "agent": agent_name,
        }
        reply_id = getattr(inputs, "reply_id", None)
        if reply_id:
            fields["reply_id"] = reply_id
            fields["agent"] = self._reply_names.get(reply_id, agent_name)
        input_event_type = getattr(inputs, "type", None)
        if input_event_type is not None:
            fields["input_event_type"] = input_event_type
        confirm_results = getattr(inputs, "confirm_results", None)
        if confirm_results is not None:
            fields["confirmed"] = sum(item.confirmed for item in confirm_results)
            fields["rejected"] = sum(not item.confirmed for item in confirm_results)
        execution_results = getattr(inputs, "execution_results", None)
        if execution_results is not None:
            fields["result_count"] = len(execution_results)
            fields["states"] = ",".join(
                str(_value(item.state)) for item in execution_results
            )
        self._emit(logging.INFO, **fields)

    def _start(self, *key):
        self._started[key] = time.monotonic()

    def _elapsed(self, *key):
        started = self._started.pop(key, None)
        if started is None:
            return None
        return round((time.monotonic() - started) * 1000, 3)

    def _agent_state(self, agent_name):
        if not agent_name or agent_name == "unknown":
            return {}
        state = self._states.get(agent_name)
        if state is None:
            return {}
        summary = state.summary
        summary_chars = (
            len(summary)
            if isinstance(summary, str)
            else sum(len(block.model_dump_json()) for block in summary)
        )
        fields = {
            "iteration": state.cur_iter,
            "context_messages": len(state.context),
            "summary_chars": summary_chars,
        }
        task_counts = Counter(task.state for task in state.tasks_context.tasks)
        if task_counts:
            fields.update(
                tasks_pending=task_counts["pending"],
                tasks_in_progress=task_counts["in_progress"],
                tasks_completed=task_counts["completed"],
            )
        return fields

    def _clear_reply(self, reply_id):
        """Release completed lifecycle counters for a reply."""
        self._reply_names.pop(reply_id, None)
        self._tool_names = {
            key: value for key, value in self._tool_names.items() if key[0] != reply_id
        }
        self._started = {
            key: value
            for key, value in self._started.items()
            if reply_id not in key[1:]
        }
        self._sizes = Counter(
            {
                key: value
                for key, value in self._sizes.items()
                if reply_id not in key[1:]
            }
        )

    def _emit(self, level, **fields):
        _emit_agent_event(level, **fields)

    def _record(self, event, default_agent):
        event_type = self._event_type(event)
        reply_id = self._reply_id(event)

        if not hasattr(event, "type"):
            self._emit(
                logging.INFO,
                type="FINAL_MESSAGE",
                agent=getattr(event, "name", default_agent),
                reply_id=getattr(event, "id", reply_id),
                role=getattr(event, "role", None),
                finished_reason=getattr(event, "finished_reason", None),
                content_blocks=len(getattr(event, "content", [])),
                has_structured_output=bool(getattr(event, "structured_output", None)),
            )
            return

        if event_type == "REPLY_START":
            agent = event.name
            self._reply_names[reply_id] = agent
            self._start("reply", reply_id)
            self._emit(
                logging.INFO,
                type=event_type,
                agent=agent,
                session_id=event.session_id,
                reply_id=reply_id,
                **self._agent_state(agent),
            )
            return

        agent = self._reply_names.get(
            reply_id,
            getattr(event, "name", default_agent),
        )
        common = {"type": event_type, "agent": agent, "reply_id": reply_id}

        if event_type == "REPLY_END":
            error = getattr(event, "error", None)
            finished_reason = str(_value(event.finished_reason))
            level = logging.INFO
            if error is not None or finished_reason == "error":
                level = logging.ERROR
            elif finished_reason in {"interrupted", "exceed_max_iters"}:
                level = logging.WARNING
            self._emit(
                level,
                **common,
                session_id=event.session_id,
                finished_reason=event.finished_reason,
                error_type=getattr(error, "type", None),
                error_message=(getattr(error, "message", "")[:500] or None),
                duration_ms=self._elapsed("reply", reply_id),
                **self._agent_state(agent),
            )
            self._clear_reply(reply_id)
            return

        if event_type == "MODEL_CALL_START":
            self._start("model", reply_id)
            self._emit(logging.INFO, **common, model=event.model_name)
            return
        if event_type == "MODEL_CALL_END":
            self._emit(
                logging.INFO,
                **common,
                finished_reason=event.finished_reason,
                input_tokens=event.input_tokens,
                output_tokens=event.output_tokens,
                cache_input_tokens=event.cache_input_tokens,
                cache_creation_input_tokens=event.cache_creation_input_tokens,
                duration_ms=self._elapsed("model", reply_id),
            )
            return

        tool_call_id = getattr(event, "tool_call_id", None)
        tool_key = (reply_id, tool_call_id)
        if event_type == "TOOL_CALL_START":
            self._tool_names[tool_key] = event.tool_call_name
            self._sizes[("tool_input", *tool_key)] = 0
            self._start("tool_call", *tool_key)
            self._emit(
                logging.INFO,
                **common,
                tool=event.tool_call_name,
                tool_call_id=tool_call_id,
            )
            return
        if event_type == "TOOL_CALL_DELTA":
            self._sizes[("tool_input", *tool_key)] += len(event.delta)
            return
        if event_type == "TOOL_CALL_END":
            self._emit(
                logging.INFO,
                **common,
                tool=self._tool_names.get(tool_key, "unknown"),
                tool_call_id=tool_call_id,
                input_chars=self._sizes.pop(("tool_input", *tool_key), 0),
                duration_ms=self._elapsed("tool_call", *tool_key),
            )
            return

        if event_type == "TOOL_RESULT_START":
            self._tool_names[tool_key] = event.tool_call_name
            self._sizes[("tool_output", *tool_key)] = 0
            self._sizes[("tool_data", *tool_key)] = 0
            self._start("tool_result", *tool_key)
            self._emit(
                logging.INFO,
                **common,
                tool=event.tool_call_name,
                tool_call_id=tool_call_id,
                state="running",
            )
            return
        if event_type == "TOOL_RESULT_TEXT_DELTA":
            self._sizes[("tool_output", *tool_key)] += len(event.delta)
            return
        if event_type == "TOOL_RESULT_DATA_DELTA":
            self._sizes[("tool_output", *tool_key)] += len(
                event.data or event.url or ""
            )
            self._sizes[("tool_data", *tool_key)] += 1
            return
        if event_type == "TOOL_RESULT_END":
            state = str(_value(event.state))
            level = logging.INFO
            if state == "error":
                level = logging.ERROR
            elif state != "success":
                level = logging.WARNING
            self._emit(
                level,
                **common,
                tool=self._tool_names.pop(tool_key, "unknown"),
                tool_call_id=tool_call_id,
                state=event.state,
                output_chars=self._sizes.pop(("tool_output", *tool_key), 0),
                data_blocks=self._sizes.pop(("tool_data", *tool_key), 0),
                duration_ms=self._elapsed("tool_result", *tool_key),
                **self._agent_state(agent),
            )
            return

        block_id = getattr(event, "block_id", None)
        block_kind = (
            event_type.removesuffix("_START")
            .removesuffix("_DELTA")
            .removesuffix("_END")
        )
        block_key = (block_kind, reply_id, block_id)
        if event_type.endswith("_BLOCK_START") or event_type == "DATA_BLOCK_START":
            self._sizes[block_key] = 0
            self._start("block", *block_key)
            self._emit(logging.INFO, **common, block_id=block_id)
            return
        if event_type.endswith("_BLOCK_DELTA") or event_type == "DATA_BLOCK_DELTA":
            delta = getattr(event, "delta", None)
            if delta is None:
                delta = (
                    getattr(event, "data", None) or getattr(event, "url", None) or ""
                )
            self._sizes[block_key] += len(delta)
            return
        if event_type.endswith("_BLOCK_END") or event_type == "DATA_BLOCK_END":
            size = self._sizes.pop(block_key, 0)
            explicit_text = getattr(event, "text", None)
            self._emit(
                logging.INFO,
                **common,
                block_id=block_id,
                content_chars=max(size, len(explicit_text or "")),
                duration_ms=self._elapsed("block", *block_key),
            )
            return

        if event_type == "HINT_BLOCK":
            hint = event.hint
            hint_chars = len(hint) if isinstance(hint, str) else len(str(hint))
            self._emit(
                logging.INFO,
                **common,
                block_id=event.block_id,
                source=event.source,
                content_chars=hint_chars,
            )
            return

        if event_type in {"REQUIRE_USER_CONFIRM", "REQUIRE_EXTERNAL_EXECUTION"}:
            self._emit(
                logging.INFO,
                **common,
                tool_count=len(event.tool_calls),
                tools=",".join(call.name for call in event.tool_calls),
            )
            return
        if event_type == "USER_CONFIRM_RESULT":
            self._emit(
                logging.INFO,
                **common,
                confirmed=sum(item.confirmed for item in event.confirm_results),
                rejected=sum(not item.confirmed for item in event.confirm_results),
            )
            return
        if event_type == "EXTERNAL_EXECUTION_RESULT":
            self._emit(
                logging.INFO,
                **common,
                result_count=len(event.execution_results),
                states=",".join(
                    str(_value(item.state)) for item in event.execution_results
                ),
            )
            return
        if event_type == "CUSTOM":
            self._emit(
                logging.INFO,
                **common,
                custom_name=event.name,
                value_keys=",".join(sorted(event.value)),
                progress=event.value.get("progress"),
                total=event.value.get("total"),
            )
            return
        if event_type == "EXCEED_MAX_ITERS":
            self._emit(logging.WARNING, **common, **self._agent_state(agent))
            return
        if event_type == "USER_INTERRUPT":
            self._emit(logging.WARNING, **common)
            return

        self._emit(logging.INFO, **common)


def _summary_text(summary):
    """Return the summary body in the same shape AgentScope sends onward."""
    if isinstance(summary, str):
        return summary
    return "\n".join(
        getattr(block, "text", None) or block.model_dump_json() for block in summary
    )


class CompressionLoggingMiddleware(MiddlewareBase):
    """Expose real context compression as one MLflow-compatible tool span."""

    _OFFLOAD_PATH = re.compile(r"offloaded to '([^']+)'")

    def __init__(self, directory, *, save_summary):
        self.directory = Path(directory)
        self.save_summary = save_summary

    @staticmethod
    def _safe_segment(value):
        return re.sub(r"[^0-9A-Za-z._-]+", "_", str(value)).strip("_") or "unknown"

    def _save_summary(self, agent, text):
        directory = (
            self.directory
            / self._safe_segment(agent.name)
            / self._safe_segment(agent.state.session_id)
        )
        directory.mkdir(parents=True, exist_ok=True)
        numbers = [
            int(match.group(1))
            for path in directory.glob("*-summary.md")
            if (match := re.fullmatch(r"(\d+)-summary\.md", path.name))
        ]
        path = directory / f"{max(numbers, default=0) + 1:03d}-summary.md"
        temporary = path.with_suffix(".md.tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
        return path

    @staticmethod
    async def _count(model, messages, tools=None):
        return int(await model.count_tokens(messages, tools or []))

    async def _measure_parts(self, agent, before_context, after_context):
        """Measure removed blocks using the model's one token counter."""
        after_block_ids = {
            (message.id, block.type, block.id)
            for message in after_context
            for block in message.content
        }
        removed_messages = []
        parts = []
        for message in before_context:
            removed_blocks = [
                block
                for block in message.content
                if (message.id, block.type, block.id) not in after_block_ids
            ]
            if not removed_blocks:
                continue
            removed_messages.append(
                message.model_copy(update={"content": removed_blocks}, deep=True)
            )
            for block in removed_blocks:
                one_block = message.model_copy(
                    update={"content": [block]},
                    deep=True,
                )
                parts.append(
                    {
                        "message_id": message.id,
                        "role": message.role,
                        "name": message.name,
                        "block_id": block.id,
                        "block_type": block.type,
                        "tool_name": getattr(block, "name", None),
                        "tokens": await self._count(agent.model, [one_block]),
                    }
                )
        return (
            await self._count(agent.model, removed_messages),
            parts,
            [message.id for message in removed_messages],
        )

    @staticmethod
    def _set_status(span, code, description=None):
        if span is not None and span.is_recording():
            span.set_status(code, description)

    async def on_compress_context(self, agent, input_kwargs, next_handler):
        """Trace only threshold-reaching checks; ordinary checks stay invisible."""
        config = input_kwargs.get("context_config") or agent.context_config
        before_input = await agent._prepare_model_input()
        before_tokens = int(await agent.model.count_tokens(**before_input))
        threshold = int(config.trigger_ratio * agent.model.context_size)
        if before_tokens < threshold:
            await next_handler(**input_kwargs)
            return

        trigger = "automatic" if input_kwargs.get("context_config") is None else "tool"
        stage = "before_reasoning" if trigger == "automatic" else "acting"
        current_span = trace.get_current_span()
        reuse_current = trigger == "tool" and current_span.is_recording()
        synthetic = not reuse_current
        call_id = (
            f"compression-{agent.state.reply_id or 'reply'}-{agent.state.cur_iter}"
        )
        arguments = {
            "trigger": trigger,
            "stage": stage,
            "before_tokens": before_tokens,
            "threshold_tokens": threshold,
            "context_messages": len(agent.state.context),
        }
        attributes = {
            "agentscope.compression.trigger": trigger,
            "agentscope.compression.stage": stage,
            "agentscope.compression.synthetic": synthetic,
            "agentscope.compression.before_tokens": before_tokens,
            "agentscope.compression.threshold_tokens": threshold,
        }
        if synthetic:
            attributes.update(
                {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": "CompressContext",
                    "gen_ai.tool.call.id": call_id,
                    "gen_ai.tool.call.arguments": json.dumps(
                        arguments,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                }
            )
        tracer = trace.get_tracer(__name__)
        span_scope = (
            nullcontext(current_span)
            if reuse_current
            else tracer.start_as_current_span(
                "execute_tool CompressContext",
                attributes=attributes,
            )
        )
        before_context = [
            message.model_copy(deep=True) for message in agent.state.context
        ]
        before_summary = _summary_text(agent.state.summary)
        started = time.monotonic()
        with span_scope as span:
            if reuse_current:
                span.set_attributes(attributes)
            _emit_agent_event(
                logging.INFO,
                type="CONTEXT_COMPRESSION_START",
                agent=agent.name,
                session_id=agent.state.session_id,
                trigger=trigger,
                stage=stage,
                before_tokens=before_tokens,
                threshold_tokens=threshold,
                context_messages=len(before_context),
            )
            try:
                await next_handler(**input_kwargs)
            except asyncio.CancelledError as exc:
                span.set_attribute("agentscope.compression.outcome", "cancelled")
                self._set_status(span, StatusCode.ERROR, "cancelled")
                span.record_exception(exc)
                _emit_agent_event(
                    logging.WARNING,
                    type="CONTEXT_COMPRESSION_CANCELLED",
                    agent=agent.name,
                    session_id=agent.state.session_id,
                    trigger=trigger,
                    stage=stage,
                    duration_ms=round((time.monotonic() - started) * 1000, 3),
                )
                raise
            except BaseException as exc:
                span.set_attribute("agentscope.compression.outcome", "error")
                self._set_status(span, StatusCode.ERROR, str(exc))
                span.record_exception(exc)
                _emit_agent_event(
                    logging.ERROR,
                    type="CONTEXT_COMPRESSION_FAILED",
                    agent=agent.name,
                    session_id=agent.state.session_id,
                    trigger=trigger,
                    stage=stage,
                    error_type=type(exc).__name__,
                    duration_ms=round((time.monotonic() - started) * 1000, 3),
                )
                raise

            after_summary = _summary_text(agent.state.summary)
            after_context = list(agent.state.context)
            # Image limiting can alter context before the core threshold check.
            # A summary change is the stable signal that compression itself ran.
            changed = before_summary != after_summary
            outcome = "compressed" if changed else "skipped"
            try:
                after_input = await agent._prepare_model_input()
                after_tokens = int(await agent.model.count_tokens(**after_input))
                compressed_tokens, parts, message_ids = await self._measure_parts(
                    agent,
                    before_context,
                    after_context,
                )
                reserved_tokens = await self._count(agent.model, after_context)
                summary_tokens = (
                    await self._count(
                        agent.model,
                        [UserMsg("user", agent.state.summary)],
                    )
                    if agent.state.summary
                    else 0
                )
            except Exception as exc:  # 观测失败不能改变已经成功的压缩
                span.set_attribute("agentscope.compression.outcome", outcome)
                span.set_attribute("agentscope.compression.metrics_error", True)
                self._set_status(span, StatusCode.OK)
                event_logger.exception(
                    "压缩已完成，但token明细计算失败：agent=%s session=%s error=%s",
                    agent.name,
                    agent.state.session_id,
                    type(exc).__name__,
                )
                return
            offload_match = self._OFFLOAD_PATH.search(after_summary)
            offload_path = offload_match.group(1) if offload_match else None
            summary_path = None
            if changed and self.save_summary:
                try:
                    summary_path = self._save_summary(agent, after_summary)
                except OSError:
                    event_logger.exception(
                        "压缩已完成，但摘要文件保存失败：agent=%s session=%s",
                        agent.name,
                        agent.state.session_id,
                    )

            result = {
                "outcome": outcome,
                "before_tokens": before_tokens,
                "compressed_tokens": compressed_tokens,
                "reserved_tokens": reserved_tokens,
                "summary_tokens": summary_tokens,
                "after_tokens": after_tokens,
                "saved_tokens": before_tokens - after_tokens,
                "compressed_message_ids": message_ids,
                "compressed_parts": parts,
                "offload_path": offload_path,
                "summary_path": str(summary_path) if summary_path else None,
                "summary": after_summary if changed else None,
            }
            result_attributes = {
                "agentscope.compression.outcome": outcome,
                "agentscope.compression.after_tokens": after_tokens,
                "agentscope.compression.saved_tokens": before_tokens - after_tokens,
                "agentscope.compression.compressed_tokens": compressed_tokens,
                "agentscope.compression.reserved_tokens": reserved_tokens,
                "agentscope.compression.summary_tokens": summary_tokens,
            }
            if synthetic:
                result_attributes["gen_ai.tool.call.result"] = json.dumps(
                    result,
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            span.set_attributes(result_attributes)
            self._set_status(span, StatusCode.OK)
            _emit_agent_event(
                logging.INFO,
                type="CONTEXT_COMPRESSION_END",
                agent=agent.name,
                session_id=agent.state.session_id,
                trigger=trigger,
                stage=stage,
                outcome=outcome,
                before_tokens=before_tokens,
                after_tokens=after_tokens,
                saved_tokens=before_tokens - after_tokens,
                compressed_tokens=compressed_tokens,
                reserved_tokens=reserved_tokens,
                summary_tokens=summary_tokens,
                compressed_messages=len(message_ids),
                compressed_parts=len(parts),
                offload_path=offload_path,
                summary_path=str(summary_path) if summary_path else None,
                duration_ms=round((time.monotonic() - started) * 1000, 3),
            )


@contextmanager
def session_logging(settings, directory):
    """将应用及AgentScope日志追加到当前会话的run.log。"""
    path = Path(directory) / settings.log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setLevel(settings.log_level)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
            "%Y-%m-%d %H:%M:%S",
        ),
    )
    targets = (logging.getLogger(), logging.getLogger("as"))
    previous_levels = [target.level for target in targets]
    configured_level = getattr(logging, settings.log_level)
    for target in targets:
        target.addHandler(handler)
        if target.level > configured_level:
            target.setLevel(configured_level)
    try:
        yield path
    finally:
        for target, previous_level in zip(targets, previous_levels, strict=True):
            target.removeHandler(handler)
            target.setLevel(previous_level)
        handler.close()
