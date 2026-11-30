from langchain.agents import create_agent

from ai_video_agent.model import create_model
from langchain.messages import SystemMessage, HumanMessage

from ai_video_agent.tools import read_course_note, count_course_keyword

SYSTEM_PROMPT = """
你是一个课程助教，回答要简洁准确，严格遵守用户的输出要求。
当用户要求了解课程项目说明时，使用read_course_note工具，不要凭记忆回答。
当用户要求统计关键词的时候。使用count_course_keyword工具
""".strip()

def main() -> None:
    """运行一个能自主决定是否调用工具的最小Agent。"""
    try:
        model = create_model()
    except RuntimeError as error:
        raise SystemExit(f"启动失败: {error}") from None

    agent = create_agent(
        model=model,
        system_prompt=SYSTEM_PROMPT,
        tools=[read_course_note, count_course_keyword],
    )

    request = {
        "messages": [
            HumanMessage(
                content="请使用read_course_note读取课程项目说明,并使用"
                "count_course_keyword统计关键词'Agent'的出现次数。"
                "最后用两句话返回:第一句概括课程项目，第二句报告统计结果。"
            ),
        ]
    }

    print("正在运行Agent,请稍等...")

    result = agent.invoke(request)

    messages = result["messages"]
    print(result.keys());

    print(f"Agent 产生{len(messages)}条消息")

    for message in messages:
        print(f"{type(message).__name__}")

    final_message = messages[-1]
    print(f"最终回答：{final_message.text}")

    print("Agent 调用的工具:")
    for message in messages:
        if hasattr(message, "tool_calls") and message.tool_calls:
            for tool_call in message.tool_calls:
                print(f"工具: {tool_call['name']}")
                print(f"参数: {tool_call['args']}")

