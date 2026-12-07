"""把用户原始内容整理为可确认的短视频口播稿。"""

from deepagents import HarnessProfile, create_deep_agent, register_harness_profile
from langchain.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from pydantic import ValidationError

from ai_video_agent.domain.script_confirmation import (
    MAX_SCRIPT_CHARACTERS,
    MIN_SCRIPT_CHARACTERS,
    ScriptDraft,
    count_script_characters,
)
from ai_video_agent.infrastructure.model import create_model


SYSTEM_PROMPT = f"""
你是课程项目中的口播稿整理 Agent。

你的唯一任务，是把用户提供的文章、笔记、提纲或粗糙文字，
整理成一篇可以直接朗读的中文知识类短视频口播稿。

必须遵守：
1. 只保留一条核心主线，删掉不影响理解的支线和重复表达；
2. 改成自然、准确、一次就能听懂的中文口语；
3. 不增加原文没有的事实、数据、案例或结论；
4. 不输出标题、分镜、画面说明、CTA 或写作分析；
5. 最终 script 必须在 {MIN_SCRIPT_CHARACTERS}～{MAX_SCRIPT_CHARACTERS} 个 Unicode 字符之间；
6. 只返回规定的结构化结果。
""".strip()


def create_script_agent():
    """创建只负责口播稿整理的专用 DeepAgent。"""

    register_harness_profile(
        "anthropic",
        HarnessProfile(
            excluded_middleware=frozenset({"AnthropicPromptCachingMiddleware"})
        ),
    )
    return create_deep_agent(
        model=create_model(),
        system_prompt=SYSTEM_PROMPT,
        response_format=ScriptDraft,
    )


def generate_script_draft(
    state: dict[str, object],
    config: RunnableConfig,
) -> dict[str, object]:
    """整理原始内容；结构化结果不合格时最多重试一次。"""

    if state.get("stage") == "FAILED":
        return {}

    try:
        source_text = str(state["source_text"]).strip()
        agent = create_script_agent()
        last_error = ""
        for attempt in range(2):
            correction = ""
            if attempt == 1:
                correction = (
                    "\n\n上一次结果未通过结构或字数校验："
                    f"{last_error}。请重新整理，严格遵守字符范围。"
                )
            try:
                result = agent.invoke(
                    {
                        "messages": [
                            HumanMessage(
                                content=(
                                    "请把下面的原始内容整理成一篇短视频口播稿。"
                                    "只能基于原文，不要补充新事实。"
                                    f"{correction}\n\n原始内容：\n{source_text}"
                                )
                            )
                        ]
                    },
                    config=config,
                )
                draft = ScriptDraft.model_validate(result["structured_response"])
                character_count = count_script_characters(draft.script)
                print(
                    "[script_agent] 口播稿候选版已生成："
                    f"{character_count} 个字符，第 {attempt + 1} 次尝试"
                )
                return {
                    "draft_script": draft.script,
                    "draft_script_char_count": character_count,
                }
            except (KeyError, RuntimeError, TypeError, ValidationError, ValueError) as error:
                last_error = str(error)

        return {
            "stage": "FAILED",
            "errors": [f"口播稿整理连续两次未通过校验：{last_error}"],
        }
    except (KeyError, RuntimeError, TypeError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"生成口播稿候选版失败：{error}"],
        }
