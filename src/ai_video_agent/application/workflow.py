from collections.abc import Mapping
from pathlib import Path
from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from opensandbox.exceptions import SandboxException

from ai_video_agent.agents.video_spec_agent import generate_video_spec
from ai_video_agent.application.audio_nodes import prepare_audio
from ai_video_agent.application.project_nodes import (
    begin_project_build,
    build_video_project,
    revise_project,
)
from ai_video_agent.domain.design_choice import (
    DesignChoiceResponse,
    resolve_design,
)
from ai_video_agent.domain.schemas import (
    DesignInterruptPayload,
    VideoWorkflowInput,
)
from ai_video_agent.domain.video_review import ReviewDecision, ReviewDecisionOption, ReviewDecisionResponse, ReviewInterruptPayload
from ai_video_agent.domain.video_spec_artifact import parse_video_spec_markdown
from ai_video_agent.infrastructure.audio_assets import (
    load_audio_manifest,
    validate_manifest_against_spec,
)
from ai_video_agent.infrastructure.run_workspace import (
    create_run_id,
    prepare_run_workspace,
    resolve_run_paths,
)
from ai_video_agent.infrastructure.sandbox_render import format_render_failure, run_sandbox_render
from ai_video_agent.infrastructure.sandbox_review import format_review_failure, run_sandbox_review
from ai_video_agent.infrastructure.storage import (
    save_design_artifact,
    save_project_state,
    save_sandbox_render_report,
    save_sandbox_review_report,
    save_script_artifact,
)
from ai_video_agent.infrastructure.video_project import validate_video_project

Stage = Literal[
    "RECEIVED",
    "WAITING_FOR_DESIGN",
    "DESIGN_READY",
    "SPEC_READY",
    "AUDIO_READY",
    "BUILDING",
    "PROJECT_READY",
    "VALIDATING",
    "REVIEWING",
    "REVIEW_READY",
    "WAITING_FOR_REVIEW",
    "REVISING",
    "APPROVED",
    "RENDERING",
    "COMPLETED",
    "FAILED",
]


class VideoState(TypedDict, total=False):
    """视频工作流状态"""

    thread_id: str
    run_id: str
    script: str
    script_path: str | None
    project_state_path: str | None
    design_source: Literal["pending", "default", "custom"]
    custom_design_markdown: str | None
    design_path: str | None
    video_spec_path: str | None
    scene_count: int
    audio_manifest_path: str | None
    audio_paths: list[str]
    project_path: str | None
    timeline_duration_seconds: float
    sandbox_review_report_path: str | None
    review_snapshot_paths: list[str]
    preview_vendor_path: str | None
    review_decision: Literal["pending", "approve", "request_revision"]
    review_feedback: str | None
    review_count: int
    sandbox_render_report_path: str | None
    output_path: str | None
    stage: Stage
    errors: list[str]


def _read_thread_id(config: RunnableConfig) -> str:
    """读取 Agent Server 写入运行配置的真实 Thread ID。"""

    configurable = config.get("configurable", {})
    if not isinstance(configurable, Mapping):
        raise ValueError("运行配置中缺少 configurable")
    thread_id = configurable.get("thread_id")
    if not isinstance(thread_id, str) or not thread_id:
        raise ValueError("运行配置中缺少 thread_id")
    return thread_id


def initialize_run(
    state: VideoState,
    config: RunnableConfig,
) -> dict[str, object]:
    """绑定 Thread，生成业务 run_id，并初始化内部状态。"""

    run_id = create_run_id()
    initial_state: dict[str, object] = {
        "thread_id": "",
        "run_id": run_id,
        "script": str(state["script"]).strip(),
        "design_source": "pending",
        "custom_design_markdown": None,
        "design_path": None,
        "script_path": None,
        "project_state_path": None,
        "video_spec_path": None,
        "scene_count": 0,
        "audio_manifest_path": None,
        "audio_paths": [],
        "project_path": None,
        "timeline_duration_seconds": 0.0,
        "sandbox_review_report_path": None,
        "review_snapshot_paths": [],
        "preview_vendor_path": None,
        "review_decision": "pending",
        "review_feedback": None,
        "review_count": 0,
        "sandbox_render_report_path": None,
        "output_path": None,
        "stage": "RECEIVED",
        "errors": [],
    }
    try:
        initial_state["thread_id"] = _read_thread_id(config)
        prepare_run_workspace(run_id)
        return initial_state
    except (FileExistsError, FileNotFoundError, OSError, ValueError) as error:
        return {
            **initial_state,
            "stage": "FAILED",
            "errors": [f"创建独立运行目录失败：{error}"],
        }


