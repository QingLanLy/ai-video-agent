from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from ai_video_agent.agents.video_spec_agent import generate_video_spec
from ai_video_agent.application.project_nodes import (
    begin_project_build,
    build_video_project,
)
from ai_video_agent.domain.schemas import VideoWorkflowInput
from ai_video_agent.infrastructure.storage import (
    render_demo,
    save_project_state,
    save_script_artifact,
)
from ai_video_agent.infrastructure.run_workspace import (
    create_run_id,
    prepare_run_workspace,
)

Stage = Literal[
    "RECEIVED",
    "WAITING_FOR_DESIGN",
    "DESIGN_READY",
    "SPEC_READY",
    "BUILDING",
    "PROJECT_READY",
    "VALIDATING",
    "RENDERING",
    "COMPLETED",
    "FAILED",
]


class VideoState(TypedDict, total=False):
    """视频工作流状态"""

    thread_id: str | None
    run_id: str
    script: str
    script_path: str | None
    project_state_path: str | None
    design_source: Literal["pending", "default", "custom"]
    video_spec_path: str | None
    scene_count: int
    project_path: str | None
    output_path: str | None
    stage: Stage
    errors: list[str]


def initialize_run(state: VideoState) -> dict[str, object]:
    """由服务端生成业务 run_id，并初始化内部状态。"""

    run_id = create_run_id()
    initial_state: dict[str, object] = {
        "thread_id": None,
        "run_id": run_id,
        "script": str(state["script"]).strip(),
        "design_source": state.get("design_source", "default"),
        "script_path": None,
        "project_state_path": None,
        "video_spec_path": None,
        "scene_count": 0,
        "project_path": None,
        "output_path": None,
        "stage": "RECEIVED",
        "errors": [],
    }
    try:
        prepare_run_workspace(run_id)
        return initial_state
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as error:
        return {
            **initial_state,
            "stage": "FAILED",
            "errors": [f"创建独立运行目录失败：{error}"],
        }


def prepare_design(state: VideoState) -> dict[str, object]:
    """假节点：表示设计已经准备好了。"""
    if state["stage"] == "FAILED":
        return {}
    return {"stage": "DESIGN_READY"}


def complete_demo(state: VideoState) -> dict[str, object]:
    """假节点：接收用户请求，更新工作流状态"""
    if state["stage"] == "FAILED":
        return {}
    return {"stage": "COMPLETED"}


def validate_demo(state: VideoState) -> dict[str, object]:
    """检查下游占位阶段需要的产物路径是否已经准备好。"""

    if state["stage"] == "FAILED":
        return {}

    missing = []
    if not state["video_spec_path"]:
        missing.append("video_spec_path")
    if not state["project_path"]:
        missing.append("project_path")

    if missing:
        return {
            "stage": "FAILED",
            "errors": [f"工作流产物检查失败，缺少：{', '.join(missing)}"],
        }
    return {"stage": "VALIDATING"}


def route_after_validation(state: VideoState) -> str:
    """根据错误列表选择成功分支或失败分支。"""

    if state["stage"] == "FAILED" or state["errors"]:
        return "fail_demo"
    return "render_demo"


def fail_demo(state: VideoState) -> dict[str, object]:
    """失败分支：保留错误并结束本次教学运行。"""

    return {"stage": "FAILED"}


def build_demo_graph():
    """创建线性的状态图"""
    builder = StateGraph(VideoState, input_schema=VideoWorkflowInput)

    # 节点
    builder.add_node("initialize_run", initialize_run)
    builder.add_node("save_script", save_script_artifact)
    builder.add_node("prepare_design", prepare_design)
    builder.add_node("save_video_spec", generate_video_spec)
    builder.add_node("begin_project_build", begin_project_build)
    builder.add_node("build_project", build_video_project)
    builder.add_node("validate_demo", validate_demo)
    builder.add_node("render_demo", render_demo)
    builder.add_node("complete_demo", complete_demo)
    builder.add_node("fail_demo", fail_demo)
    builder.add_node("save_project_state", save_project_state)

    # 边
    builder.add_edge(START, "initialize_run")
    builder.add_edge("initialize_run", "save_script")
    builder.add_edge("save_script", "prepare_design")
    builder.add_edge("prepare_design", "save_video_spec")
    builder.add_edge("save_video_spec", "begin_project_build")
    builder.add_edge("begin_project_build", "build_project")
    builder.add_edge("build_project", "validate_demo")
    builder.add_conditional_edges(
        "validate_demo",
        route_after_validation,
        {
            "render_demo": "render_demo",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("render_demo", "complete_demo")
    builder.add_edge("complete_demo", "save_project_state")
    builder.add_edge("fail_demo", "save_project_state")
    builder.add_edge("save_project_state", END)

    return builder.compile()
