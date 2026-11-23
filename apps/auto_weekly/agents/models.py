"""模型结构化输出类型及字段约束。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    """StrictModel：模型结构化输出的数据约束。"""

    model_config = ConfigDict(extra="forbid", strict=True)


class Quote(StrictModel):
    """Quote：模型结构化输出的数据约束。"""

    segment_id: str
    quote: str = Field(min_length=1)


class LabelReview(StrictModel):
    """LabelReview：模型结构化输出的数据约束。"""

    tag_id: str
    verdict: Literal["支持", "冲突", "证据不足"]
    explanation: str = Field(min_length=1)
    evidence: list[Quote]


class Discovery(StrictModel):
    """Discovery：模型结构化输出的数据约束。"""

    description: str = Field(min_length=1)
    evidence: list[Quote] = Field(min_length=1)


DIMENSIONS = (
    "意向与线索质量",
    "客户需求与市场信号",
    "客户异议与阻碍",
    "预约与跟进推进",
    "话术动作与客户回应",
    "表达风险与信任边界",
    "新线索与待验证假设",
)
DIMENSION_STATUSES = ("有观察", "本段未观察到", "证据不足")


class DimensionReview(StrictModel):
    """逐通业务观察；维度集合由程序进一步检查。"""

    dimension: str
    status: Literal["有观察", "本段未观察到", "证据不足"]
    description: str = Field(min_length=1)
    evidence: list[Quote]


class AsrReview(StrictModel):
    """AsrReview：模型结构化输出的数据约束。"""

    labels: list[LabelReview]
    discoveries: list[Discovery]
    dimension_reviews: list[DimensionReview]


class Statement(StrictModel):
    """Statement：模型结构化输出的数据约束。"""

    text: str = Field(min_length=1)
    evidence_refs: list[str] = Field(min_length=1)


class Finding(Statement):
    """可选章节分类，兼容旧版未分类发现。"""

    section: (
        Literal[
            "lead_quality",
            "appointment",
            "customer_needs",
            "speech",
            "growth",
            "team",
            "exploration",
        ]
        | None
    ) = None


class ReportAnalysis(StrictModel):
    """ReportAnalysis：模型结构化输出的数据约束。"""

    overview: list[Statement] = Field(min_length=1)
    findings: list[Finding]
    recommendations: list[Statement]
    limitations: list[str]


class AsrBatch(StrictModel):
    # Validate each call separately so one malformed result cannot erase its peers.
    """AsrBatch：模型结构化输出的数据约束。"""

    reviews: list[dict]
