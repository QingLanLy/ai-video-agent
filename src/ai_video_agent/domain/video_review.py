from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


ReviewDecision = Literal["approve", "request_revision"]


class ReviewDecisionOption(BaseModel):
    """前端可以展示的一项审核决定。"""

    value: ReviewDecision
    label: str
    description: str


class ReviewDecisionResponse(BaseModel):
    """用户恢复视频审核中断时的稳定输入。"""

    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecision
    feedback: str | None = Field(default=None, max_length=2_000)

    @field_validator("feedback")
    @classmethod
    def normalize_feedback(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @model_validator(mode="after")
    def require_revision_feedback(self):
        if self.decision == "request_revision" and not self.feedback:
            raise ValueError("请求 Agent 修改时必须提供明确反馈")
        if self.decision != "request_revision" and self.feedback is not None:
            raise ValueError("只有 request_revision 可以携带 feedback")
        return self


class ReviewInterruptPayload(BaseModel):
    """工作流暂停时交给审核页面的全部上下文。"""

    kind: Literal["video_review"] = "video_review"
    version: Literal[1] = 1
    question: str
    report_path: str
    snapshot_paths: list[str] = Field(min_length=4, max_length=4)
    project_path: str
    review_count: int = Field(ge=0, le=1)
    max_revision_count: Literal[1] = 1
    options: list[ReviewDecisionOption] = Field(min_length=1, max_length=2)
    instruction: str
    response_schema: dict[str, object]
