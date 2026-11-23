"""通用序列化、JSON 文件写入及运行编号生成。"""

import json
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4


def serialize(value):
    """将日期和小数转换为 JSON 可保存的值。

    调用：所属实例或模块的主流程。
    输入：value 为待处理值。
    输出：日期字符串或浮点数；不支持的类型抛出 TypeError。
    """
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def write_json(path, value):
    """以 UTF-8 保存格式化 JSON。

    调用：data.snapshot、reporting.cli、reporting.results。
    输入：path 为配置或目标文件路径；value 为待处理值。
    输出：无；写入指定文件。
    """
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=serialize) + "\n",
        encoding="utf-8",
    )


def new_id():
    """生成含时间与随机标识的运行编号。

    调用：reporting.cli、reporting.weekly。
    输入：无。
    输出：唯一编号字符串。
    """
    return datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid4().hex
