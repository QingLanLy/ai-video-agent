"""口播稿候选结果与用户确认协议。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


MIN_SCRIPT_CHARACTERS = 180
MAX_SCRIPT_CHARACTERS = 360


def count_script_characters(value: str) -> int:
    """按 Unicode 字符计数，与前端 Array.from(...).length 保持一致。"""

    return len(value.strip())


def _strip_script(value: object) -> object:
    if not isinstance(value, str):
        return value
    value = value.strip()
    if not value:
        raise ValueError("口播稿不能只有空白字符")
    return value


class ScriptDraft(BaseModel):
    """口播稿整理 Agent 的结构化输出。"""

    model_config = ConfigDict(extra="forbid")

    script: str = Field(
        min_length=MIN_SCRIPT_CHARACTERS,
        max_length=MAX_SCRIPT_CHARACTERS,
        description=(
            "从原始内容中整理出的中文短视频口播稿；"
            "只保留一条主线，不增加原文没有的事实"
        ),
    )

    _normalize_script = field_validator("script", mode="before")(_strip_script)


class ScriptConfirmationResponse(BaseModel):
    """用户确认或修改候选稿后的恢复载荷。"""

    model_config = ConfigDict(extra="forbid")

    script: str = Field(
        min_length=MIN_SCRIPT_CHARACTERS,
        max_length=MAX_SCRIPT_CHARACTERS,
        description="用户确认的最终中文口播稿",
    )

    _normalize_script = field_validator("script", mode="before")(_strip_script)


class ScriptConfirmationInterruptPayload(BaseModel):
    """前端展示口播稿确认界面所需的稳定协议。"""

    kind: Literal["script_confirmation"] = "script_confirmation"
    version: Literal[1] = 1
    question: str
    draft_script: str
    character_count: int = Field(ge=MIN_SCRIPT_CHARACTERS, le=MAX_SCRIPT_CHARACTERS)
    min_characters: Literal[180] = MIN_SCRIPT_CHARACTERS
    max_characters: Literal[360] = MAX_SCRIPT_CHARACTERS
    instruction: str
    response_schema: dict[str, object]
