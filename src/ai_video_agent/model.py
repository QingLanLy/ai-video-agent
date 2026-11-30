from ai_video_agent.config import load_model_settings
from langchain.chat_models import init_chat_model

def create_model():
    """
    创建并返回一个 OpenAI 兼容模型实例。
    该函数会从环境变量中加载模型配置，并使用这些配置创建模型实例。
    如果配置不完整或格式错误，会抛出 RuntimeError 异常。
    """
    settings = load_model_settings()
    model_options = {
        "api_key": settings.api_key,
        "model": settings.model,
        "model_provider": "openai",
        # 使用 Responses 接口支持推理模型的工具调用。
        "use_responses_api": True,
    }
    if settings.base_url:
        model_options["base_url"] = settings.base_url

    return init_chat_model(**model_options)
