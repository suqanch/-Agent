"""报告模型客户端；新流程无前置 ASR Agent，旧角色仅在兼容模式按需创建。"""

import json
import math
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from dotenv import dotenv_values
from pydantic import BaseModel

from apps.auto_weekly.agents.models import ReportAnalysis
from apps.auto_weekly.common.paths import PROJECT_ROOT as ROOT
from apps.auto_weekly.common.paths import RESOURCE_ROOT


@dataclass(frozen=True)
class PreparedReportRequest:
    """已完成业务输入处理的请求；调用层只负责发送及逐轮硬预算检查。"""

    kind: str
    prompt: str
    payload: dict[str, Any]
    schema: type[BaseModel]
    provided_refs: frozenset[str]
    token_budget: dict[str, Any]


def load_prompt(kind):
    """装配角色提示词。调用：AnalysisClient；输入：角色；输出：展开格式引用的提示词。"""
    prompt_dir = RESOURCE_ROOT / "prompts"
    prompt = (prompt_dir / (kind + ".txt")).read_text(encoding="utf-8")
    if kind == "report":
        marker = "{{REPORT_FORMAT}}"
        if prompt.count(marker) != 1:
            raise ValueError("报告提示词必须引用一次 REPORT_FORMAT")
        style = (prompt_dir / "report_format.txt").read_text(encoding="utf-8")
        prompt = prompt.replace(marker, style)
        examples = (prompt_dir / "report_fewshot.txt").read_text(encoding="utf-8")
        prompt += "\n\n" + examples
    return prompt


def load_model_config(path=ROOT / ".env"):
    # Deliberately select only model settings, never database/SSH credentials.
    """读取并校验模型专用配置。

    调用：agents.client。
    输入：path 为配置或目标文件路径。
    输出：模型名、地址、密钥、超时及重试次数字典。
    """
    values = dotenv_values(path, interpolate=False)
    config = {
        "model": values.get("OPENAI_MODEL") or "Qwen3-235B-A22B-Private",
        "base_url": values.get("OPENAI_BASE_URL")
        or "https://openai.uniin.cn/openapi/v2",
        "api_key": values.get("OPENAI_API_KEY"),
    }
    try:
        config["timeout"] = float(values.get("OPENAI_TIMEOUT") or "600")
        config["max_retries"] = int(values.get("OPENAI_MAX_RETRIES") or "2")
    except (TypeError, ValueError):
        raise ValueError("模型超时或重试配置无效") from None
    if (
        not config["api_key"]
        or not math.isfinite(config["timeout"])
        or config["timeout"] <= 0
        or config["max_retries"] < 0
    ):
        raise ValueError("模型密钥、超时或重试配置无效")
    stream = str(values.get("OPENAI_STREAM") or "true").lower()
    if stream not in ("true", "false"):
        raise ValueError("OPENAI_STREAM 必须是 true 或 false")
    config["stream"] = stream == "true"
    return config


