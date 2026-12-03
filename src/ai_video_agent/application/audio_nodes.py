"""LangGraph 中的主机侧配音节点。"""

from collections.abc import Mapping

from ai_video_agent.domain.video_spec_artifact import parse_video_spec_markdown
from ai_video_agent.infrastructure.audio_assets import generate_scene_audio
from ai_video_agent.infrastructure.run_workspace import resolve_run_paths


def prepare_audio(state: Mapping[str, object]) -> dict[str, object]:
    """为每幕 narration 生成 WAV，并把实测时长写入清单。"""

    if state.get("stage") == "FAILED":
        return {}

    try:
        run_id = str(state["run_id"])
        paths = resolve_run_paths(run_id)
        video_spec_path = str(state.get("video_spec_path") or "")
        if video_spec_path != str(paths.video_spec):
            raise ValueError("生成配音前缺少当前任务的 video-spec.md")

        spec = parse_video_spec_markdown(
            paths.video_spec.read_text(encoding="utf-8")
        )
        expected_scene_count = int(state.get("scene_count", 0))
        if len(spec.scenes) != expected_scene_count:
            raise ValueError(
                "VideoSpec 场景数与工作流状态不一致："
                f"期望 {expected_scene_count}，实际 {len(spec.scenes)}"
            )

        manifest = generate_scene_audio(spec, run_id=run_id)
        print(
            "[prepare_audio] 配音完成："
            f"model={manifest.model}, voice={manifest.voice}, "
            f"scenes={len(manifest.scenes)}, "
            f"total={manifest.total_duration_seconds:g}s"
        )
        return {
            "stage": "AUDIO_READY",
            "audio_manifest_path": str(paths.audio_manifest),
            "audio_paths": [
                str(paths.root / scene.audio_path) for scene in manifest.scenes
            ],
        }
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        return {
            "stage": "FAILED",
            "audio_manifest_path": None,
            "audio_paths": [],
            "errors": [f"生成逐幕配音失败：{error}"],
        }
