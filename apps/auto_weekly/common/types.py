"""跨模块的数据结构与可替换客户端接口。"""

from typing import Any, Protocol, TypedDict


class Scope(TypedDict):
    """租户与统计时间边界。"""

    tenant_id: str
    start_inclusive: str
    end_exclusive: str
    timezone: str


class ErrorRecord(TypedDict):
    """可公开保存的固定错误字段。"""

    code: str
    stage: str
    message: str
    retryable: bool


class EvidenceEntry(TypedDict, total=False):
    """可引用数值及程序拥有的上下文。"""

    kind: str
    path: str
    value: float | int
    name: str
    unit: str | None
    context: dict[str, Any]


class QueryRecord(TypedDict, total=False):
    """受控查询的状态及完整结果。"""

    id: str
    status: str
    reason: str
    rows: list[dict[str, Any]]


class ModelClient(Protocol):
    """报告流程使用的模型客户端接口。"""

    async def configure_tools(self, tools: Any) -> None:
        """注册工具。调用：报告流程；输入：查询工具；输出：无。"""
        ...

    async def analyze(self, kind: str, payload: dict, schema: Any) -> dict:
        """调用角色。调用：报告及核对；输入：角色、数据和结构；输出：校验后的字典。"""
        ...

    async def close(self) -> None:
        """释放客户端。调用：清理阶段；输入：无；输出：无。"""
        ...


class DataSource(Protocol):
    """数据加载与资源清理接口。"""

    def load(self) -> tuple[dict, dict, list]:
        """加载数据。调用：数据库工作线程；输入：无；输出：清单、数据和问题。"""
        ...

    def close(self) -> None:
        """关闭数据源。调用：数据库工作线程；输入：无；输出：无。"""
        ...
