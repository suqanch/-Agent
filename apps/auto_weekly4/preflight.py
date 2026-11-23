"""逐阶段定位模型协议兼容性；不执行工具，不读写既有报告或会话。"""

import argparse
import asyncio
import hashlib
import json
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel

from .config import ROOT, load_settings
from .diagnostics import safe_error
from .first_input import prepare_first_input
from .model import build_model


class ProbeResult(BaseModel):
    status: Literal["ok"]


# 各实验独立继续；仅缺少本地装配结果或有效工具调用时跳过依赖实验。
PHASES = (
    "minimal_chat",
    "alternating_chat",
    "consecutive_users",
    "merged_users",
    "minimal_tool",
    "system_tool",
    "parts_tool",
    "named_tool",
    "system_text",
    "content_parts",
    "message_names",
    "agent_messages",
    "single_tool",
    "parallel_tool_calls",
    "agent_first_input",
    "configured_stream",
    "tool_call",
    "tool_result",
    "compression_structured_output",
)
HINTS = {
    "alternating_chat": "检查 user/assistant/user 多轮消息。",
    "consecutive_users": "检查连续 user 消息支持。",
    "merged_users": "检查合并 user 后的分段内容。",
    "minimal_tool": "检查最小字符串 user 加一个工具。",
    "system_tool": "检查字符串 system/user 加工具。",
    "parts_tool": "检查分段内容加工具。",
    "named_tool": "检查 name 与分段内容加工具。",
    "minimal_chat": "最小请求失败：先核对模型路由、凭据或服务状态。",
    "system_text": "仅新增 system 消息；核对后端是否支持 system。",
    "content_parts": "仅把文本字符串改成 content 数组；核对消息内容格式。",
    "message_names": "仅新增 system 的 name 字段；核对网关是否接受 name。",
    "agent_messages": "完整首轮消息失败但简化格式已通过；检查提示词长度、内容或运行提示序列。",
    "single_tool": "仅新增一个简单工具定义；核对原生 tools 协议。",
    "parallel_tool_calls": "仅新增 parallel_tool_calls=false；核对该参数。",
    "agent_first_input": "完整首轮工具集合失败；核对各工具 schema、数量和总请求大小。",
    "configured_stream": "非流式首轮通过，配置的流式请求失败；核对 stream_options 和 SSE。",
    "tool_call": "工具定义可提交但强制调用未通过；核对 tool_choice 和工具调用响应。",
    "tool_result": "工具调用返回后续轮失败；核对 role=tool、调用 ID 与多轮协议。",
    "compression_structured_output": "普通推理和工具往返已通过；检查压缩所用的结构化输出协议。",
}
ECHO_TOOL = {
    "type": "function",
    "function": {
        "name": "preflight_echo",
        "description": "Return the supplied value for protocol testing.",
        "parameters": {
            "type": "object",
            "properties": {"value": {"type": "string"}},
            "required": ["value"],
        },
    },
}


def request_summary(request):
    """只记录形状、大小与摘要，不保存正文、参数内容、响应正文或认证头。"""
    body = json.loads(request.content)
    messages = body.get("messages", [])
    return {
        "keys": sorted(body),
        "body_bytes": len(request.content),
        "body_sha256": hashlib.sha256(request.content).hexdigest(),
        "roles": [message["role"] for message in messages],
        "content_types": [
            type(message.get("content")).__name__ for message in messages
        ],
        "named_messages": sum("name" in message for message in messages),
        "tool_count": len(body.get("tools", [])),
        "tool_names": [tool["function"]["name"] for tool in body.get("tools", [])],
        "parallel_tool_calls": body.get("parallel_tool_calls"),
        "stream": body.get("stream", False),
        "tool_choice_present": "tool_choice" in body,
    }


async def consume(response):
    if hasattr(response, "__aiter__"):
        final = None
        async for chunk in response:
            if chunk.is_last:
                final = chunk
        response = final
    if (
        response is None
        or response.finished_reason != "completed"
        or not response.content
    ):
        raise RuntimeError("模型响应为空或未完成")
    return response


def check_completion(response, *, allow_tools=False):
    if not response.choices:
        raise RuntimeError("模型没有返回 choices")
    message = response.choices[0].message
    if not (message.content and message.content.strip()) and not (
        allow_tools and message.tool_calls
    ):
        raise RuntimeError("模型响应为空，或未返回所需类型")
    return message


