"""用本地 Qwen tokenizer 估算完整请求；不访问网络，不摘要关键证据。"""

import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path


class InputBudgetError(RuntimeError):
    """输入预算不足，不能通过重新生成绕过。"""


class InputBudget:
    def __init__(self, values):
        from tokenizers import Tokenizer

        path = Path(
            os.environ.get("REPORT_TOKENIZER_PATH")
            or values.get("REPORT_TOKENIZER_PATH")
            or "tmp/auto_weekly_tokenizer/tokenizer.json"
        )
        if not path.is_absolute():
            from apps.auto_weekly.common.paths import PROJECT_ROOT

            path = PROJECT_ROOT / path
        if not path.is_file():
            raise InputBudgetError(
                "缺少本地 tokenizer；先运行 scripts/auto_weekly/prepare_tokenizer.py"
            )
        self.tokenizer = Tokenizer.from_file(str(path))
        self.identity = dict(
            source="Qwen/Qwen3-235B-A22B",
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            estimated=True,
        )
        self.context = int(
            os.environ.get("REPORT_CONTEXT_TOKENS")
            or values.get("REPORT_CONTEXT_TOKENS")
            or 32768
        )
        self.reserve = int(
            os.environ.get("REPORT_OUTPUT_RESERVE_TOKENS")
            or values.get("REPORT_OUTPUT_RESERVE_TOKENS")
            or 4096
        )
        self.margin = int(
            os.environ.get("REPORT_TOKEN_MARGIN")
            or values.get("REPORT_TOKEN_MARGIN")
            or 2048
        )
        self.limit = self.context - self.reserve - self.margin
        if min(self.context, self.reserve, self.limit) <= 0 or self.margin < 0:
            raise InputBudgetError("报告 Token 预算配置无效")
        self.last = {}

    def count(self, value):
        return len(
            self.tokenizer.encode(
                json.dumps(value, ensure_ascii=False, default=str),
                add_special_tokens=False,
            ).ids
        )

    def check(self, value):
        count = self.count(value)
        self.last = dict(
            input_tokens=count,
            input_limit=self.limit,
            output_reserve=self.reserve,
            margin=self.margin,
            tokenizer=self.identity,
        )
        if count > self.limit:
            raise InputBudgetError("报告输入超过 Token 预算")
        return self.last

    def fit(self, payload, prompt, schema):
        """只裁剪修复背景和非必需证据；一次至少保留一个完整目标。"""
        payload = deepcopy(payload)

        def fits():
            if "evidence" in payload and "evidence_groups" in payload:
                payload["evidence_groups"] = {
                    group: [
                        entry
                        for entry in entries
                        if entry["ref"] in payload["evidence"]
                    ]
                    for group, entries in payload["evidence_groups"].items()
                }
            return (
                self.count(
                    dict(
                        prompt=prompt,
                        payload=payload,
                        schema=schema.model_json_schema(),
                    )
                )
                <= self.limit
            )

        if not fits() and "targets" in payload:
            payload["neighbors"] = []

            def required():
                refs = set()
                for t in payload["targets"]:
                    original = t["original"]
                    if isinstance(original, dict):
                        refs.update(original.get("evidence_refs", []))
                        from apps.auto_weekly.analysis.evidence import TOKEN

                        refs.update(TOKEN.findall(original.get("text", "")))
                return refs

            # 先移除非必需候选证据，保留确定性顺序。
            for ref in reversed(list(payload["evidence"])):
                if fits():
                    break
                if ref not in required():
                    del payload["evidence"][ref]
            while not fits() and len(payload["targets"]) > 1:
                payload["targets"].pop()
                needed = required()
                payload["evidence"] = {
                    k: v for k, v in payload["evidence"].items() if k in needed
                }
        if "evidence" in payload and "evidence_groups" in payload:
            payload["evidence_groups"] = {
                group: [
                    entry for entry in entries if entry["ref"] in payload["evidence"]
                ]
                for group, entries in payload["evidence_groups"].items()
            }
        self.check(
            dict(prompt=prompt, payload=payload, schema=schema.model_json_schema())
        )
        return payload
