"""汇总映射与紧凑统计，并原子保存统一分析结果。"""

import os

from apps.auto_weekly.common.files import write_json


def save_analysis(directory, value):
    """原子替换当前运行的结构化结果。

    调用：reporting.cli、reporting.weekly。
    输入：directory 为输出目录；value 为待处理值。
    输出：无；通过临时文件写入 analysis.json。
    """
    temporary = directory / ".analysis.tmp"
    write_json(temporary, value)
    os.replace(temporary, directory / "analysis.json")


def mapping_summary(mapping, digest):
    """整理已确认规则、待确认指标与配置摘要。

    调用：reporting.cli、reporting.weekly。
    输入：mapping 为业务精确值映射规则；digest 为映射文件内容摘要。
    输出：用于 analysis.json 的映射摘要字典。
    """
    if mapping["version"] == 2:
        return {
            "digest": digest,
            "version": 2,
            "scope": mapping["scope"],
            "features": mapping["features"],
            "ready_rules": {
                k: v for k, v in mapping["features"].items() if v["status"] == "ready"
            },
            "pending_features": sorted(
                k for k, v in mapping["features"].items() if v["status"] != "ready"
            ),
        }
    return {
        "digest": digest,
        "version": mapping["version"],
        "confirmed_rules": {
            k: v for k, v in mapping["features"].items() if v.get("confirmed") is True
        },
        "pending_features": sorted(
            k for k, v in mapping["features"].items() if v.get("confirmed") is not True
        ),
        "score_scale": mapping.get("score_scale"),
    }


def save_debug(directory, filename, value):
    """原子保存独立调试产物；调用：运行状态及报告尝试；保存失败向上传播。"""
    path = directory / filename
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name("." + path.name + ".tmp")
    write_json(temporary, value)
    os.replace(temporary, path)