DESIGN_INTERRUPT_PAYLOAD = DesignInterruptPayload(
    question="你想怎样设计这个视频？",
    options=[
        {
            "value": "default",
            "label": "使用默认设计",
            "description": "采用预设的配色、字体和版式。",
        },
        {
            "value": "custom",
            "label": "自定义设计",
            "description": "调整配色、字体和版式。",
        },
    ],
    instruction=(
        "默认设计只提交 design_source；自定义设计还要提交 "
        "design_markdown，它会在默认设计上覆盖允许的字段。"
    ),
    response_schema=DesignChoiceResponse.model_json_schema(),
).model_dump(mode="json")


def mark_waiting_for_design(state: VideoState) -> dict[str, object]:
    """在进入中断节点前，先写入可观察的等待阶段。"""

    if state["stage"] == "FAILED":
        return {}
    return {"stage": "WAITING_FOR_DESIGN"}


def request_design_choice(state: VideoState) -> dict[str, object]:
    """暂停 Graph，把稳定的设计选择问题交给外部客户端。"""

    if state["stage"] == "FAILED":
        return {}
    answer = interrupt(
        DESIGN_INTERRUPT_PAYLOAD,
        response_schema=DesignChoiceResponse,
    )
    choice = DesignChoiceResponse.model_validate(answer)
    return {
        "design_source": choice.design_source,
        "custom_design_markdown": choice.design_markdown,
    }


def prepare_design(state: VideoState) -> dict[str, object]:
    """将恢复答案合并为当前运行专属的完整 design.md。"""

    if state["stage"] == "FAILED":
        return {}
    if state["design_source"] == "pending":
        return {
            "stage": "FAILED",
            "errors": ["尚未提交设计选择，不能继续生成 VideoSpec。"],
        }
    try:
        choice = DesignChoiceResponse(
            design_source=state["design_source"],
            design_markdown=state.get("custom_design_markdown"),
        )
        design_markdown = resolve_design(choice)
        saved = save_design_artifact(
            design_markdown,
            run_id=state["run_id"],
        )
        if saved.get("stage") == "FAILED":
            return saved
        return {**saved, "stage": "DESIGN_READY"}
    except (KeyError, OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"准备设计失败：{error}"],
        }


def complete_demo(state: VideoState) -> dict[str, object]:
    """有声工程已可交给本地 Studio 预览。"""
    if state["stage"] == "FAILED":
        return {}
    return {"stage": "COMPLETED"}

def validate_project(state: VideoState) -> dict[str, object]:
    """检查场景、字幕、配音和真实时间轴是否完全对齐。"""

    if state["stage"] == "FAILED":
        return {}

    missing = []
    if not state["design_path"]:
        missing.append("design_path")
    if not state["video_spec_path"]:
        missing.append("video_spec_path")
    if not state["audio_manifest_path"]:
        missing.append("audio_manifest_path")
    if not state["audio_paths"]:
        missing.append("audio_paths")
    if not state["project_path"]:
        missing.append("project_path")

    if missing:
        return {
            "stage": "FAILED",
            "errors": [f"工作流产物检查失败，缺少：{', '.join(missing)}"],
        }

    try:
        run_id = state["run_id"]
        paths = resolve_run_paths(run_id)
        if state["audio_manifest_path"] != str(paths.audio_manifest):
            raise ValueError("状态中的音频清单不属于当前任务")
        if state["project_path"] != str(paths.video_project):
            raise ValueError("状态中的视频工程不属于当前任务")
        spec = parse_video_spec_markdown(paths.video_spec.read_text(encoding="utf-8"))
        manifest = load_audio_manifest(run_id=run_id)
        validate_manifest_against_spec(manifest, spec)
        summary = validate_video_project(paths)
        if (
            abs(
                float(state.get("timeline_duration_seconds", 0.0))
                - summary.duration_seconds
            )
            > 0.001
        ):
            raise ValueError("状态中的时间轴总时长与工程不一致")
    except (OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"有声视频工程检查失败：{error}"],
        }
    return {"stage": "VALIDATING"}


