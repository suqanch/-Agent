"""在用户内网运行：分角色检查聊天、工具往返和压缩协议，不访问公司数据。"""

import argparse
import asyncio
import hashlib
import json
import re
import shutil
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from agentscope.message import Msg, ToolCallBlock, ToolResultBlock, UserMsg

from .config import ROOT, load_settings
from .model import build_model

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

NO_ARGS_TOOL = {
    "type": "function",
    "function": {
        "name": "preflight_no_args",
        "description": "No-argument tool used only for protocol testing.",
        "parameters": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
}


def probe_html_runtime(settings):
    """V3启动前检查两个Skill和离线JS运行时。"""
    checks = {
        "report_skill": (
            settings.report_skill_path / "scripts/html_pipeline.py"
        ).is_file(),
        "html_skill": (settings.html_skill_path / "scripts/main.ts").is_file(),
        "html_dependencies": (
            settings.html_skill_path / "scripts/node_modules/baoyu-md"
        ).is_dir(),
        "javascript_runtime": bool(shutil.which("bun") or shutil.which("node")),
        "local_chart_library": (
            settings.report_skill_path / "assets/vendor/chart-4.4.1.umd.min.js"
        ).is_file(),
    }
    return {
        "status": "passed" if all(checks.values()) else "failed",
        "coverage": "local_html_runtime",
        "checks": checks,
    }


def atomic_json(path, value):
    """预检结果的小型原子写入。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def safe_error(exc, api_key=""):
    """只保留预检所需的脱敏错误字段。"""
    message = str(exc).replace(api_key, "[REDACTED]") if api_key else str(exc)
    message = re.sub(r"(?i)Bearer\s+[^\s\"']+", "Bearer [REDACTED]", message)
    result = {"type": type(exc).__name__, "message": message[:1000]}
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        result["http_status"] = status
    request_id = getattr(exc, "request_id", None)
    if request_id:
        result["request_id"] = str(request_id)[:1000]
    return result


def request_summary(request):
    """记录请求形状与摘要，不保存正文和认证头。"""
    body = json.loads(request.content)
    messages = body.get("messages", [])
    return {
        "keys": sorted(body),
        "body_bytes": len(request.content),
        "body_sha256": hashlib.sha256(request.content).hexdigest(),
        "roles": [message["role"] for message in messages],
        "tool_count": len(body.get("tools", [])),
        "tool_names": [tool["function"]["name"] for tool in body.get("tools", [])],
        "stream": body.get("stream", False),
    }


async def consume(response):
    """消费流式或非流式模型响应。"""
    if hasattr(response, "__aiter__"):
        final = None
        async for chunk in response:
            if chunk.is_last:
                final = chunk
        response = final
    if response is None or response.finished_reason != "completed":
        raise RuntimeError("模型响应为空或未完成")
    return response


def check_completion(response, *, allow_tools=False):
    """检查SDK原生响应是文本或所需工具调用。"""
    if not response.choices:
        raise RuntimeError("模型没有返回 choices")
    message = response.choices[0].message
    if not (message.content and message.content.strip()) and not (
        allow_tools and message.tool_calls
    ):
        raise RuntimeError("模型未返回所需类型")
    return message


async def probe_role(settings, role):
    profile = {"leader": settings.leader, "worker": settings.worker}[role]
    model = build_model(settings, profile, purpose="reasoning")
    model.max_retries = 0
    model.client.max_retries = 0
    client = model.client._client
    result = {
        "role": role,
        "model": model.model,
        "checks": [],
        "coverage": "protocol_only",
    }
    active = None

    async def on_request(request):
        if active is not None:
            active["requests"].append(request_summary(request))

    async def on_response(response):
        if active is not None and active["requests"]:
            active["requests"][-1]["http_status"] = response.status_code

    client.event_hooks["request"].append(on_request)
    client.event_hooks["response"].append(on_response)
    timeout = settings.client["timeout"]
    call = None
    phases = (
        "chat",
        "tool_call",
        "tool_result",
        "configured_stream",
        "empty_tool_result",
    )
    model.stream = False
    try:
        for phase in phases:
            active = {"phase": phase, "requests": []}
            result["checks"].append(active)
            started = time.monotonic()
            try:
                async with asyncio.timeout(timeout):
                    if phase == "empty_tool_result":
                        # 重现无参工具返回空 arguments 后的下一轮请求。
                        # 使用正式 model/formatter 发送，不能直接用 SDK 绕过修正。
                        history = Msg(
                            name="assistant",
                            role="assistant",
                            content=[
                                ToolCallBlock(
                                    id="preflight-empty",
                                    name="preflight_no_args",
                                    input="",
                                    state="finished",
                                ),
                                ToolResultBlock(
                                    id="preflight-empty",
                                    name="preflight_no_args",
                                    output="ok",
                                    state="success",
                                ),
                            ],
                        )
                        model.stream = False
                        await consume(
                            await model(
                                messages=[
                                    UserMsg(
                                        "user",
                                        "无参工具已执行，收到工具结果后只回复 ok。",
                                    ),
                                    history,
                                ],
                                tools=[NO_ARGS_TOOL],
                            )
                        )
                        if history.get_content_blocks("tool_call")[0].input != "":
                            raise RuntimeError("预检错误：发送格式化改写了原始历史")
                    elif phase == "chat":
                        await consume(
                            await model(
                                messages=[UserMsg("user", "协议预检，只回复 ok。")]
                            )
                        )
                    elif phase == "configured_stream":
                        model.stream = settings.model["stream"]
                        await consume(
                            await model(
                                messages=[UserMsg("user", "流式协议预检，只回复 ok。")]
                            )
                        )
                    else:
                        messages = [
                            {
                                "role": "user",
                                "content": "请调用 preflight_echo，value=ok；收到结果后回复 ok。",
                            }
                        ]
                        extra = {}
                        if phase == "tool_call":
                            extra["tool_choice"] = {
                                "type": "function",
                                "function": {"name": "preflight_echo"},
                            }
                        else:
                            if call is None:
                                raise RuntimeError("缺少有效的上一阶段工具调用")
                            messages += [
                                {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [call.model_dump(exclude_none=True)],
                                },
                                {
                                    "role": "tool",
                                    "tool_call_id": call.id,
                                    "content": '{"value":"ok"}',
                                },
                            ]
                        response = await model.client.chat.completions.create(
                            model=model.model,
                            messages=messages,
                            tools=[ECHO_TOOL],
                            parallel_tool_calls=settings.model_parameters[
                                "parallel_tool_calls"
                            ],
                            **extra,
                        )
                        message = check_completion(
                            response, allow_tools=phase == "tool_call"
                        )
                        if phase == "tool_call":
                            calls = message.tool_calls or []
                            if (
                                len(calls) != 1
                                or calls[0].function.name != "preflight_echo"
                                or json.loads(calls[0].function.arguments)
                                != {"value": "ok"}
                            ):
                                raise RuntimeError("未返回有效 echo 工具调用")
                            call = calls[0]
                active["status"] = "passed"
            except Exception as exc:  # noqa: BLE001 - 各角色继续收集诊断
                active.update(
                    status="failed",
                    error=safe_error(exc, settings.values["OPENAI_API_KEY"]),
                )
            finally:
                active["elapsed_seconds"] = round(time.monotonic() - started, 3)
                print(
                    f"{role}/{phase}: {active['status']} ({active['elapsed_seconds']}s)",
                    flush=True,
                )
        result["status"] = (
            "passed"
            if all(c["status"] == "passed" for c in result["checks"])
            else "failed"
        )
    finally:
        client.event_hooks["request"].remove(on_request)
        client.event_hooks["response"].remove(on_response)
        await model.client.close()
    return result


async def probe_compression(settings):
    """只检查实际共享的Leader档位结构化摘要协议。"""
    model = build_model(settings, settings.leader, purpose="compression")
    model.max_retries = 0
    model.client.max_retries = 0
    client = model.client._client
    check = {"phase": "structured_summary", "requests": []}
    result = {
        "role": "compression",
        "model": model.model,
        "used_by": ["Leader", "DataWorker", "ConversationWorker", "Writer"],
        "checks": [check],
        "coverage": "protocol_only",
    }

    async def on_request(request):
        check["requests"].append(request_summary(request))

    async def on_response(response):
        if check["requests"]:
            check["requests"][-1]["http_status"] = response.status_code

    client.event_hooks["request"].append(on_request)
    client.event_hooks["response"].append(on_response)
    started = time.monotonic()
    try:
        try:
            async with asyncio.timeout(settings.client["timeout"]):
                response = await model.generate_structured_output(
                    [
                        UserMsg(
                            "user",
                            "周报第二章已保存，第五章尚未完成，请生成上下文摘要。",
                        )
                    ],
                    settings.context_config.summary_schema,
                )
                settings.context_config.summary_template.format(**response.content)
                if response.finished_reason != "completed":
                    raise RuntimeError("结构化摘要未完成")
            check["status"] = "passed"
        except Exception as exc:  # noqa: BLE001 - 输出脱敏诊断
            check.update(
                status="failed",
                error=safe_error(exc, settings.values["OPENAI_API_KEY"]),
            )
        finally:
            check["elapsed_seconds"] = round(time.monotonic() - started, 3)
            print(
                "compression/structured_summary: "
                f"{check['status']} ({check['elapsed_seconds']}s)",
                flush=True,
            )
        result["status"] = check["status"]
    finally:
        client.event_hooks["request"].remove(on_request)
        client.event_hooks["response"].remove(on_response)
        await model.client.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--role", choices=("all", "leader", "worker"), default="all")
    args = parser.parse_args(argv)
    settings = load_settings(args.env_file)
    settings = replace(settings, client=settings.client | {"max_retries": 0})
    directory = args.output_dir or settings.output / "preflight" / (
        datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex[:8]
    )

    async def run():
        results = {"html_runtime": probe_html_runtime(settings)}
        atomic_json(directory / "model_preflight.json", results)
        for role in ("leader", "worker") if args.role == "all" else (args.role,):
            results[role] = await probe_role(settings, role)
            atomic_json(directory / "model_preflight.json", results)
        results["compression"] = await probe_compression(settings)
        atomic_json(directory / "model_preflight.json", results)
        return results

    result = asyncio.run(run())
    print(directory / "model_preflight.json")
    if any(r["status"] != "passed" for r in result.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
