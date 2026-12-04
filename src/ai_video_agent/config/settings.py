from pathlib import Path

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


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


class AgentServerSettings(BaseSettings):
    """外部客户端连接 Agent Server 所需的最小配置。"""

    url: str = Field(default="http://localhost:2024", min_length=1)
    graph_id: str = Field(default="video_workflow", min_length=1)
    timeout_seconds: int = Field(default=1800, ge=1, le=7200)

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="AGENT_SERVER_",
        extra="ignore",
        str_strip_whitespace=True,
    )


class DashScopeSettings(BaseSettings):
    """阿里云百炼 Qwen-Audio-TTS 连接配置。

    模型、音色和音频参数是课程固定协议，不开放为环境变量。
    """

    api_key: str = Field(min_length=1, repr=False)
    workspace_id: str = Field(
        min_length=1,
        pattern=r"^[A-Za-z0-9-]+$",
    )
    request_timeout_seconds: int = Field(default=180, ge=1, le=600)
    download_timeout_seconds: int = Field(default=120, ge=1, le=600)

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="DASHSCOPE_",
        extra="ignore",
        str_strip_whitespace=True,
    )


class SandboxSettings(BaseSettings):
    """OpenSandbox SDK 的连接、资源和生命周期配置。"""

    domain: str = Field(default="localhost:8080", min_length=1)
    api_key: str = Field(default="course-local-key", min_length=1, repr=False)
    protocol: str = Field(default="http", pattern=r"^https?$")
    image: str = Field(default="ai-video-hyperframes:1.0.0", min_length=1)
    use_server_proxy: bool = True
    cpu: str = Field(default="2", min_length=1)
    memory: str = Field(default="4Gi", min_length=1)
    request_timeout_seconds: int = Field(default=30, ge=1, le=300)
    ready_timeout_seconds: int = Field(default=120, ge=1, le=600)
    lifetime_seconds: int = Field(default=900, ge=10, le=3600)
    command_timeout_seconds: int = Field(default=60, ge=1, le=300)
    snapshot_timeout_seconds: int = Field(default=180, ge=1, le=600)
    render_timeout_seconds: int = Field(default=600, ge=1, le=1800)
    
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        env_prefix="SANDBOX_",
        extra="ignore",
        str_strip_whitespace=True,
    )


def load_dashscope_settings() -> DashScopeSettings:
    """加载配音服务配置，并给出可操作的缺失字段提示。"""

    try:
        return DashScopeSettings()
    except ValidationError as error:
        variable_names = {
            f"DASHSCOPE_{str(item['loc'][0]).upper()}"
            for item in error.errors()
            if item["loc"]
        }
        raise RuntimeError(
            "配音服务配置不完整或格式错误，请检查：" + "、".join(sorted(variable_names))
        ) from error


def load_agent_server_settings() -> AgentServerSettings:
    """加载 Agent Server 连接配置。"""

    try:
        return AgentServerSettings()
    except ValidationError as error:
        variable_names = {
            f"AGENT_SERVER_{str(item['loc'][0]).upper()}"
            for item in error.errors()
            if item["loc"]
        }
        raise RuntimeError(
            "Agent Server 客户端配置错误，请检查：" + "、".join(sorted(variable_names))
        ) from error


def load_sandbox_settings() -> SandboxSettings:
    """加载沙箱配置，并把字段错误转换为可操作的提示。"""

    try:
        return SandboxSettings()
    except ValidationError as error:
        variable_names = {
            f"SANDBOX_{str(item['loc'][0]).upper()}"
            for item in error.errors()
            if item["loc"]
        }
        raise RuntimeError(
            "沙箱配置不完整或格式错误，请检查：" + "、".join(sorted(variable_names))
        ) from error
