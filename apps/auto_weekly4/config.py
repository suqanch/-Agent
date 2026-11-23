"""统一配置读取、类型转换和校验。参数值来自 .env，不在代码中维护副本。"""

import ast
import math
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from dotenv import dotenv_values

from agentscope.agent import ContextConfig, InjectionConfig, ModelConfig, ReActConfig
from agentscope.permission import PermissionMode

ROOT = Path(__file__).resolve().parents[2]
SCOPE_KEYS = (
    "AUTO_WEEKLY2_ACCOUNT_ID",
    "AUTO_WEEKLY2_START_DATE",
    "AUTO_WEEKLY2_END_DATE",
    "AUTO_WEEKLY2_TAG_ASR_SAMPLES",
)


def write_skill_scope(path, scope):
    """只覆盖四项取数范围，保留Skill内的话术配额、ASR上限和注释。"""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    for key, value in scope.items():
        line = f"{key} = {value!r}"
        text, count = re.subn(rf"^{key}[ \t]*=.*$", lambda _: line, text, flags=re.M)
        if not count:
            text = text.rstrip() + "\n" + line + "\n"
    path.write_text(text, encoding="utf-8")


def read_skill_scope(path):
    """恢复时只比对取数范围，材料配置可独立存在；不执行Python配置。"""
    scope = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in SCOPE_KEYS:
                    scope[target.id] = ast.literal_eval(node.value)
    return scope


def read_values(env_file):
    """系统环境变量可覆盖指定 .env；不在此写入或打印凭据。"""
    return {**dotenv_values(env_file), **os.environ}


def boolean(value):
    text = str(value).strip().lower()
    if text not in ("true", "false"):
        raise ValueError("布尔值必须为 true 或 false")
    return text == "true"


def option(values, name, cast=str):
    """所有 app4 参数都显式配置；漏写时指出具体键，不静默回退。"""
    key = "AUTO_WEEKLY4_" + name
    if key not in values or values[key] is None:
        raise ValueError(f"缺少配置 {key}")
    try:
        return cast(values[key])
    except (ValueError, TypeError) as exc:
        raise ValueError(f"配置 {key} 无效：{exc}") from exc


def positive(values, name, cast=float):
    value = option(values, name, cast)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"AUTO_WEEKLY4_{name} 必须为正数")
    return value


def local_path(value):
    path = Path(value).expanduser()
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


@dataclass(repr=False)
class Settings:
    values: dict
    scope: dict
    output: Path
    sqlite: Path
    skill_path: Path
    skill_name: str
    user_id: str
    agent_id: str
    session_id: str
    session_name_template: str
    no_ssh: bool
    permission: PermissionMode
    model: dict
    compression_model: dict
    model_parameters: dict
    message_format: str
    client: dict
    model_config: ModelConfig
    context_config: ContextConfig
    react_config: ReActConfig
    injection_config: InjectionConfig
    console: dict
    log_level: str
    log_file: str
    compression_log_enabled: bool
    compression_save_summary: bool
    compression_log_dir: str

    def public(self):
        """只展示应用配置，禁止打印 values 中的连接凭据。"""
        return {
            "scope": self.scope,
            "model": self.model,
            "compression_model": self.compression_model,
            "model_parameters": self.model_parameters,
            "message_format": self.message_format,
            "client": self.client,
            "output": str(self.output),
            "sqlite": str(self.sqlite),
            "skill_path": str(self.skill_path),
            "skill_name": self.skill_name,
            "user_id": self.user_id,
            "agent_id": self.agent_id,
            "session_id": self.session_id,
            "no_ssh": self.no_ssh,
            "permission": self.permission.value,
            "model_config": self.model_config.model_dump(mode="json"),
            "context_config": self.context_config.model_dump(mode="json"),
            "react_config": self.react_config.model_dump(mode="json"),
            "injection_config": self.injection_config.model_dump(mode="json"),
            "console": self.console,
            "logging": {
                "level": self.log_level,
                "file": self.log_file,
                "compression_enabled": self.compression_log_enabled,
                "save_summary": self.compression_save_summary,
                "summary_dir": self.compression_log_dir,
            },
        }


