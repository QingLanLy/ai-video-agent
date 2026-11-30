from pathlib import Path

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class OpenAISettings(BaseSettings):
    api_key: str = Field(min_length=1, repr=False)
    model: str = Field(min_length=1, validation_alias="OPENAI_DEFAULT_MODEL")
    base_url: str | None = None

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="OPENAI_",
        populate_by_name=True,
        extra="ignore",
        str_strip_whitespace=True,
    )


def load_model_settings() -> OpenAISettings:
    try:
        return OpenAISettings()
    except ValidationError as error:
        field_variables = {
            "api_key": "OPENAI_API_KEY",
            "model": "OPENAI_DEFAULT_MODEL",
            "base_url": "OPENAI_BASE_URL",
        }
        variable_names = {
            field_variables.get(str(item["loc"][0]), str(item["loc"][0]).upper())
            for item in error.errors()
            if item["loc"]
        }
        variable_text = ", ".join(sorted(variable_names))
        raise RuntimeError(
            f"模型配置不完整或格式错误，请检查: {variable_text}. "
            f"请确保在 .env 文件中正确设置了这些环境变量，并且它们的值符合预期的格式。"
        ) from error
