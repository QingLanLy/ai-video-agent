import json

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from ai_video_agent.application.workflow import build_demo_graph
from ai_video_agent.domain.schemas import VideoWorkflowInput


def main() -> None:
    """本地演示口播稿确认和设计选择两次暂停。"""

    raw_request = {
        "source_text": (
            "很多人会把 Agent 当成一次模型调用，但是当任务变长以后，"
            "一次调用很难让每个阶段都可观察、可恢复。可靠的 Agent 工作流"
            "会把任务拆成清晰节点，用状态记录任务位置，用文件保存下游真正"
            "需要的产物。当工作流需要用户选择时，它可以暂停，并在同一个"
            "Thread 上恢复。确定性程序再负责检查模型生成的结果是否真正合格。"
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
    config = {"configurable": {"thread_id": "local-script-demo"}}

    print("输入校验通过")
    print(f"原始内容字符：{len(request.source_text)}")

    result = graph.invoke(request.model_dump(), config)
    snapshot = graph.get_state(config)
    print("========================================")
    print(f"当前状态：{result['stage']}")
    print(f"Thread ID：{result['thread_id']}")
    print(f"业务 Run ID：{result['run_id']}")
    print(f"口播稿候选版字符：{result['draft_script_char_count']}")
    print(f"状态路径：{result['project_state_path']}")
    print(f"待继续节点：{', '.join(snapshot.next)}")
    if snapshot.interrupts:
        print("口播稿确认中断载荷：")
        print(
            json.dumps(
                snapshot.interrupts[0].value,
                ensure_ascii=False,
                indent=2,
            )
        )

    business_run_id = result["run_id"]
    waiting_for_design = graph.invoke(
        Command(resume={"script": result["draft_script"]}),
        config,
    )
    print("========================================")
    print("已在同一 Thread 上确认口播稿。")
    print(f"当前阶段：{waiting_for_design['stage']}")
    print(f"脚本路径：{waiting_for_design['script_path']}")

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