def route_after_validation(state: VideoState) -> str:
    """根据错误列表选择成功分支或失败分支。"""

    if state["stage"] == "FAILED" or state["errors"]:
        return "fail_demo"
    return "begin_sandbox_review"


def begin_sandbox_review(state: VideoState) -> dict[str, object]:
    """本地契约通过后，进入短命沙箱审核阶段。"""

    if state["stage"] == "FAILED":
        return {}
    return {
        "stage": "REVIEWING",
        "sandbox_review_report_path": None,
        "review_snapshot_paths": [],
        "preview_vendor_path": None,
        "review_decision": "pending",
        "review_feedback": None,
    }


def sandbox_review(state: VideoState) -> dict[str, object]:
    """在默认断网的短命沙箱中生成四帧审核截图。"""

    if state["stage"] == "FAILED":
        return {}
    if state["stage"] != "REVIEWING" or not state.get("project_path"):
        return {
            "stage": "FAILED",
            "errors": ["进入沙箱审核前没有可用的视频工程。"],
        }

    try:
        result = run_sandbox_review(Path(str(state["project_path"])))
        report_path = save_sandbox_review_report(
            result.to_dict(),
            run_id=state["run_id"],
        )
    except (OSError, ValueError, RuntimeError, SandboxException) as error:
        return {
            "stage": "FAILED",
            "errors": [f"OpenSandbox 工程审核失败：{error}"],
        }

    for tool in result.tools:
        print(
            f"[sandbox_review] {tool.name}: "
            f"exit_code={tool.exit_code}, {tool.duration_seconds:.3f}s"
        )

    if not result.ok:
        return {
            "stage": "FAILED",
            "sandbox_review_report_path": report_path,
            "review_snapshot_paths": [],
            "preview_vendor_path": None,
            "errors": [format_review_failure(result)],
        }

    print(
        "[sandbox_review] 审核截图已就绪："
        f"上传 {result.uploaded_file_count} 个文件，"
        f"下载 {len(result.snapshot_paths)} 张审核截图"
    )
    return {
        "stage": "REVIEW_READY",
        "sandbox_review_report_path": report_path,
        "review_snapshot_paths": list(result.snapshot_paths),
        "preview_vendor_path": result.preview_vendor_path,
    }


def route_after_sandbox_review(state: VideoState) -> str:
    """只有报告和四张截图都已回到本地，才保存待审核状态。"""

    if (
        state["stage"] == "REVIEW_READY"
        and state.get("sandbox_review_report_path")
        and len(state.get("review_snapshot_paths", [])) == 4
    ):
        return "mark_waiting_for_review"
    return "fail_demo"

REVIEW_OPTIONS = [
    ReviewDecisionOption(
        value="approve",
        label="通过审核",
        description="锁定当前工程，并在新的短命沙箱中执行最终渲染。",
    ),
    ReviewDecisionOption(
        value="request_revision",
        label="反馈修改",
        description="提供明确的视觉反馈，让 Agent 修改本地工程。",
    ),
]

def mark_waiting_for_review(state: VideoState) -> dict[str, object]:
    """在第二个 interrupt 前先确定可观察的等待阶段。"""

    if state["stage"] == "FAILED":
        return {}
    return {"stage": "WAITING_FOR_REVIEW"}


def _review_interrupt_payload(state: VideoState) -> dict[str, object]:
    review_count = int(state.get("review_count", 0))
    options = REVIEW_OPTIONS if review_count == 0 else REVIEW_OPTIONS[:1]
    return ReviewInterruptPayload(
        question="请检查四张真实审核截图，决定是否通过当前视频工程。",
        report_path=str(state["sandbox_review_report_path"]),
        snapshot_paths=list(state["review_snapshot_paths"]),
        project_path=str(state["project_path"]),
        review_count=review_count,
        options=options,
        instruction=("视觉修改最多一轮。request_revision 必须提供明确 feedback。"),
        response_schema=ReviewDecisionResponse.model_json_schema(),
    ).model_dump(mode="json")


