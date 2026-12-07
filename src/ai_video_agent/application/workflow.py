from collections.abc import Mapping
from pathlib import Path
from typing import Literal, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from opensandbox.exceptions import SandboxException

from ai_video_agent.agents.script_agent import generate_script_draft
from ai_video_agent.agents.video_spec_agent import generate_video_spec
from ai_video_agent.application.audio_nodes import prepare_audio
from ai_video_agent.application.project_nodes import (
    begin_project_build,
    build_video_project,
    repair_project,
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
from ai_video_agent.domain.script_confirmation import MAX_SCRIPT_CHARACTERS, MIN_SCRIPT_CHARACTERS, ScriptConfirmationInterruptPayload, ScriptConfirmationResponse, count_script_characters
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
    save_technical_error_report,
)
from ai_video_agent.infrastructure.video_project import VideoProjectValidationError, validate_video_project

MAX_REPAIR_COUNT = 2
RepairSource = Literal["none", "validation", "sandbox_review", "sandbox_render"]
RepairResumeTarget = Literal["sandbox_review", "sandbox_render"]


Stage = Literal[
    "RECEIVED",
    "DRAFTING_SCRIPT",
    "WAITING_FOR_SCRIPT_CONFIRMATION"
    "SCRIPT_READY",
    "WAITING_FOR_DESIGN",
    "DESIGN_READY",
    "SPEC_READY",
    "AUDIO_READY",
    "BUILDING",
    "PROJECT_READY",
    "VALIDATING",
    "VALIDATION_FAILED",
    "REVIEWING",
    "REVIEW_FAILED",
    "REVIEW_READY",
    "WAITING_FOR_REVIEW",
    "REVISING",
    "APPROVED",
    "RENDERING",
    "RENDER_FAILED",
    "REPAIRING",
    "RENDERING_RETRY",
    "COMPLETED",
    "FAILED",
]


class VideoState(TypedDict, total=False):
    """视频工作流状态"""

    thread_id: str
    run_id: str
    source_text: str
    draft_script: str | None
    draft_script_char_count: int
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
    sandbox_review_report_paths: list[str]  # 保留全部审核报告
    sandbox_render_report_paths: list[str]  # 保留全部渲染报告
    technical_error_paths: list[str]  # 保留全部技术诊断
    repair_diagnostic_path: str | None  # 当前要交给修复 Agent 的诊断
    repair_source: RepairSource  # 当前错误来自校验、审核还是渲染
    repair_resume_target: RepairResumeTarget  # 修复后应该回到审核还是渲染
    repair_count: int  # 已使用的技术修复次数
    review_attempt: int  # 审核沙箱尝试次数
    render_attempt: int  # 渲染沙箱尝试次数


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
        "source_text": str(state["source_text"]).strip(),
        "draft_script": None,
        "draft_script_char_count": 0,
        "script": "",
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
        "sandbox_review_report_paths": [],
        "sandbox_render_report_paths": [],
        "technical_error_paths": [],
        "repair_diagnostic_path": None,
        "repair_source": "none",
        "repair_resume_target": "sandbox_review",
        "repair_count": 0,
        "review_attempt": 0,
        "render_attempt": 0,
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


def begin_script_draft(state: VideoState) -> dict[str, object]:
    """在调用专用 Agent 前先暴露可观察的处理阶段。"""

    if state["stage"] == "FAILED":
        return {}
    return {"stage": "DRAFTING_SCRIPT"}


def route_after_script_draft(state: VideoState) -> str:
    """候选稿必须同时存在内容和确定性字符统计。"""

    draft_script = state.get("draft_script")
    draft_count = (
        count_script_characters(draft_script) if isinstance(draft_script, str) else 0
    )
    if (
        state.get("stage") == "FAILED"
        or state.get("errors")
        or not isinstance(draft_script, str)
        or not draft_script.strip()
        or not MIN_SCRIPT_CHARACTERS <= draft_count <= MAX_SCRIPT_CHARACTERS
        or state.get("draft_script_char_count") != draft_count
    ):
        return "fail_demo"
    return "mark_waiting_for_script_confirmation"


def mark_waiting_for_script_confirmation(
    state: VideoState,
) -> dict[str, object]:
    """在第一个中断前落下可观察的等待阶段。"""

    if state["stage"] == "FAILED":
        return {}
    return {"stage": "WAITING_FOR_SCRIPT_CONFIRMATION"}


def _script_confirmation_interrupt_payload(
    state: VideoState,
) -> dict[str, object]:
    draft_script = str(state["draft_script"])
    return ScriptConfirmationInterruptPayload(
        question="请确认这版口播稿，也可以直接修改后再继续。",
        draft_script=draft_script,
        character_count=count_script_characters(draft_script),
        instruction=(
            "提交 script 字段即表示确认；它必须是 180～360 个"
            "Unicode 字符。确认后的内容才会写入 script.md。"
        ),
        response_schema=ScriptConfirmationResponse.model_json_schema(),
    ).model_dump(mode="json")


