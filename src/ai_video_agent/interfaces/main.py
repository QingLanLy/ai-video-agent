import json

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from ai_video_agent.application.workflow import build_demo_graph
from ai_video_agent.domain.schemas import VideoWorkflowInput


def main() -> None:
    """本地演示同一 Thread 上的暂停和恢复。"""

    # 用户输入的口播稿内容现在放入到了raw_request.script中
    # 这里默认已经经过了前端的输入验证，把内容放入到了raw_request
    raw_request = {
        "script": (
            "一个可靠的 Agent 工作流，不是让模型一次完成所有事情。"
            "第一，状态记录任务走到了哪里。"
            "第二，文件保存可以交给下一阶段的正式产物。"
            "第三，确定性程序负责检查结果是否真的合格。"
        ),
    }

    try:
        request = VideoWorkflowInput.model_validate(raw_request)
    except ValidationError as error:
        print("输入验证失败:")
        for err in error.errors():
            print(f"字段: {err['loc'][0]}, 错误: {err['msg']}")
        raise SystemExit(1) from None

    graph = build_demo_graph(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "local-design-demo"}}

    print("输入校验通过")
    print(f"口播稿字符：{len(request.script)}")

    result = graph.invoke(request.model_dump(), config)
    snapshot = graph.get_state(config)
    print("========================================")
    print(f"当前状态：{result['stage']}")
    print(f"Thread ID：{result['thread_id']}")
    print(f"业务 Run ID：{result['run_id']}")
    print(f"脚本路径：{result['script_path']}")
    print(f"状态路径：{result['project_state_path']}")
    print(f"待继续节点：{', '.join(snapshot.next)}")
    if snapshot.interrupts:
        print("设计中断载荷：")
        print(
            json.dumps(
                snapshot.interrupts[0].value,
                ensure_ascii=False,
                indent=2,
            )
        )
    business_run_id = result["run_id"]
    resumed = graph.invoke(
        Command(resume={"design_source": "default"}),
        config,
        interrupt_after=["prepare_design"],
    )
    print("========================================")
    print("已在同一 Thread 上提交默认设计。")
    print(f"恢复后阶段：{resumed['stage']}")
    print(f"业务 Run ID 是否保持不变：{resumed['run_id'] == business_run_id}")
    print(f"设计文件：{resumed['design_path']}")
    print("本地演示在设计落盘后停止，不会调用后续模型。")
