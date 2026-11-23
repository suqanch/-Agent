"""从 .env 读取 app5 配置并构造运行参数。"""

import math
import os
from dataclasses import dataclass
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
SHARED_PREFIXES = ("MYSQL_", "SSH_")
SHARED_KEYS = {"OPENAI_API_KEY", "OPENAI_BASE_URL", *SCOPE_KEYS}


def read_values(env_file):
    """读取 app5 当前会使用的环境变量；系统环境覆盖 .env。"""
    merged = {**dotenv_values(env_file), **os.environ}
    return {
        key: value
        for key, value in merged.items()
        if key.startswith("AUTO_WEEKLY5_")
        or key.startswith(SHARED_PREFIXES)
        or key in SHARED_KEYS
    }


def boolean(value):
    """把 env 中的 true/false 文本转为布尔值。"""
    return str(value).strip().lower() == "true"


def option(values, name, cast=str):
    """Read one required app5 option without silently inventing defaults."""
    key = "AUTO_WEEKLY5_" + name
    if key not in values or values[key] is None:
        raise ValueError(f"缺少配置 {key}")
    try:
        return cast(values[key])
    except (TypeError, ValueError) as exc:
        raise ValueError(f"配置 {key} 无效：{exc}") from exc


def positive(values, name, cast=float):
    """Read one positive numeric app5 option."""
    value = option(values, name, cast)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"AUTO_WEEKLY5_{name} 必须为正数")
    return value


def local_path(value):
    """相对路径以仓库根目录为基准。"""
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
    leader_model: str
    worker_model: str
    leader_context_tokens: int
    worker_context_tokens: int
    worker_max_iters: int
    model: dict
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
    tracing_enabled: bool
    otel_endpoint: str

    def public(self):
        """返回可公开展示的配置，不包含连接凭据。"""
        return {
            "scope": self.scope,
            "leader_model": self.leader_model,
            "worker_model": self.worker_model,
            "leader_context_tokens": self.leader_context_tokens,
            "worker_context_tokens": self.worker_context_tokens,
            "worker_max_iters": self.worker_max_iters,
            "model": self.model,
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
            "tracing": {
                "enabled": self.tracing_enabled,
                "endpoint": self.otel_endpoint,
            },
        }


def load_settings(env_file=ROOT / ".env", no_ssh=None):
    """读取一次 env，直接构造 app5 的模型和运行参数。"""
    values = read_values(env_file)

    def get(name, cast=str):
        return cast(values["AUTO_WEEKLY5_" + name])

    scope = {key: values[key] for key in SCOPE_KEYS}
    scope[SCOPE_KEYS[3]] = int(scope[SCOPE_KEYS[3]])

    lines = get("CONSOLE_MAX_TOOL_RESULT_LINES")
    lines = None if lines.lower() == "none" else int(lines)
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
        leader_model=get("LEADER_MODEL"),
        worker_model=get("WORKER_MODEL"),
        leader_context_tokens=get("LEADER_CONTEXT_TOKENS", int),
        worker_context_tokens=get("WORKER_CONTEXT_TOKENS", int),
        worker_max_iters=get("WORKER_MAX_ITERS", int),
        model={
            "stream": get("MODEL_STREAM", boolean),
            "max_retries": get("MODEL_MAX_RETRIES", int),
            "retry_delay": get("MODEL_RETRY_SECONDS", float),
        },
        model_parameters={"parallel_tool_calls": get("PARALLEL_TOOL_CALLS", boolean)},
        message_format=get("MESSAGE_FORMAT"),
        client={
            "max_retries": get("SDK_MAX_RETRIES", int),
            "timeout": get("MODEL_TIMEOUT", float),
        },
        model_config=ModelConfig(max_retries=get("AGENT_MAX_RETRIES", int)),
        context_config=ContextConfig(
            trigger_ratio=get("CONTEXT_TRIGGER_RATIO", float),
            reserve_ratio=get("CONTEXT_RESERVE_RATIO", float),
            context_buffer_ratio=get("CONTEXT_BUFFER_RATIO", float),
            tool_result_limit=get("TOOL_RESULT_LIMIT", int),
            compression_tool_enabled=get("COMPRESSION_TOOL_ENABLED", boolean),
            compression_fallback_to_truncation=get(
                "COMPRESSION_FALLBACK_TO_TRUNCATION", boolean
            ),
        ),
        react_config=ReActConfig(
            max_iters=get("MAX_ITERS", int),
            structured_output_grace_iters=get("STRUCTURED_OUTPUT_GRACE_ITERS", int),
            stop_on_reject=get("STOP_ON_REJECT", boolean),
        ),
        injection_config=InjectionConfig(
            timezone=get("TIMEZONE"),
            task_tool_names=["TaskGet", "TaskList", "TaskUpdate"],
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
        console={
            "user_name": get("CONSOLE_USER_NAME"),
            "verbosity": get("CONSOLE_VERBOSITY"),
            "max_tool_result_lines": lines,
        },
        log_level=get("LOG_LEVEL").upper(),
        log_file=get("LOG_FILE"),
        compression_log_enabled=get("COMPRESSION_LOG_ENABLED", boolean),
        compression_save_summary=get("COMPRESSION_SAVE_SUMMARY", boolean),
        compression_log_dir=get("COMPRESSION_LOG_DIR"),
        tracing_enabled=get("TRACING_ENABLED", boolean),
        otel_endpoint=get("OTEL_ENDPOINT").strip(),
    )
