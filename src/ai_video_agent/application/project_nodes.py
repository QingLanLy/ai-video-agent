"""LangGraph 中的视频工程生成节点。

上一阶段已经证明 DeepAgent 可以独立生成工程。这个模块只负责把那个已经
跑通的能力翻译成 VideoState 可以理解的输入、输出和错误。
"""

from collections.abc import Mapping
from langchain_core.runnables import RunnableConfig

from ai_video_agent.agents.video_project_agent import generate_video_project
from ai_video_agent.agents.video_repair_agent import repair_video_project
from ai_video_agent.agents.video_revision_agent import revise_video_project
from ai_video_agent.infrastructure.run_workspace import resolve_run_paths


def begin_project_build(state: Mapping[str, object]) -> dict[str, object]:
    """音频契约完整后，再进入长时间 Agent 调用。"""

    if state.get("stage") == "FAILED":
        return {}
    missing = [
        name
        for name in ("video_spec_path", "audio_manifest_path", "audio_paths")
        if not state.get(name)
    ]
    if state.get("stage") != "AUDIO_READY" or missing:
        return {
            "stage": "FAILED",
            "errors": ["不能开始生成最终视频工程：" "必须先生成完整音频清单和逐幕 WAV"],
        }
    return {"stage": "BUILDING"}


def build_video_project(
    state: Mapping[str, object],
    config: RunnableConfig,
) -> dict[str, object]:
    """调用工程生成 Agent，并把完成结果写回统一状态。"""

    if state.get("stage") == "FAILED":
        return {}

    try:
        run_id = str(state["run_id"])
        paths = resolve_run_paths(run_id)
        state_spec_path = str(state["video_spec_path"])
        if state_spec_path != str(paths.video_spec):
            raise ValueError("状态中的 video_spec_path 不是当前任务的 VideoSpec")

        summary, _tool_names = generate_video_project(
            run_id=run_id,
            config=config,
            validate_output=False,
        )

        expected_scene_count = int(state.get("scene_count", 0))
        actual_scene_count = len(summary.scene_ids)
        if actual_scene_count != expected_scene_count:
            raise ValueError(
                "工程场景数量与工作流状态不一致："
                f"期望 {expected_scene_count}，实际 {actual_scene_count}"
            )

        return {
            "stage": "PROJECT_READY",
            "project_path": summary.project_path,
            "timeline_duration_seconds": summary.duration_seconds,
        }
    except Exception as error:
        # 这里是 Agent/文件系统与 LangGraph 的边界。不论底层是模型调用失败、
        # 文件缺失还是结构检查失败，对主图都应表达为同一种失败状态。
        return {
            "stage": "FAILED",
            "project_path": None,
            "errors": [f"生成视频工程失败：{error}"],
        }


def revise_project(
    state: Mapping[str, object],
    config: RunnableConfig,
) -> dict[str, object]:
    """把人工反馈交给受限 Agent，修改本地视频工程。"""

    if state.get("stage") == "FAILED":
        return {}
    if state.get("stage") != "REVISING":
        return {
            "stage": "FAILED",
            "errors": ["视频工程未进入 REVISING 阶段。"],
        }

    feedback = str(state.get("review_feedback") or "").strip()
    try:
        summary = revise_video_project(
            run_id=str(state["run_id"]),
            feedback=feedback,
            config=config,
            validate_output=False,
        )
        return {
            "stage": "PROJECT_READY",
            "project_path": summary.project_path,
            "timeline_duration_seconds": summary.duration_seconds,
        }
    except Exception as error:
        return {
            "stage": "FAILED",
            "errors": [f"根据审核反馈修改工程失败：{error}"],
        }


def repair_project(
    state: Mapping[str, object],
    config: RunnableConfig,
) -> dict[str, object]:
    """把当前技术诊断交给受限 Agent，修复本地工程。"""

    repair_count = int(state.get("repair_count", 0))
    if state.get("stage") != "REPAIRING" or repair_count not in {1, 2}:
        return {
            "stage": "FAILED",
            "errors": ["技术修复没有获得可用的共享修复额度。"],
        }
    diagnostic_path = str(state.get("repair_diagnostic_path") or "")
    if not diagnostic_path:
        return {
            "stage": "FAILED",
            "errors": ["技术修复缺少当前错误诊断。"],
        }

    try:
        project_path = repair_video_project(
            run_id=str(state["run_id"]),
            diagnostic_path=diagnostic_path,
            config=config,
        )
        return {
            "stage": "REPAIRING",
            "project_path": project_path,
        }
    except Exception as error:
        return {
            "stage": "FAILED",
            "errors": [f"技术修复工程失败：{error}"],
        }
