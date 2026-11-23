"""官方日志落盘与压缩观察；不改变压缩输入、算法或事件流。"""

import asyncio
import logging
import re
import time
from contextlib import contextmanager, suppress
from pathlib import Path

from agentscope import setup_logger
from agentscope.middleware import MiddlewareBase

logger = logging.getLogger(__name__)


def log_runtime_settings(settings, env_file, state, *, resuming):
    """打印已解析的有效值；只列出明确允许展示的参数，不读取凭据。"""
    parameters = {
        "OPENAI_MODEL": settings.values["OPENAI_MODEL"],
        **{
            f"COMPRESSION_{key.upper()}": value
            for key, value in settings.compression_model.items()
        },
        "AUTO_WEEKLY4_MESSAGE_FORMAT": settings.message_format,
        "AUTO_WEEKLY4_MODEL_MAX_RETRIES": settings.model["max_retries"],
        "AUTO_WEEKLY4_MODEL_RETRY_SECONDS": settings.model["retry_delay"],
        "AUTO_WEEKLY4_MODEL_TIMEOUT": settings.client["timeout"],
        "AUTO_WEEKLY4_CONTEXT_TOKENS": settings.model["context_size"],
        "AUTO_WEEKLY4_MAX_ITERS": settings.react_config.max_iters,
        "AUTO_WEEKLY4_SDK_MAX_RETRIES": settings.client["max_retries"],
        "AUTO_WEEKLY4_AGENT_MAX_RETRIES": settings.model_config.max_retries,
    }
    lines = []
    for key, value in parameters.items():
        text = f"{value:g}" if isinstance(value, float) else str(value)
        lines.append(f"{key}={text}")
    message = (
        f"{'恢复' if resuming else '新建'}会话：session={state.session_id}，"
        f"上下文消息数={len(state.context)}\n"
        f"配置文件：{Path(env_file).resolve()}（系统环境变量优先；重启生效）\n"
        "本次生效的 app4 参数（AUTO_WEEKLY3_* 不参与本应用配置）：\n"
        + "\n".join(lines)
        + f"\n临时错误最多尝试 {settings.model['max_retries'] + 1} 次"
        "（首次 + 重试；结构化输出兼容回退另计）。"
    )
    # 官方 handler 同时输出到终端和 run.log，并在每条日志后 flush。
    logger.info("%s", message)
    if not logger.isEnabledFor(logging.INFO):
        print(message, flush=True)


def workspace_path(directory, configured):
    """日志相对路径以本次工作区为基准；绝对路径保持不变。"""
    path = Path(configured).expanduser()
    return path if path.is_absolute() else Path(directory) / path


@contextmanager
def session_logging(settings, directory):
    """复用官方 setup_logger；应用日志共享 handler，退出关闭文件避免跨会话串写。"""
    official = logging.getLogger("as")
    application = logging.getLogger("apps.auto_weekly4")
    targets = (official, application)
    original = [(item.handlers[:], item.level, item.propagate) for item in targets]
    path = workspace_path(directory, settings.log_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    handlers = []
    try:
        setup_logger(level=settings.log_level, filepath=str(path))
        handlers = official.handlers[:]
        application.handlers = handlers[:]
        application.setLevel(settings.log_level)
        application.propagate = False
        logger.info("会话日志已开启：%s", path)
        yield path
    finally:
        for item, (saved_handlers, level, propagate) in zip(
            targets, original, strict=True
        ):
            item.handlers = saved_handlers
            item.setLevel(level)
            item.propagate = propagate
        for handler in handlers:
            handler.close()


def summary_text(summary):
    if isinstance(summary, str):
        return summary
    return "\n".join(
        getattr(block, "text", None) or block.model_dump_json() for block in summary
    )


class CompressionLoggingMiddleware(MiddlewareBase):
    """只观察压缩结果；常规检查只记 DEBUG，实际压缩、失败和中断记 INFO 以上。"""

    def __init__(self, directory, *, save_summary):
        self.directory = Path(directory)
        self.save_summary = save_summary

    async def _log_waiting(self, session_id, started):
        """仅报告仍在压缩；不推断模型服务端进度，不改变超时与重试。"""
        while True:
            await asyncio.sleep(10)
            logger.info(
                "压缩仍在处理：session=%s elapsed=%.1fs（包含模型调用及重试等待；Ctrl+C 可中断）",
                session_id,
                time.monotonic() - started,
            )

    def _save_summary(self, text):
        self.directory.mkdir(parents=True, exist_ok=True)
        numbers = [
            int(match[1])
            for path in self.directory.glob("*-summary.md")
            if (match := re.fullmatch(r"(\d+)-summary\.md", path.name))
        ]
        path = self.directory / f"{max(numbers, default=0) + 1:03d}-summary.md"
        temporary = path.with_suffix(".md.tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(path)
        return path

    async def on_compress_context(self, agent, input_kwargs, next_handler):
        started = time.monotonic()
        before_ids = tuple(message.id for message in agent.state.context)
        before_summary = summary_text(agent.state.summary)
        session_id = agent.state.session_id
        logger.debug("压缩检查：session=%s messages=%d", session_id, len(before_ids))
        waiting = asyncio.create_task(self._log_waiting(session_id, started))
        try:
            await next_handler(**input_kwargs)
        except asyncio.CancelledError:
            logger.warning(
                "压缩已中断 cancelled：session=%s elapsed=%.3fs",
                session_id,
                time.monotonic() - started,
            )
            raise
        except Exception:
            logger.exception(
                "压缩失败：session=%s elapsed=%.3fs",
                session_id,
                time.monotonic() - started,
            )
            raise
        finally:
            # 成功、失败、中断都结束提示任务，避免退出后继续刷屏。
            waiting.cancel()
            with suppress(asyncio.CancelledError):
                await waiting
        after_summary = summary_text(agent.state.summary)
        after_ids = tuple(message.id for message in agent.state.context)
        if before_ids == after_ids and before_summary == after_summary:
            logger.debug("压缩跳过（上下文未改变）：session=%s", session_id)
            return
        path = None
        if self.save_summary:
            try:
                path = self._save_summary(after_summary)
            except OSError:
                # 压缩已成功，诊断附件失败不能把它改报为压缩失败。
                logger.exception(
                    "压缩已完成，但摘要文件保存失败：session=%s", session_id
                )
        logger.info(
            "压缩成功：session=%s elapsed=%.3fs messages=%d->%d summary_chars=%d summary_path=%s",
            session_id,
            time.monotonic() - started,
            len(before_ids),
            len(after_ids),
            len(after_summary),
            path,
        )