def load_settings(env_file=ROOT / ".env", no_ssh=None, *, require_model=True):
    values = read_values(env_file)
    scope = {}
    if require_model:
        for key in (*SCOPE_KEYS, "OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL"):
            if not values.get(key):
                raise ValueError(f"缺少配置 {key}")
        scope = {k: values[k] for k in SCOPE_KEYS}
        scope[SCOPE_KEYS[3]] = int(scope[SCOPE_KEYS[3]])
        if (
            date.fromisoformat(scope[SCOPE_KEYS[1]])
            >= date.fromisoformat(scope[SCOPE_KEYS[2]])
            or scope[SCOPE_KEYS[3]] <= 0
        ):
            raise ValueError("日期需左闭右开，抽样量必须为正整数")

    def get(name, cast=str):
        return option(values, name, cast)

    retries = get("MODEL_MAX_RETRIES", int)
    sdk_retries = get("SDK_MAX_RETRIES", int)
    if retries < 0 or sdk_retries < 0:
        raise ValueError("模型和 SDK 重试次数不能为负数")
    compression_name = get("COMPRESSION_MODEL").strip()
    compression_retries = get("COMPRESSION_MODEL_MAX_RETRIES", int)
    if not compression_name or compression_retries < 0:
        raise ValueError("压缩模型名称不能为空，重试次数不能为负数")
    verbosity = get("CONSOLE_VERBOSITY")
    if verbosity not in ("quiet", "default", "debug"):
        raise ValueError("CONSOLE_VERBOSITY 必须为 quiet/default/debug")
    lines = get("CONSOLE_MAX_TOOL_RESULT_LINES")
    lines = None if lines.lower() == "none" else int(lines)
    if lines is not None and lines <= 0:
        raise ValueError("CONSOLE_MAX_TOOL_RESULT_LINES 必须为正整数或 none")
    log_level = get("LOG_LEVEL").upper()
    if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ValueError("AUTO_WEEKLY4_LOG_LEVEL 无效")
    if not get("LOG_FILE").strip() or not get("COMPRESSION_LOG_DIR").strip():
        raise ValueError("日志文件和摘要目录不能为空")
    context_size = positive(values, "CONTEXT_TOKENS", int)
    message_format = get("MESSAGE_FORMAT")
    if message_format not in ("openai", "merge_user_turns"):
        raise ValueError(
            "AUTO_WEEKLY4_MESSAGE_FORMAT 必须为 openai 或 merge_user_turns"
        )
    return Settings(
        values=values,
        scope=scope,
        output=local_path(get("OUTPUT_DIR")),
        sqlite=local_path(get("SQLITE_PATH")),
        skill_path=local_path(get("SKILL_PATH")),
        skill_name=get("SKILL_NAME"),
        user_id=get("USER_ID"),
        agent_id=get("AGENT_ID"),
        session_id=get("SESSION_ID").strip(),
        session_name_template=get("SESSION_NAME_TEMPLATE"),
        no_ssh=get("NO_SSH", boolean) if no_ssh is None else no_ssh,
        permission=PermissionMode(get("PERMISSION_MODE")),
        model={
            "stream": get("MODEL_STREAM", boolean),
            "max_retries": retries,
            "retry_delay": positive(values, "MODEL_RETRY_SECONDS"),
            "context_size": context_size,
        },
        compression_model={
            "name": compression_name,
            "context_size": positive(values, "COMPRESSION_MODEL_CONTEXT_TOKENS", int),
            "timeout": positive(values, "COMPRESSION_MODEL_TIMEOUT"),
            "max_retries": compression_retries,
            "retry_delay": positive(values, "COMPRESSION_MODEL_RETRY_SECONDS"),
        },
        model_parameters={"parallel_tool_calls": get("PARALLEL_TOOL_CALLS", boolean)},
        message_format=message_format,
        client={
            "max_retries": sdk_retries,
            "timeout": positive(values, "MODEL_TIMEOUT"),
        },
        model_config=ModelConfig(max_retries=get("AGENT_MAX_RETRIES", int)),
        context_config=ContextConfig(
            trigger_ratio=get("CONTEXT_TRIGGER_RATIO", float),
            reserve_ratio=get("CONTEXT_RESERVE_RATIO", float),
            context_buffer_ratio=get("CONTEXT_BUFFER_RATIO", float),
            tool_result_limit=positive(values, "TOOL_RESULT_LIMIT", int),
            compression_tool_enabled=get("COMPRESSION_TOOL_ENABLED", boolean),
            compression_fallback_to_truncation=get(
                "COMPRESSION_FALLBACK_TO_TRUNCATION", boolean
            ),
        ),
        react_config=ReActConfig(
            max_iters=positive(values, "MAX_ITERS", int),
            structured_output_grace_iters=get("STRUCTURED_OUTPUT_GRACE_ITERS", int),
            stop_on_reject=get("STOP_ON_REJECT", boolean),
        ),
        injection_config=InjectionConfig(
            timezone=get("TIMEZONE"),
            template=(
                "<system-reminder>\n"
                "以下是本次运行状态更新，仅替换此前同名运行状态字段的值。\n"
                "未列出的信息继续有效。本次更新不撤销或替换用户任务、"
                "系统指令、历史事实、压缩摘要、已有工作进度或待办事项。\n"
                "继续周报任务时，企业账号、统计起止日期和抽样范围"
                "以原会话恢复的 scope.json 为准；"
                "不得根据当前时间重新选择报告周期。\n"
                "当前时间仅用于运行状态参考，已经按所列时区表示，"
                "不要再次换算到同一时区。\n"
                "{runtime_state}\n"
                "</system-reminder>"
            ),
        ),
        log_level=log_level,
        log_file=get("LOG_FILE"),
        compression_log_enabled=get("COMPRESSION_LOG_ENABLED", boolean),
        compression_save_summary=get("COMPRESSION_SAVE_SUMMARY", boolean),
        compression_log_dir=get("COMPRESSION_LOG_DIR"),
        console={
            "user_name": get("CONSOLE_USER_NAME"),
            "verbosity": verbosity,
            "max_tool_result_lines": lines,
        },
    )