def request_script_confirmation(state: VideoState) -> dict[str, object]:
    """暂停 Graph，等待用户确认或修改 Agent 候选稿。"""

    if state["stage"] == "FAILED":
        return {}
    answer = interrupt(
        _script_confirmation_interrupt_payload(state),
        response_schema=ScriptConfirmationResponse,
    )
    confirmation = ScriptConfirmationResponse.model_validate(answer)
    return {
        "script": confirmation.script,
        "stage": "SCRIPT_READY",
    }


def _record_technical_failure(
    state: VideoState,
    *,
    source: RepairSource,
    stage: Literal["VALIDATION_FAILED", "REVIEW_FAILED", "RENDER_FAILED"],
    message: str,
    details: Mapping[str, object] | None,
    repairable: bool,
    resume_target: RepairResumeTarget,
) -> dict[str, object]:
    """保存一次技术诊断，并决定是否还能消耗共享修复额度。"""

    diagnostic_paths = list(state.get("technical_error_paths", []))
    failure_number = len(diagnostic_paths) + 1
    try:
        diagnostic_path = save_technical_error_report(
            source=source,
            message=message,
            details=details,
            run_id=state["run_id"],
            failure_number=failure_number,
        )
    except (OSError, TypeError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"保存技术失败诊断时出错：{error}"],
        }

    can_repair = repairable and int(state.get("repair_count", 0)) < MAX_REPAIR_COUNT
    terminal_message = message
    if repairable and not can_repair:
        terminal_message = f"已用完 {MAX_REPAIR_COUNT} 次技术修复额度。{message}"
    return {
        "stage": stage,
        "repair_source": source,
        "repair_resume_target": resume_target,
        "repair_diagnostic_path": diagnostic_path,
        "technical_error_paths": [*diagnostic_paths, diagnostic_path],
        "errors": [] if can_repair else [terminal_message],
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
    """检查场景、字幕、配音和时间轴，并分类可修复工程错误。"""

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
    except (OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"工作流产物边界检查失败：{error}"],
        }

    try:
        summary = validate_video_project(paths)
    except VideoProjectValidationError as error:
        message = f"有声视频工程检查失败：{error}"
        return _record_technical_failure(
            state,
            source="validation",
            stage="VALIDATION_FAILED",
            message=message,
            details={"repairable": error.repairable},
            repairable=error.repairable,
            resume_target=state.get("repair_resume_target", "sandbox_review"),
        )

    if (
        abs(
            float(state.get("timeline_duration_seconds", 0.0))
            - summary.duration_seconds
        )
        > 0.001
    ):
        return {
            "stage": "FAILED",
            "errors": ["状态中的时间轴总时长与工程不一致。"],
        }
    return {"stage": "VALIDATING", "errors": []}


def route_after_validation(state: VideoState) -> str:
    """校验成功时回到原检查点，可修复失败时消耗共享额度。"""

    if state.get("stage") == "VALIDATING" and not state.get("errors"):
        if state.get("repair_resume_target") == "sandbox_render":
            # 人工批准后的首次渲染也必须经过本地工程校验。只有已经实际
            # 尝试过渲染时，修复后的成功校验才进入 retry 节点。
            if state.get("render_attempt") == 0:
                return "begin_sandbox_render"
            return "begin_sandbox_render_retry"
        return "begin_sandbox_review"
    if (
        state.get("stage") == "VALIDATION_FAILED"
        and not state.get("errors")
        and int(state.get("repair_count", 0)) < MAX_REPAIR_COUNT
    ):
        return "begin_technical_repair"
    return "fail_demo"


