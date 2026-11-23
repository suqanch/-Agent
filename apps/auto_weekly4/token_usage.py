"""每个工作区一份累计用量；只累计接口上报值，不使用上下文估算值。"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)


class TokenUsageCounter:
    """同一会话由入口的文件锁独占；同步更新期间没有 await，不会交错写入。"""

    def __init__(self, path):
        self.path = Path(path)
        self.totals = dict.fromkeys(
            (
                "recorded_calls",
                "input_tokens",
                "output_tokens",
                "total_tokens",
                "unknown_usage_calls",
            ),
            0,
        )
        if self.path.exists():
            # 文件损坏时明确报错，禁止悄悄从零计数、覆盖已有累计值。
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(saved, dict) or any(
                    type(saved.get(key)) is not int or saved[key] < 0
                    for key in self.totals
                ):
                    raise ValueError("累计字段必须为非负整数")
                if (
                    saved["total_tokens"]
                    != saved["input_tokens"] + saved["output_tokens"]
                ):
                    raise ValueError("累计总量与输入输出不一致")
                self.totals.update({key: saved[key] for key in self.totals})
            except (ValueError, TypeError) as exc:
                raise ValueError(f"Token 累计文件无效，未覆盖：{self.path}") from exc
        else:
            self._save()
        logger.info(
            "Token 累计已加载：输入=%d 输出=%d 总计=%d 未知用量请求=%d 文件=%s",
            self.totals["input_tokens"],
            self.totals["output_tokens"],
            self.totals["total_tokens"],
            self.totals["unknown_usage_calls"],
            self.path,
        )

    def _save(self):
        """先完整写入临时文件，再原子替换，避免中断后留下半份 JSON。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(self.totals, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def record(self, usage):
        """一次底层请求结算一次；缺失用量单独计数，缓存量不重复相加。"""
        if usage is None:
            self.totals["unknown_usage_calls"] += 1
            current = "本次用量未知"
        else:
            self.totals["recorded_calls"] += 1
            self.totals["input_tokens"] += usage.input_tokens
            self.totals["output_tokens"] += usage.output_tokens
            current = f"本次输入={usage.input_tokens} 输出={usage.output_tokens}"
        self.totals["total_tokens"] = (
            self.totals["input_tokens"] + self.totals["output_tokens"]
        )
        try:
            self._save()
        except OSError:
            # 保留内存累计，下次继续尝试落盘；日志写入失败不能触发 LLM 重试。
            logger.exception("Token 累计文件保存失败（内存累计保留）：%s", self.path)
        logger.info(
            "Token：%s；会话累计输入=%d 输出=%d 总计=%d 已记录请求=%d 未知用量请求=%d",
            current,
            self.totals["input_tokens"],
            self.totals["output_tokens"],
            self.totals["total_tokens"],
            self.totals["recorded_calls"],
            self.totals["unknown_usage_calls"],
        )