async def probe(settings, *, until=None):
    if until is not None and until not in PHASES:
        raise ValueError("未知预检阶段")
    timeout = settings.client["timeout"]
    model = build_model(
        replace(
            settings,
            model=settings.model | {"max_retries": 0, "stream": False},
            client=settings.client | {"max_retries": 0},
        )
    )
    result = {
        "status": "failed",
        "model": settings.values["OPENAI_MODEL"],
        "stream": settings.model["stream"],
        "message_format": settings.message_format,
        "timeout_seconds_per_check": timeout,
        "preflight_retries": 0,
        "coverage": "incomplete",
        "requested_until": until or PHASES[-1],
        "checks": [],
    }
    failures = []
    active = None
    initial = None
    agent_wire = None
    echo_message = None
    user = {"role": "user", "content": "你好，请只回复 ok。"}
    system = {"role": "system", "content": "这是协议预检，请简短回答。"}
    text_messages = [system, user]
    part_messages = [
        {**m, "content": [{"type": "text", "text": m["content"]}]}
        for m in text_messages
    ]
    named_messages = [{**part_messages[0], "name": "system"}, part_messages[1]]
    client = model.client._client

    async def on_request(request):
        if active is not None:
            active["requests"].append(request_summary(request))

    async def on_response(response):
        if active is not None and active["requests"]:
            active["requests"][-1]["http_status"] = response.status_code
            request_id = response.headers.get("x-request-id")
            if request_id:
                active["requests"][-1]["request_id"] = request_id

    client.event_hooks["request"].append(on_request)
    client.event_hooks["response"].append(on_response)

    async def raw(
        messages, *, tools=None, parallel=False, tool_choice=None, allow_tools=False
    ):
        payload = {"model": model.model, "messages": messages, "stream": False}
        if tools:
            payload["tools"] = tools
        if parallel:
            payload["parallel_tool_calls"] = False
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        return check_completion(
            await model.client.chat.completions.create(**payload),
            allow_tools=allow_tools,
        )

    try:
        selected = PHASES[: PHASES.index(until) + 1] if until else PHASES
        for phase in selected:
            result["phase"] = phase
            active = {"phase": phase, "status": "running", "requests": []}
            result["checks"].append(active)
            dependency_missing = (
                (phase in ("single_tool", "parallel_tool_calls") and agent_wire is None)
                or (
                    phase
                    in (
                        "agent_first_input",
                        "configured_stream",
                        "compression_structured_output",
                    )
                    and initial is None
                )
                or (phase == "tool_result" and echo_message is None)
            )
            if dependency_missing:
                active.update(status="skipped", reason="前置装配或有效工具调用缺失")
                print(f"模型预检跳过：{phase}；{active['reason']}", flush=True)
                continue
            skip = (
                phase == "parallel_tool_calls"
                and settings.model_parameters["parallel_tool_calls"]
            ) or (phase == "configured_stream" and not settings.model["stream"])
            if skip:
                active.update(status="skipped", reason="当前正式配置不使用该参数或模式")
                print(
                    f"模型预检跳过：{phase}；当前正式配置不使用该参数或模式", flush=True
                )
                continue
            started = time.monotonic()
            print(f"模型预检开始：{phase}；时限 {timeout:g} 秒，不重试", flush=True)
            deadline = None
            try:
                async with asyncio.timeout(timeout) as deadline:
                    if phase == "minimal_chat":
                        await raw([user])
                    elif phase == "alternating_chat":
                        await raw([user, {"role": "assistant", "content": "ok"}, user])
                    elif phase == "consecutive_users":
                        await raw([system, user, user])
                    elif phase == "merged_users":
                        from .message_format import merge_user_turns

                        await raw(merge_user_turns([system, user, user]))
                    elif phase in (
                        "minimal_tool",
                        "system_tool",
                        "parts_tool",
                        "named_tool",
                    ):
                        variants = {
                            "minimal_tool": [user],
                            "system_tool": text_messages,
                            "parts_tool": part_messages,
                            "named_tool": named_messages,
                        }
                        await raw(variants[phase], tools=[ECHO_TOOL], allow_tools=True)
                    elif phase == "system_text":
                        await raw(text_messages)
                    elif phase == "content_parts":
                        await raw(part_messages)
                    elif phase == "message_names":
                        await raw(named_messages)
                    elif phase == "agent_messages":
                        initial, agent_wire = await prepare_first_input(settings)
                        await raw(agent_wire)
                    elif phase == "single_tool":
                        await raw(agent_wire, tools=[ECHO_TOOL], allow_tools=True)
                    elif phase == "parallel_tool_calls":
                        await raw(
                            agent_wire,
                            tools=[ECHO_TOOL],
                            parallel=True,
                            allow_tools=True,
                        )
                    elif phase in ("agent_first_input", "configured_stream"):
                        model.stream = (
                            settings.model["stream"]
                            if phase == "configured_stream"
                            else False
                        )
                        await consume(await model(**initial))
                        model.stream = False
                    elif phase == "tool_call":
                        echo_message = await raw(
                            [
                                system,
                                {
                                    "role": "user",
                                    "content": '请调用 preflight_echo，value="ok"。',
                                },
                            ],
                            tools=[ECHO_TOOL],
                            tool_choice={
                                "type": "function",
                                "function": {"name": "preflight_echo"},
                            },
                            allow_tools=True,
                        )
                        calls = echo_message.tool_calls or []
                        if (
                            len(calls) != 1
                            or calls[0].function.name != "preflight_echo"
                            or not calls[0].id
                            or json.loads(calls[0].function.arguments)
                            != {"value": "ok"}
                        ):
                            echo_message = None
                            raise RuntimeError("未返回有效的 preflight_echo 调用")
                    elif phase == "tool_result":
                        call = echo_message.tool_calls[0]
                        await raw(
                            [
                                system,
                                {
                                    "role": "user",
                                    "content": '请调用 preflight_echo，value="ok"，收到工具结果后回复 ok。',
                                },
                                {
                                    "role": "assistant",
                                    "content": echo_message.content,
                                    "tool_calls": [call.model_dump(exclude_none=True)],
                                },
                                {
                                    "role": "tool",
                                    "tool_call_id": call.id,
                                    "content": '{"value":"ok"}',
                                },
                            ],
                            tools=[ECHO_TOOL],
                        )
                    else:
                        response = await model.generate_structured_output(
                            initial["messages"], ProbeResult
                        )
                        if response.finished_reason != "completed":
                            raise RuntimeError("结构化输出未完成")
                        ProbeResult.model_validate(response.content)
                active.update(
                    status="passed",
                    elapsed_seconds=round(time.monotonic() - started, 3),
                )
                print(
                    f"模型预检通过：{phase}；耗时 {active['elapsed_seconds']:g} 秒",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001 - 每阶段保存脱敏错误，不吞掉失败
                error = (
                    TimeoutError(f"{phase} 超过 {timeout:g} 秒总时限")
                    if deadline is not None and deadline.expired()
                    else exc
                )
                active.update(
                    status="failed",
                    elapsed_seconds=round(time.monotonic() - started, 3),
                    error=safe_error(error, settings.values["OPENAI_API_KEY"]),
                )
                if phase == "tool_call":
                    echo_message = None
                failures.append(phase)
                if len(failures) == 1:
                    result.update(error=active["error"], recommendation=HINTS[phase])
                print(f"模型预检失败：{phase}。{HINTS[phase]}", flush=True)
            finally:
                model.stream = False
        result["failed_phases"] = failures
        result["status"] = "failed" if failures else "success"
        result["coverage"] = (
            "partial"
            if until not in (None, PHASES[-1])
            else "incomplete"
            if any(
                c["status"] == "skipped"
                and c.get("reason") == "前置装配或有效工具调用缺失"
                for c in result["checks"]
            )
            else "full"
        )
        if failures:
            result["phase"] = failures[0]
    finally:
        client.event_hooks["request"].remove(on_request)
        client.event_hooks["response"].remove(on_response)
        try:
            async with asyncio.timeout(min(timeout, 10)):
                await model.client.close()
        except Exception as exc:  # noqa: BLE001 - 保留原始诊断
            result["close_error"] = safe_error(exc, settings.values["OPENAI_API_KEY"])
            if result["status"] == "success":
                result.update(status="failed", phase="close_client")
    return result


async def probe_compression(settings):
    """只检验正式压缩使用的结构化摘要路径，不运行报告或工具。"""
    from agentscope.message import UserMsg

    model = build_model(settings, role="compression")
    model.max_retries = 0
    result = {"status": "failed", "model": model.model, "model_role": "compression"}
    try:
        response = await model.generate_structured_output(
            messages=[
                UserMsg(
                    "user",
                    "任务是写周报；第二章已保存，第五章尚未完成。请生成上下文摘要。",
                )
            ],
            structured_model=settings.context_config.summary_schema,
        )
        settings.context_config.summary_template.format(**response.content)
        result.update(status="passed", coverage="complete")
    except Exception as exc:  # noqa: BLE001 - 预检失败仍记录诊断
        result["error"] = safe_error(exc, settings.values["OPENAI_API_KEY"])
    finally:
        await model.client.close()
    return result


async def probe_both(settings, *, until=None):
    # 工作模型失败也继续检查压缩模型，方便一次收集两边诊断。
    work = await probe(settings, until=until)
    compression = await probe_compression(settings)
    return {
        **work,
        "status": work["status"] if compression["status"] == "passed" else "failed",
        "models": {"work": work, "compression": compression},
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument(
        "--until", choices=PHASES, help="只检查到指定阶段；结果标记为 partial"
    )
    args = parser.parse_args(argv)
    directory = args.output_dir or (
        ROOT
        / "outputs/auto_weekly4/preflight"
        / (datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8])
    )
    try:
        settings = load_settings(args.env_file)
        if args.output_dir is None:
            directory = settings.output / "preflight" / directory.name
        print(
            f"模型：{settings.values['OPENAI_MODEL']}；"
            f"流式：{settings.model['stream']}；配置文件：{args.env_file.resolve()}",
            flush=True,
        )
        result = asyncio.run(probe_both(settings, until=args.until))
    except Exception as exc:  # noqa: BLE001 - CLI 失败也必须留下诊断并返回非零
        # 装配或配置失败时也保存结果；不输出可能含配置值的完整异常。
        result = {
            "status": "failed",
            "phase": "configuration_or_client",
            "error": {
                "type": type(exc).__name__,
                "message": "配置加载或模型客户端初始化失败",
            },
        }
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    (directory / "model_preflight.json").write_text(text + "\n", encoding="utf-8")
    (directory / "model_preflight.log").write_text(text + "\n", encoding="utf-8")
    print(text)
    print(f"预检诊断：{directory.resolve()}", flush=True)
    return 0 if result["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
