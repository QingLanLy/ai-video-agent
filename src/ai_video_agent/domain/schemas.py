from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Literal

class CourseReview(BaseModel):
    summary:str = Field(description="课程项目概括")
    keyword:str = Field(description="统计的关键词")
    keyword_count:int = Field(ge=0, description="关键词出现次数")


class SourceInput(BaseModel):
    """所有视频请求共享的原始内容输入。"""

    source_text: str = Field(
        min_length=1,
        max_length=20_000,
        description="等待口播稿整理 Agent 处理的原始中文内容",
    )

    @field_validator("source_text")
    @classmethod
    def strip_and_reject_blank(cls, value: str) -> str:
        """去除字符串首尾空白并拒绝空字符串"""
        value = value.strip()
        if not value:
            raise ValueError("原始内容不能只有空白字符")
        return value


class VideoRequest(SourceInput):
    """已经完成设计选择后的业务请求。"""

    design_source: Literal["default", "custom"] = Field(
        default="default",
        description="视频设计来源，'default'表示使用默认设计，'custom'表示使用自定义设计"
    )


class VideoWorkflowInput(SourceInput):
    """首次run的公开输入。设计来源由 interrupt中断 后的答案决定。"""
    model_config = ConfigDict(extra="forbid")


class DesignChoiceOption(BaseModel):
    """前端/客户端 可以展示的设计选择。"""
    value: Literal["default", "custom"]
    label: str
    description: str

class DesignInterruptPayload(BaseModel):
    """工作流暂停时交给客户端的Payload。"""
    kind: Literal["design_choice"] = "design_choice"
    version: Literal[1] = 1
    question: str
    options: list[DesignChoiceOption] = Field(min_length=2, max_length=2)
    instruction: str
    response_schema: dict[str, object]

class VideoScene(BaseModel):
    scene_id:str = Field(
        pattern=r"^scene-\d{2}$",
        description="从scene-01开始编号。"
    )
    narration: str = Field(
        min_length=1,
        description="这一幕所对应的原始口播稿内容，不要增加新事实。"
    )
    visual_intent: str = Field(
        min_length=1,
        description="这一幕希望画面表达的核心意思"
    )
    text_elements: list[str] = Field(
        min_length=1,
        max_length=4,
        description="画面中出现的简短文字。"
    )
    animation: str = Field(
        min_length=1,
        description="简单可实现的动画。"
    )
    duration_seconds: int = Field(
        ge=2,
        le=20,
        description="这一幕的预计时长，单位为秒。"
    )

class VideoSpec(BaseModel):
    title: str = Field(min_length=1, max_length=30)
    aspect_ratio:Literal["9:16"] = "9:16"
    fps:Literal[30] = 30
    scenes: list[VideoScene] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def validate_scene_id(self):
        expected_ids = [
            f"scene-{index:02d}" for index in range(1,len(self.scenes) + 1)
        ]

        actual_ids = [scene.scene_id for scene in self.scenes]

        if actual_ids != expected_ids:
            raise ValueError("scene_id 必须从 scene-01 开始编号")
        return self
    
    @property
    def estimated_duration_seconds(self) -> int:
        return sum(scene.duration_seconds for scene in self.scenes)
