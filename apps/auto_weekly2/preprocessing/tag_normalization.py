"""第二章标签加工：只解析明确格式，不从标签文本推断业务结果或金额用途。"""

import re
from decimal import Decimal

NUMBER = r"[0-9]+(?:\.[0-9]+)?"


def number_value(text):
    """整数输出int，小数输出float，避免把150000.0与150000拆成两组。"""
    value = Decimal(text)
    return int(value) if value == value.to_integral_value() else float(value)


def parse_rating(text, labels, maximum, mode="等级"):
    """等级来自原标签，不按分数重新划线；若带分数，必须完整匹配且合法。"""
    pattern = rf"({'|'.join(labels)})(?:\(({NUMBER})\))?"
    match = re.fullmatch(pattern, text)
    if not match:
        raise ValueError("等级或评分格式无法识别")
    label, score = match.groups()
    if score is not None and not 0 <= Decimal(score) <= maximum:
        raise ValueError("评分越界")
    if mode == "分数":
        if score is None:
            raise ValueError("缺少数值评分")
        return number_value(score)
    return label


def employee_share(text):
    """读取任一顺序的员工/客户百分比，仅输出员工；两端都有时校验合计。"""
    pattern = rf"(员工|客户)(?:发言|沟通)?(?:占比)?(?:约占|约|占)?\s*({NUMBER})[%％]"
    matches = list(re.finditer(pattern, text))
    # 不能只匹配到一段就忽略其余未知文本或第三方占比。
    remainder = re.sub(pattern, "", text)
    if not matches or remainder.strip(" 、，,;；"):
        raise ValueError("占比格式无法识别")
    shares = {}
    for match in matches:
        role, value = match.groups()
        value = Decimal(value)
        if not 0 <= value <= 100:
            raise ValueError("占比越界")
        if role in shares and shares[role] != value:
            raise ValueError("同一角色占比冲突")
        shares[role] = value
    if len(shares) == 2 and abs(sum(shares.values()) - 100) > Decimal("0.1"):
        raise ValueError("双方占比合计不为100%")
    result = shares["员工"] if "员工" in shares else 100 - shares["客户"]
    return number_value(str(result))


def normalize_tag(name, value, score_mode="等级"):
    """返回规范后的标签名及值；异常明确抛出，由统计层记录，不当成零。"""
    text = str(value).strip().replace("（", "(").replace("）", ")")
    if name == "员工通话评分及分析依据":
        parsed = parse_rating(text, ["不合格", "一般", "较好", "优秀"], 100, score_mode)
        return ("员工通话评分" if score_mode == "分数" else "员工通话等级"), parsed
    if name == "沟通占比":
        return "员工沟通占比", employee_share(text)
    if name == "用户购买意向":
        return name, parse_rating(
            text, ["购买意向低", "购买意向中", "购买意向高"], 10
        ).removeprefix("购买意向")
    if name == "用户购买预算":
        # 当前数据为“区间名(具体值)”；不把区间端点或“以上”当成具体预算。
        # 分开匹配以防正则回溯将纯数字错误拆成前缀与尾数。
        if re.fullmatch(NUMBER, text):
            return name, number_value(text)
        match = re.fullmatch(rf"{NUMBER}(?:-{NUMBER}|以上|以下)?\(({NUMBER})\)", text)
        if not match:
            raise ValueError("预算格式无法识别或缺少明确数值")
        return name, number_value(match[1])
    return name, value