def begin_sandbox_review(state: VideoState) -> dict[str, object]:
    """本地契约通过后，进入短命沙箱审核阶段。"""

    if state["stage"] == "FAILED":
        return {}
    next_attempt = int(state.get("review_attempt", 0)) + 1
    return {
        "stage": "REVIEWING",
        "review_attempt": next_attempt,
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
        attempt = int(state.get("review_attempt", 0))
        result = run_sandbox_review(
            Path(str(state["project_path"])),
            attempt=attempt,
        )
        report_path = save_sandbox_review_report(
            result.to_dict(),
            run_id=state["run_id"],
            attempt=attempt,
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
        diagnosis = format_review_failure(result)
        failure = _record_technical_failure(
            state,
            source="sandbox_review",
            stage="REVIEW_FAILED",
            message=diagnosis,
            details=result.to_dict(),
            repairable=result.repairable,
            resume_target="sandbox_review",
        )
        return {
            **failure,
            "sandbox_review_report_path": report_path,
            "sandbox_review_report_paths": [
                *state.get("sandbox_review_report_paths", []),
                report_path,
            ],
            "review_snapshot_paths": [],
            "preview_vendor_path": None,
        }

    print(
        "[sandbox_review] 审核截图已就绪："
        f"上传 {result.uploaded_file_count} 个文件，"
        f"下载 {len(result.snapshot_paths)} 张审核截图"
    )
    return {
        "stage": "REVIEW_READY",
        "sandbox_review_report_path": report_path,
        "sandbox_review_report_paths": [
            *state.get("sandbox_review_report_paths", []),
            report_path,
        ],
        "review_snapshot_paths": list(result.snapshot_paths),
        "preview_vendor_path": result.preview_vendor_path,
    }


def route_after_sandbox_review(state: VideoState) -> str:
    """只有报告和四张截图都已回到本地，才允许进入人工审核。"""

    if (
        state["stage"] == "REVIEW_READY"
        and state.get("sandbox_review_report_path")
        and len(state.get("review_snapshot_paths", [])) == 4
    ):
        return "mark_waiting_for_review"
    if (
        state.get("stage") == "REVIEW_FAILED"
        and not state.get("errors")
        and int(state.get("repair_count", 0)) < MAX_REPAIR_COUNT
    ):
        return "begin_technical_repair"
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
    return {
        "stage": "REVISING",
        "review_count": 1,
        "repair_resume_target": "sandbox_review",
    }


def approve_project(state: VideoState) -> dict[str, object]:
    """锁定人工审核结果，并要求最终渲染前重新校验本地工程。"""

    if state.get("review_decision") != "approve":
        return {
            "stage": "FAILED",
            "errors": ["未收到 approve 决定，不能批准工程。"],
        }
    return {
        "stage": "APPROVED",
        "repair_resume_target": "sandbox_render",
    }


def begin_sandbox_render(state: VideoState) -> dict[str, object]:
    """在已批准且重新校验通过的工程上标记首次最终渲染。"""

    if state.get("stage") not in {"APPROVED", "VALIDATING"}:
        return {
            "stage": "FAILED",
            "errors": ["只有通过人工审核的工程才能执行最终渲染。"],
        }
    if (
        state.get("review_decision") != "approve"
        or (
            state.get("stage") == "VALIDATING"
            and state.get("repair_resume_target") != "sandbox_render"
        )
        or int(state.get("render_attempt", 0)) != 0
        or not state.get("project_path")
    ):
        return {
            "stage": "FAILED",
            "errors": ["最终渲染缺少已批准并重新校验的视频工程。"],
        }
    return {
        "stage": "RENDERING",
        "sandbox_render_report_path": None,
        "sandbox_render_report_paths": [],
        "repair_resume_target": "sandbox_render",
        "render_attempt": 1,
        "output_path": None,
    }


def begin_sandbox_render_retry(state: VideoState) -> dict[str, object]:
    """修复后本地校验已通过，使用全新短命沙箱重试渲染。"""

    if (
        state.get("stage") != "VALIDATING"
        or state.get("repair_resume_target") != "sandbox_render"
        or state.get("review_decision") != "approve"
        or not state.get("project_path")
    ):
        return {
            "stage": "FAILED",
            "errors": ["修复后的工程不符合重新渲染条件。"],
        }
    return {
        "stage": "RENDERING_RETRY",
        "render_attempt": int(state.get("render_attempt", 0)) + 1,
        "sandbox_render_report_path": None,
        "output_path": None,
    }


def sandbox_render(state: VideoState) -> dict[str, object]:
    """在独立短命沙箱中生成并下载 final.mp4。"""

    if state.get("stage") not in {"RENDERING", "RENDERING_RETRY"} or not state.get(
        "project_path"
    ):
        return {
            "stage": "FAILED",
            "errors": ["进入最终沙箱渲染前没有可用的已批准工程。"],
        }

    try:
        attempt = int(state.get("render_attempt", 0))
        result = run_sandbox_render(
            Path(str(state["project_path"])),
            attempt=attempt,
        )
        report_path = save_sandbox_render_report(
            result.to_dict(),
            run_id=state["run_id"],
            attempt=attempt,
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
        diagnosis = format_render_failure(result)
        report_paths = [
            *state.get("sandbox_render_report_paths", []),
            report_path,
        ]
        failure = _record_technical_failure(
            state,
            source="sandbox_render",
            stage="RENDER_FAILED",
            message=diagnosis,
            details=result.to_dict(),
            repairable=result.repairable,
            resume_target="sandbox_render",
        )
        return {
            **failure,
            "sandbox_render_report_path": report_path,
            "sandbox_render_report_paths": report_paths,
            "output_path": None,
        }

    print(
        "[sandbox_render] 最终视频已就绪："
        f"上传 {result.uploaded_file_count} 个文件，"
        f"输出 {result.output_path}"
    )
    return {
        "stage": "COMPLETED",
        "sandbox_render_report_path": report_path,
        "sandbox_render_report_paths": [
            *state.get("sandbox_render_report_paths", []),
            report_path,
        ],
        "output_path": result.output_path,
    }


def route_after_sandbox_render(state: VideoState) -> str:
    """成功则结束；可修复失败继续使用全流程共享额度。"""

    if (
        state.get("stage") == "COMPLETED"
        and state.get("sandbox_render_report_path")
        and state.get("output_path")
    ):
        return "save_final_state"
    if (
        state.get("stage") == "RENDER_FAILED"
        and not state.get("errors")
        and int(state.get("repair_count", 0)) < MAX_REPAIR_COUNT
    ):
        return "begin_technical_repair"
    return "fail_demo"


def begin_technical_repair(state: VideoState) -> dict[str, object]:
    """在 Agent 调用前先占用一次共享额度，与 review_count 无关。"""

    if (
        state.get("stage")
        not in {"VALIDATION_FAILED", "REVIEW_FAILED", "RENDER_FAILED"}
        or state.get("errors")
        or int(state.get("repair_count", 0)) >= MAX_REPAIR_COUNT
        or not state.get("repair_diagnostic_path")
    ):
        return {
            "stage": "FAILED",
            "errors": ["技术修复不符合共享两次额度的使用条件。"],
        }
    return {
        "stage": "REPAIRING",
        "repair_count": int(state.get("repair_count", 0)) + 1,
    }


def fail_demo(state: VideoState) -> dict[str, object]:
    """失败分支：保留错误并结束本次教学运行。"""

    if state.get("errors"):
        return {"stage": "FAILED"}
    return {
        "stage": "FAILED",
        "errors": ["工作流没有匹配到允许的审核路径。"],
    }


def build_demo_graph(*, checkpointer=None):
    """创建会暂停三次，并全流程共享两次技术修复的工作流。"""
    builder = StateGraph(VideoState, input_schema=VideoWorkflowInput)

    # 节点
    builder.add_node("initialize_run", initialize_run)
    builder.add_node("begin_script_draft", begin_script_draft)
    builder.add_node("generate_script_draft", generate_script_draft)
    builder.add_node(
        "mark_waiting_for_script_confirmation",
        mark_waiting_for_script_confirmation,
    )
    builder.add_node("save_waiting_script_state", save_project_state)
    builder.add_node("request_script_confirmation", request_script_confirmation)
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
    builder.add_node("begin_sandbox_render_retry", begin_sandbox_render_retry)
    builder.add_node("sandbox_render", sandbox_render)
    builder.add_node("begin_technical_repair", begin_technical_repair)
    builder.add_node("repair_project", repair_project)
    builder.add_node("fail_demo", fail_demo)
    builder.add_node("save_final_state", save_project_state)

    # 边
    builder.add_edge(START, "initialize_run")
    builder.add_edge("initialize_run", "begin_script_draft")
    builder.add_edge("begin_script_draft", "generate_script_draft")
    builder.add_conditional_edges(
        "generate_script_draft",
        route_after_script_draft,
        {
            "mark_waiting_for_script_confirmation": (
                "mark_waiting_for_script_confirmation"
            ),
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge(
        "mark_waiting_for_script_confirmation",
        "save_waiting_script_state",
    )
    builder.add_edge(
        "save_waiting_script_state",
        "request_script_confirmation",
    )
    builder.add_edge("request_script_confirmation", "save_script")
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
            "begin_sandbox_render": "begin_sandbox_render",
            "begin_sandbox_render_retry": "begin_sandbox_render_retry",
            "begin_technical_repair": "begin_technical_repair",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("begin_sandbox_review", "sandbox_review")
    builder.add_conditional_edges(
        "sandbox_review",
        route_after_sandbox_review,
        {
            "mark_waiting_for_review": "mark_waiting_for_review",
            "begin_technical_repair": "begin_technical_repair",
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
    builder.add_edge("approve_project", "validate_project")
    builder.add_edge("begin_sandbox_render", "sandbox_render")
    builder.add_edge("begin_sandbox_render_retry", "sandbox_render")
    builder.add_conditional_edges(
        "sandbox_render",
        route_after_sandbox_render,
        {
            "save_final_state": "save_final_state",
            "begin_technical_repair": "begin_technical_repair",
            "fail_demo": "fail_demo",
        },
    )
    builder.add_edge("begin_technical_repair", "repair_project")
    builder.add_edge("repair_project", "validate_project")
    builder.add_edge("fail_demo", "save_final_state")
    builder.add_edge("save_final_state", END)

    return builder.compile(checkpointer=checkpointer)