class AnalysisClient:
    """共享聊天客户端，管理章节/修复角色；旧 ASR 角色仅在首次调用时创建。"""

    def __init__(self, env_file):
        """初始化实例并保存配置、运行状态及依赖。

        调用：实例创建时调用。
        输入：env_file 为模型或数据库配置文件路径。
        输出：无；创建报告与修复角色，旧 ASR 角色按需创建。
        """
        from agentscope.credential import OpenAICredential
        from agentscope.model import OpenAIChatModel

        config = load_model_config(env_file)
        from .input_budget import InputBudget

        self.input_budget = InputBudget(dotenv_values(env_file, interpolate=False))
        self.last_budget = {}
        self.model = OpenAIChatModel(
            credential=OpenAICredential(
                api_key=config["api_key"], base_url=config["base_url"]
            ),
            model=config["model"],
            stream=config["stream"],
            max_retries=config["max_retries"],
            client_kwargs={"timeout": config["timeout"], "max_retries": 0},
        )

        from agentscope.agent import Agent, InjectionConfig, ReActConfig

        self.log_emit = None
        self.log_path = None
        self.log_secrets = (str(config["api_key"]),)
        self.log_call = 0
        self.last_asr_output = None
        self.last_report_output = None
        self.agents = {
            kind: Agent(
                name="ASR分析" if kind == "asr" else "报告分析",
                model=self.model,
                system_prompt=load_prompt(kind),
                react_config=ReActConfig(max_iters=2, structured_output_grace_iters=1),
                injection_config=InjectionConfig(inject_runtime_state=False),
            )
            for kind in ("report", "report_repair")
        }

    def configure_logging(self, log, directory):
        """绑定本次运行的终端、run.log 和完整 ReAct 事件文件。"""
        self.log_emit = log.emit
        self.log_path = directory / "react.jsonl"

    async def configure_tools(self, tools):
        """将受控只读查询工具注册到报告智能体。

        调用：reporting.weekly。
        输入：tools 为范围内只读查询工具实例。
        输出：无；更新报告 Agent 的工具与迭代配置。
        """
        from agentscope.agent import ReActConfig
        from agentscope.permission import PermissionBehavior, PermissionDecision
        from agentscope.tool import FunctionTool

        agent = self.agents["report"]
        agent.react_config = ReActConfig(max_iters=10, structured_output_grace_iters=2)
        for function in (tools.describe_analysis_schema, tools.query_analysis):
            await agent.toolkit.add_tool(
                FunctionTool(
                    function,
                    is_read_only=True,
                    is_concurrency_safe=False,
                    permission=PermissionDecision(
                        behavior=PermissionBehavior.ALLOW,
                        message="本次范围内受控只读查询",
                    ),
                )
            )

    async def configure_evidence_tools(self, store):
        """报告生成和修复共享本次运行只读证据工具。"""
        from agentscope.agent import ReActConfig
        from agentscope.permission import PermissionBehavior, PermissionDecision
        from agentscope.tool import FunctionTool

        for kind in ("report", "report_repair"):
            agent = self.agents[kind]
            agent.react_config = ReActConfig(
                max_iters=6, structured_output_grace_iters=2
            )
            functions = [store.search_evidence, store.get_evidence]
            if getattr(store, "conversations", None) is not None:
                functions.extend(
                    [
                        store.conversations.search_conversations,
                        store.conversations.get_conversation,
                    ]
                )
            for function in functions:
                await agent.toolkit.add_tool(
                    FunctionTool(
                        function,
                        is_read_only=True,
                        is_concurrency_safe=False,
                        permission=PermissionDecision(
                            behavior=PermissionBehavior.ALLOW,
                            message="本次报告只读取证",
                        ),
                    )
                )

    def report_prompt(self, kind, payload):
        """公共证据规则与独立章节任务装配，兼容旧调用。"""
        section = payload.get("section")
        if not section:
            return load_prompt(kind)
        directory = RESOURCE_ROOT / "prompts"
        common = (directory / "report_common.txt").read_text(encoding="utf-8")
        specific = (directory / "sections" / (section + ".txt")).read_text(
            encoding="utf-8"
        )
        if kind == "report_repair":
            specific += (
                "\n输出 ReportPatch，仅替换 targets 指定项，保持原稿摘要及非目标内容。"
            )
        return common + "\n" + specific

    def prepare_report_request(self, kind, payload, schema):
        """装配 prompt、裁剪输入并预检查；返回新请求，不改调用方输入。"""
        fitted = self.prepare_report_input(kind, payload, schema)
        return PreparedReportRequest(
            kind=kind,
            prompt=self.report_prompt(kind, fitted),
            payload=deepcopy(fitted),
            schema=schema,
            provided_refs=frozenset(
                fitted.get("evidence", fitted.get("evidence_refs", []))
            ),
            token_budget=deepcopy(self.last_budget),
        )

    async def analyze_request(self, request: PreparedReportRequest):
        """发送已准备请求，不再装配 prompt 或修改 payload。"""
        return await self._analyze(
            request.kind, request.payload, request.schema, prompt=request.prompt
        )

    async def analyze(self, kind, payload, schema):
        """兼容原调用入口，ASR 路径保持不变。"""
        prompt = self.report_prompt(kind, payload) if kind != "asr" else None
        return await self._analyze(kind, payload, schema, prompt=prompt)

    async def _analyze(self, kind, payload, schema, *, prompt=None):
        """调用指定角色智能体并校验结构化输出。

        调用：reporting.weekly。
        输入：kind 为asr 或 report 角色；payload 为提供给智能体的业务数据；schema 为结构化输出校验类型。
        输出：符合 schema 的字典；调用前清空该角色历史上下文。
        """
        from agentscope.message import UserMsg

        if kind != "asr":
            self.last_report_output = None
        else:
            self.last_asr_output = None
        if kind == "asr" and kind not in self.agents:
            from agentscope.agent import Agent, InjectionConfig, ReActConfig

            self.agents[kind] = Agent(
                name="ASR分析（旧流程）",
                model=self.model,
                system_prompt=load_prompt(kind),
                react_config=ReActConfig(max_iters=2, structured_output_grace_iters=1),
                injection_config=InjectionConfig(inject_runtime_state=False),
            )
        agent = self.agents[kind]
        if kind != "asr":
            assert prompt is not None
            agent._system_prompt = prompt
        agent.state.context.clear()
        agent.state.summary = ""
        original_call = self.model._call_api
        budget_failure = None

        async def guarded_call(
            model_name, messages, tools=None, tool_choice=None, **kwargs
        ):
            nonlocal budget_failure
            formatted = await self.model.formatter.format(messages)
            formatted_tools, _ = self.model._format_tools(tools, tool_choice)
            try:
                self.last_budget = self.input_budget.check(
                    dict(messages=formatted, tools=formatted_tools, parameters=kwargs)
                )
            except RuntimeError as exc:
                self.last_budget = dict(self.input_budget.last)
                budget_failure = exc
                raise
            kwargs["max_completion_tokens"] = self.input_budget.reserve
            return await original_call(
                model_name=model_name,
                messages=messages,
                tools=tools,
                tool_choice=tool_choice,
                **kwargs,
            )

        if kind != "asr":
            self.model._call_api = guarded_call
        from agentscope.message import Msg
        from apps.auto_weekly.agents.react_log import ReactLog

        self.log_call += 1
        trace = ReactLog(
            kind, self.log_call, self.log_emit, self.log_path, self.log_secrets
        )
        if kind == "asr":
            trace.record("ASR抽样上下文", payload.get("request_context", {}))
        trace.record("调用开始", dict(stream=self.model.stream))
        reply = None
        status = "failed_or_cancelled"
        try:
            async for event in agent.reply_stream(
                UserMsg(name="user", content=json.dumps(payload, ensure_ascii=False)),
                structured_schema=schema,
                yield_final_msg=True,
            ):
                if isinstance(event, Msg):
                    reply = event
                else:
                    trace.event(event)
            if budget_failure is not None:
                raise budget_failure
            if reply is None:
                from apps.auto_weekly.common.errors import ModelOutputError

                raise ModelOutputError("missing_final_message")
            status = str(reply.finished_reason)
            trace.record(
                "模型结构化输出",
                dict(structured_output=reply.structured_output, finished_reason=status),
            )
        except BaseException as exc:
            from apps.auto_weekly.common.errors import model_error_details

            details = model_error_details(exc, self.log_secrets)
            if details:
                setattr(exc, "safe_model_error", details)
                trace.record("模型调用异常", details)
            raise
        finally:
            self.model._call_api = original_call
            trace.finish(status)
        if budget_failure is not None:
            raise budget_failure
        if kind != "asr":
            self.last_report_output = {
                "structured_output": reply.structured_output,
                "finished_reason": reply.finished_reason,
            }
        if kind == "asr":
            self.last_asr_output = dict(
                structured_output=reply.structured_output,
                finished_reason=reply.finished_reason,
            )
        if schema is ReportAnalysis:
            from apps.auto_weekly.reporting.report_output import report_output

            # 有结构化草稿即展示；未正常收尾也不丢弃已有正文。
            if reply.structured_output is not None:
                return report_output(reply.structured_output)
            text = reply.get_text_content()
            if text:
                return report_output(text)
        if reply.finished_reason != "completed" or reply.structured_output is None:
            from apps.auto_weekly.common.errors import ModelOutputError

            raise ModelOutputError(reply.finished_reason)
        return schema.model_validate(reply.structured_output).model_dump(
            exclude_none=True
        )

    def prepare_report_input(self, kind, payload, schema):
        try:
            fitted = self.input_budget.fit(
                payload, self.report_prompt(kind, payload), schema
            )
        finally:
            self.last_budget = dict(self.input_budget.last)
        self.last_budget["trimmed"] = fitted != payload
        return fitted

    async def close(self):
        """关闭当前实例持有的连接资源。

        调用：reporting.weekly.run_report 的清理阶段。
        输入：无。
        输出：无；关闭共享的模型 HTTP 客户端。
        """
        await self.model.client.close()
