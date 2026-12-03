from pydantic import ValidationError

from ai_video_agent.application.workflow import build_demo_graph
from ai_video_agent.domain.schemas import VideoWorkflowInput


def main() -> None:
    """从工作流入口运行 VideoSpec 与真实视频工程生成。"""

    # 用户输入的口播稿内容现在放入到了raw_request.script中
    # 这里默认已经经过了前端的输入验证，把内容放入到了raw_request
    raw_request = {
        "script": (
            "一个可靠的 Agent 工作流，不是让模型一次完成所有事情。"
            "第一，状态记录任务走到了哪里。"
            "第二，文件保存可以交给下一阶段的正式产物。"
            "第三，确定性程序负责检查结果是否真的合格。"
        ),
        "design_source": "default",
    }

    try:
        request = VideoWorkflowInput.model_validate(raw_request)
    except ValidationError as error:
        print("输入验证失败:")
        for err in error.errors():
            print(f"字段: {err['loc'][0]}, 错误: {err['msg']}")
        raise SystemExit(1) from None

    graph = build_demo_graph()

    print("输入校验通过")
    print(f"口播稿字符：{len(request.script)}")
    print(f"设计来源：{request.design_source}")

    result = graph.invoke(request.model_dump())
    print("========================================")
    print(result.keys())
    print(f"最终状态：{result['stage']}")
    print(f"业务 Run ID：{result['run_id']}")
    print(f"脚本路径：{result['script_path']}")
    print(f"状态路径：{result['project_state_path']}")
    print(f"VideoSpec路径：{result['video_spec_path']}")
    print(f"视频幕数：{result['scene_count']}")
    print(f"工程路径：{result['project_path']}")
    print(f"输出路径：{result['output_path']}")