def request_video_review(state: VideoState) -> dict[str, object]:
    """暂停 Graph，让审核页面在同一 Thread 上提交决定。"""

    if state["stage"] == "FAILED":
        return {}
    if (
        state["stage"] != "WAITING_FOR_REVIEW"
        or not state.get("sandbox_review_report_path")
        or len(state.get("review_snapshot_paths", [])) != 4
        or not state.get("project_path")
    ):
        return {
            "stage": "FAILED",
            "errors": ["视频审核上下文不完整，不能请求人工决定。"],
        }

    answer = interrupt(
        _review_interrupt_payload(state),
        response_schema=ReviewDecisionResponse,
    )
    choice = ReviewDecisionResponse.model_validate(answer)
    return {
        "review_decision": choice.decision,
        "review_feedback": choice.feedback,
    }


def route_review_decision(state: VideoState) -> ReviewDecision | Literal["fail_demo"]:
    """审核决定只能进入批准或一轮可控修改。"""

    decision = state.get("review_decision", "pending")
    if decision == "approve":
        return "approve"
    if decision == "request_revision":
        if int(state.get("review_count", 0)) >= 1:
            return "fail_demo"
        return decision
    return "fail_demo"


def begin_revision(state: VideoState) -> dict[str, object]:
    """占用唯一一次视觉修改机会，再调用修改 Agent。"""

    if state.get("review_count", 0) >= 1:
        return {
            "stage": "FAILED",
            "errors": ["视觉修改已经执行过一轮，不能再次修改。"],
        }
    return {"stage": "REVISING", "review_count": 1}


def approve_project(state: VideoState) -> dict[str, object]:
    """锁定人工审核结果，只有这个状态可以进入最终渲染。"""

    if state.get("review_decision") != "approve":
        return {
            "stage": "FAILED",
            "errors": ["未收到 approve 决定，不能批准工程。"],
        }
    return {"stage": "APPROVED"}


def begin_sandbox_render(state: VideoState) -> dict[str, object]:
    """在已批准工程上标记最终渲染开始。"""

    if state.get("stage") != "APPROVED":
        return {
            "stage": "FAILED",
            "errors": ["只有通过人工审核的工程才能执行最终渲染。"],
        }
    if state.get("review_decision") != "approve" or not state.get("project_path"):
        return {
            "stage": "FAILED",
            "errors": ["最终渲染缺少已批准的视频工程。"],
        }
    return {
        "stage": "RENDERING",
        "sandbox_render_report_path": None,
        "output_path": None,
    }


def sandbox_render(state: VideoState) -> dict[str, object]:
    """在独立短命沙箱中生成并下载 final.mp4。"""

    if state.get("stage") != "RENDERING" or not state.get("project_path"):
        return {
            "stage": "FAILED",
            "errors": ["进入最终沙箱渲染前没有可用的已批准工程。"],
        }

    try:
        result = run_sandbox_render(Path(str(state["project_path"])))
        report_path = save_sandbox_render_report(
            result.to_dict(),
            run_id=state["run_id"],
        )
    except (OSError, ValueError, RuntimeError, SandboxException) as error:
        return {
            "stage": "FAILED",
            "errors": [f"OpenSandbox 最终渲染失败：{error}"],
        }

    for tool in result.tools:
        print(
            f"[sandbox_render] {tool.name}: "
            f"exit_code={tool.exit_code}, {tool.duration_seconds:.3f}s"
        )

    if not result.ok:
        return {
            "stage": "FAILED",
            "sandbox_render_report_path": report_path,
            "output_path": None,
            "errors": [format_render_failure(result)],
        }

    print(
        "[sandbox_render] 最终视频已就绪："
        f"上传 {result.uploaded_file_count} 个文件，"
        f"输出 {result.output_path}"
    )
    return {
        "stage": "COMPLETED",
        "sandbox_render_report_path": report_path,
        "output_path": result.output_path,
    }


