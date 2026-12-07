import json
from pathlib import Path
from typing import Mapping

from ai_video_agent.domain.schemas import VideoSpec
from ai_video_agent.domain.script_confirmation import ScriptConfirmationResponse
from ai_video_agent.infrastructure.run_workspace import resolve_run_paths

def _write_if_changed(path: Path, content: str) -> bool:
    """只有文件内容发生变化时，才写入文件。
    返回值：本次是否真的写入。"""

    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False

    path.write_text(content, encoding="utf-8")

    return True


def save_script_artifact(state: Mapping[str, object]) -> dict[str, object]:
    """是把状态中的最终口播稿保存为具体的Script.md文件"""
    if state.get("stage") == "FAILED":
        return {}

    try:
        paths = resolve_run_paths(str(state["run_id"]))
        script = ScriptConfirmationResponse(
            script=str(state["script"]),
        ).script
        content = f"# Script\n\n{script}\n"
        changed = _write_if_changed(paths.script, content)
        action = "写入" if changed else "内容没有变化，跳过写入"
        print(f"[storage] {action}, {paths.script}")
        return {"script_path": str(paths.script)}
    except (KeyError, OSError, ValueError) as error:
        return {"stage": "FAILED", "errors": [f"保存script.md失败: {error}"]}


def save_project_state(state: Mapping[str, object]) -> dict[str, object]:
    """把当前状态保存为便于观察的project-state.json文件。"""
    try:
        paths = resolve_run_paths(str(state["run_id"]))
        snapshot = dict(state)
        snapshot["project_state_path"] = str(paths.state)
        content = (
            json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        )

        changed = _write_if_changed(paths.state, content)
        action = "写入" if changed else "内容没有变化，跳过写入"
        print(f"[storage] {action}, {paths.state}")
        return {"project_state_path": str(paths.state)}
    except (KeyError, TypeError, OSError, ValueError) as error:
        return {"stage": "FAILED", "errors": [f"保存 project-state.json 失败: {error}"]}

def save_design_artifact(
    design_markdown: str,
    *,
    run_id: str
) -> dict[str, object]:
    """把当前运行的完整设计写入当前运行目录。"""
    try:
        paths = resolve_run_paths(run_id)
        changed = _write_if_changed(paths.design, design_markdown)
        action = "写入" if changed else "内容没有变化，跳过写入"
        print(f"[storage] {action}, {paths.design}")
        return {"design_path": str(paths.design)}
    except (OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"保存 design.md 失败: {error}"]
        }

def save_video_spec_artifact(
    video_spec: VideoSpec,
    *,
    run_id: str,
) -> dict[str, object]:
    """把结构化 VideoSpec 保存为后续阶段可以读取的 Markdown。"""

    try:
        paths = resolve_run_paths(run_id)
        lines = [
            "# Video Spec",
            "",
            "## Basic",
            f"- title: {video_spec.title}",
            f"- aspect_ratio: {video_spec.aspect_ratio}",
            f"- estimated_duration: {video_spec.estimated_duration_seconds}s",
            f"- fps: {video_spec.fps}",
            "",
            "## Scenes",
        ]

        for scene in video_spec.scenes:
            lines.extend(
                [
                    f"### {scene.scene_id}",
                    f"- scene_id: {scene.scene_id}",
                    f"- narration: {scene.narration}",
                    f"- visual_intent: {scene.visual_intent}",
                    f"- text_elements: {'、'.join(scene.text_elements)}",
                    f"- animation: {scene.animation}",
                    f"- duration: {scene.duration_seconds}s",
                    "",
                ]
            )

        content = "\n".join(lines).rstrip() + "\n"
        changed = _write_if_changed(paths.video_spec, content)
        action = "写入" if changed else "内容没有变化，跳过写入"
        print(f"[storage] {action}：{paths.video_spec}")
        return {
            "stage": "SPEC_READY",
            "video_spec_path": str(paths.video_spec),
            "scene_count": len(video_spec.scenes),
        }
    except (OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"保存 video-spec.md 失败：{error}"],
        }


def save_sandbox_review_report(
    report: Mapping[str, object],
    *,
    run_id: str,
    attempt: int,
) -> str:
    """把审核沙箱的命令、日志和产物路径保存到当前任务。"""

    paths = resolve_run_paths(run_id)
    content = (
        json.dumps(
            dict(report),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    report_path = paths.sandbox_review_attempt_report(attempt)
    _write_if_changed(report_path, content)
    return str(report_path)


def save_sandbox_render_report(
    report: Mapping[str, object],
    *,
    run_id: str,
    attempt: int,
) -> str:
    """每次渲染单独保存命令、退出码、stdout 和 stderr。"""

    paths = resolve_run_paths(run_id)
    content = (
        json.dumps(
            dict(report),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )
    report_path = paths.sandbox_render_attempt_report(attempt)
    _write_if_changed(report_path, content)
    return str(report_path)


def save_technical_error_report(
    *,
    source: str,
    message: str,
    details: Mapping[str, object] | None,
    run_id: str,
    failure_number: int,
) -> str:
    """把任意技术检查点的完整诊断保存成独立文件。"""

    paths = resolve_run_paths(run_id)
    lines = [
        "# Technical error",
        "",
        f"- failure_number: {failure_number}",
        f"- source: {source}",
        "",
        "## Diagnosis",
        "",
        message.strip(),
        "",
    ]
    if details is not None:
        lines.extend(
            [
                "## Full report",
                "",
                "```json",
                json.dumps(
                    dict(details),
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ),
                "```",
                "",
            ]
        )
    diagnostic_path = paths.technical_error_report(failure_number)
    _write_if_changed(diagnostic_path, "\n".join(lines).rstrip() + "\n")
    return str(diagnostic_path)


def render_demo(state: Mapping[str, object]) -> dict[str, object]:
    """创建文本预览占位文件，模拟渲染完成后的输出路径。"""

    if state.get("stage") == "FAILED":
        return {}

    try:
        paths = resolve_run_paths(str(state["run_id"]))
        content = (
            "本文件是本节的渲染占位产物，不是真实视频。\n"
            f"VideoSpec：{state.get('video_spec_path')}\n"
        )
        changed = _write_if_changed(paths.preview, content)
        action = "写入" if changed else "内容未变化，跳过写入"
        print(f"[storage] {action}渲染预览：{paths.preview}")
        return {
            "stage": "RENDERING",
            "output_path": str(paths.preview),
        }
    except (KeyError, OSError, ValueError) as error:
        return {
            "stage": "FAILED",
            "errors": [f"创建渲染预览失败：{error}"],
        }
