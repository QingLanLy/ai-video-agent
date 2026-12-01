from pydantic import BaseModel, Field, field_validator
from typing import Literal

class CourseReview(BaseModel):
    summary:str = Field(description="课程项目概括")
    keyword:str = Field(description="统计的关键词")
    keyword_count:int = Field(ge=0, description="关键词出现次数")

class VideoRequest(BaseModel):
    """进入视频工作流前，用户必须提供最小输入。"""
    script: str = Field(
        min_length=1, 
        max_length=20_000,
        description="视频脚本内容"
    )

    design_source: Literal["default", "custom"] = Field(
        default="default",
        description="视频设计来源，'default'表示使用默认设计，'custom'表示使用自定义设计"
    )

    @field_validator("script")
    @classmethod
    def strip_and_reject_blank(cls, value: str) -> str:
        """去除字符串首尾空白并拒绝空字符串"""
        value = value.strip()
        if not value:
            raise ValueError("口播稿不能只有空白字符")
        return value