def route_after_sandbox_render(state: VideoState) -> str:
    """只有 final.mp4 和渲染报告都已回到本地才算完成。"""

    if (
        state.get("stage") == "COMPLETED"
        and state.get("sandbox_render_report_path")
        and state.get("output_path")
    ):
        return "save_final_state"
    return "fail_demo"


def fail_demo(state: VideoState) -> dict[str, object]:
    """失败分支：保留错误并结束本次教学运行。"""

    if state.get("errors"):
        return {"stage": "FAILED"}
    return {
        "stage": "FAILED",
        "errors": ["工作流没有匹配到允许的审核路径。"],
    }


def build_demo_graph(*, checkpointer=None):
    """创建会暂停两次，审核通过后渲染最终视频的工作流。"""
    builder = StateGraph(VideoState, input_schema=VideoWorkflowInput)

    # 节点
    builder.add_node("initialize_run", initialize_run)
    builder.add_node("save_script", save_script_artifact)
    builder.add_node("mark_waiting_for_design", mark_waiting_for_design)
    builder.add_node("save_waiting_state", save_project_state)
    builder.add_node("request_design_choice", request_design_choice)
    builder.add_node("prepare_design", prepare_design)
    builder.add_node("save_video_spec", generate_video_spec)
    builder.add_node("prepare_audio", prepare_audio)
    builder.add_node("begin_project_build", begin_project_build)
    builder.add_node("build_project", build_video_project)
    builder.add_node("validate_project", validate_project)
    builder.add_node("begin_sandbox_review", begin_sandbox_review)
    builder.add_node("sandbox_review", sandbox_review)
    builder.add_node("mark_waiting_for_review", mark_waiting_for_review)
    builder.add_node("save_waiting_review_state", save_project_state)
    builder.add_node("request_video_review", request_video_review)
    builder.add_node("begin_revision", begin_revision)
    builder.add_node("revise_project", revise_project)
    builder.add_node("approve_project", approve_project)
    builder.add_node("begin_sandbox_render", begin_sandbox_render)
    builder.add_node("sandbox_render", sandbox_render)
    builder.add_node("fail_demo", fail_demo)
    builder.add_node("save_final_state", save_project_state)

    # 边
    builder.add_edge(START, "initialize_run")
    builder.add_edge("initialize_run", "save_script")
    builder.add_edge("save_script", "mark_waiting_for_design")
    builder.add_edge("mark_waiting_for_design", "save_waiting_state")
    builder.add_edge("save_waiting_state", "request_design_choice")
    builder.add_edge("request_design_choice", "prepare_design")
    builder.add_edge("prepare_design", "save_video_spec")
    builder.add_edge("save_video_spec", "prepare_audio")
    builder.add_edge("prepare_audio", "begin_project_build")
    builder.add_edge("begin_project_build", "build_project")
    builder.add_edge("build_project", "validate_project")
    builder.add_conditional_edges(
        "validate_project",
        route_after_validation,
        {
            "begin_sandbox_review": "begin_sandbox_review",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("begin_sandbox_review", "sandbox_review")
    builder.add_conditional_edges(
        "sandbox_review",
        route_after_sandbox_review,
        {
            "mark_waiting_for_review": "mark_waiting_for_review",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("mark_waiting_for_review", "save_waiting_review_state")
    builder.add_edge("save_waiting_review_state", "request_video_review")
    builder.add_conditional_edges(
        "request_video_review",
        route_review_decision,
        {
            "approve": "approve_project",
            "request_revision": "begin_revision",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("begin_revision", "revise_project")
    builder.add_edge("revise_project", "validate_project")
    builder.add_edge("approve_project", "begin_sandbox_render")
    builder.add_edge("begin_sandbox_render", "sandbox_render")
    builder.add_conditional_edges(
        "sandbox_render",
        route_after_sandbox_render,
        {
            "save_final_state": "save_final_state",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("fail_demo", "save_final_state")
    builder.add_edge("save_final_state", END)

    return builder.compile(checkpointer=checkpointer)
