from pydantic import ValidationError

from ai_video_agent.application.workflow import build_demo_graph, create_initial_state
from ai_video_agent.domain.schemas import VideoRequest

def main() -> None:
    """运行最小状态图Demo"""

    # 用户输入的口播稿内容现在放入到了raw_request.script中
    # 这里默认已经经过了前端的输入验证，把内容放入到了raw_request
    raw_request = {
        "script": "这是一个课程项目的口播稿，内容涉及Agent的使用和应用",
        "design_source": "default",
    }

    try:
        request = VideoRequest.model_validate(raw_request)
    except ValidationError as error:
        print("输入验证失败:")
        for err in error.errors():
            print(f"字段: {err['loc'][0]}, 错误: {err['msg']}")
        raise SystemExit(1) from None

    graph = build_demo_graph()
    initial_state = create_initial_state(request)

    print("输入校验通过")
    print(f"口播稿字符：{len(request.script)}")
    print(f"设计来源：{request.design_source}")
    print(f"初始状态：{initial_state['stage']}")

    result = graph.invoke(initial_state)
    print("========================================")
    print(result.keys())
    print(f"最终状态：{result['stage']}")
    print(f"线程ID：{result['thread_id']}")
    print(f"脚本路径：{result['script_path']}")
    print(f"状态路径：{result['project_state_path']}")
    print(f"VideoSpec路径：{result['video_spec_path']}")
    print(f"工程路径：{result['project_path']}")
    print(f"输出路径：{result['output_path']}")
    
