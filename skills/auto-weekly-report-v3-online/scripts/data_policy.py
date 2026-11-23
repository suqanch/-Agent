"""Skill 的统计数值和 SQL 重试策略；仅使用标准库，不建立网络连接。"""

import asyncio
import errno
import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path

POLICY_PATH = Path(__file__).resolve().parents[1] / "runtime/resources/data_policy.json"


def load_policy(path=POLICY_PATH):
    """配置独立于 config.py，宿主写入报告范围时不会覆盖它。"""
    policy = json.loads(Path(path).read_text(encoding="utf-8"))
    retry = policy["retry"]
    if type(retry["max_retries"]) is not int or retry["max_retries"] < 0:
        raise ValueError("data_policy.retry.max_retries 必须为非负整数")
    delay = retry["delay_seconds"]
    if type(delay) not in (int, float) or not math.isfinite(delay) or delay <= 0:
        raise ValueError("data_policy.retry.delay_seconds 必须为有限正数")
    fields = policy["numeric_fields"]
    if not isinstance(fields, dict) or any(
        not isinstance(mapping, dict)
        or any(kind not in ("integer", "number") for kind in mapping.values())
        for mapping in fields.values()
    ):
        raise ValueError(
            "data_policy.numeric_fields 必须逐查询声明 integer/number 字段"
        )
    return policy


def number(value, kind, query, row_index, field):
    """只转换声明过的指标；缺失不补零，非法原值不写入异常日志。"""
    if value is None:
        return None
    location = f"统计数值无效：query={query} row={row_index + 1} field={field}"
    try:
        if type(value) not in (str, int, float):
            raise ValueError(location)
        decimal = Decimal(str(value).strip())
        if not decimal.is_finite() or decimal < 0:
            raise ValueError(location)
        # 后续图表会使用浮点计算；拒绝超出有限 JSON 数值运算范围的输入。
        if not math.isfinite(float(decimal)):
            raise ValueError(location)
        integral = decimal == decimal.to_integral_value()
        if kind == "integer" and not integral:
            raise ValueError(location)
        result = int(decimal) if integral else float(decimal)
        if isinstance(result, float) and not math.isfinite(result):
            raise ValueError(location)
        return result
    except (InvalidOperation, OverflowError) as exc:
        raise ValueError(location) from exc


def normalize_statistics(raw):
    """返回供正文及图表共用的新行，不修改 SQL 原件或传入的数据。"""
    fields = load_policy()["numeric_fields"]
    return {
        query: [
            {
                field: number(value, fields[query][field], query, index, field)
                if field in fields.get(query, {})
                else value
                for field, value in row.items()
            }
            for index, row in enumerate(rows)
        ]
        for query, rows in raw.items()
    }


def is_transient(exc):
    """先识别数据库错误码，再判断明确的网络错误，避免误重试权限错误。"""
    mysql_error = any(cls.__module__ == "pymysql.err" for cls in type(exc).__mro__)
    if mysql_error:
        code = exc.args[0] if exc.args else None
        if code in (2006, 2013, 2055):  # 连接已关闭、查询中断连、扩展断连。
            return True
        if code in (2002, 2003):
            # PyMySQL 将底层 socket 异常保存在 original_exception。
            cause = (
                getattr(exc, "original_exception", None)
                or exc.__cause__
                or exc.__context__
            )
            return (
                cause is not None
                and not any(
                    cls.__module__ == "pymysql.err" for cls in type(cause).__mro__
                )
                and is_transient(cause)
            )
        return False
    if isinstance(exc, TimeoutError):  # 包括宿主明确的隧道启动超时。
        return True
    return isinstance(exc, OSError) and exc.errno in {
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.ECONNABORTED,
        errno.ENETUNREACH,
        errno.EHOSTUNREACH,
        errno.ETIMEDOUT,
        errno.EPIPE,
    }


async def export(query, execute, emit):
    """execute(action, query=...) 由宿主提供；emit(event) 必须由宿主脱敏。"""
    policy = load_policy()["retry"]
    max_attempts = policy["max_retries"] + 1
    for attempt in range(1, max_attempts + 1):
        try:
            result = await execute("export", query=query)
        except Exception as exc:
            # CancelledError 不属于 Exception；取消导出和等待均直接交还宿主。
            retry = attempt < max_attempts and is_transient(exc)
            emit(
                {
                    "event": "sql_export_retry" if retry else "sql_export_failed",
                    "query": query,
                    "attempt": attempt,
                    "max_attempts": max_attempts,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                    "delay_seconds": policy["delay_seconds"] if retry else 0,
                }
            )
            if not retry:
                raise
            await asyncio.sleep(policy["delay_seconds"])
        else:
            emit(
                {
                    "event": "sql_export_succeeded",
                    "query": query,
                    "attempt": attempt,
                    "max_attempts": max_attempts,
                    "reused": bool(result.get("reused")),
                }
            )
            return result
