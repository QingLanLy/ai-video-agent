"""在当前业务运行目录中生成、冻结和验证配音资产。"""

import json
from pathlib import Path
import shutil

from ai_video_agent.config.settings import (
    DashScopeSettings,
    load_dashscope_settings,
)
from ai_video_agent.domain.audio_manifest import AudioManifest, AudioScene
from ai_video_agent.domain.schemas import VideoSpec
from ai_video_agent.infrastructure.qwen_tts import (
    QwenTtsClient,
    measure_wav_duration,
)
from ai_video_agent.infrastructure.run_workspace import (
    RunPaths,
    resolve_run_paths,
)


def _write_bytes_atomically(path: Path, content: bytes) -> None:
    """先写同目录临时文件，完整后再替换正式音频。"""

    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(content)
    temporary.replace(path)


def _write_manifest(paths: RunPaths, manifest: AudioManifest) -> None:
    temporary = paths.audio_manifest.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(
            manifest.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(paths.audio_manifest)


def _clear_audio_outputs(paths: RunPaths) -> None:
    """重试或失败时不保留与清单不一致的半成品。"""

    if paths.audio_root.exists():
        shutil.rmtree(paths.audio_root)
    paths.audio_manifest.unlink(missing_ok=True)
    paths.audio_manifest.with_suffix(".json.tmp").unlink(missing_ok=True)


def generate_scene_audio(
    spec: VideoSpec,
    *,
    run_id: str,
    settings: DashScopeSettings | None = None,
    client: QwenTtsClient | None = None,
) -> AudioManifest:
    """在受信任的主机进程中顺序生成每幕 WAV。"""

    paths = resolve_run_paths(run_id)
    _clear_audio_outputs(paths)
    paths.audio_root.mkdir(parents=True)

    try:
        if client is None:
            settings = settings or load_dashscope_settings()
            client = QwenTtsClient(settings)
        results: list[AudioScene] = []

        for scene in spec.scenes:
            synthesis = client.synthesize(scene.narration)
            relative_path = f"audio/{scene.scene_id}.wav"
            local_path = paths.root / relative_path
            _write_bytes_atomically(local_path, synthesis.audio_bytes)
            results.append(
                AudioScene(
                    scene_id=scene.scene_id,
                    narration=scene.narration,
                    audio_path=relative_path,
                    duration_seconds=synthesis.duration_seconds,
                    request_id=synthesis.request_id,
                )
            )

        manifest = AudioManifest(
            total_duration_seconds=round(
                sum(item.duration_seconds for item in results),
                3,
            ),
            scenes=results,
        )
        _write_manifest(paths, manifest)
        return manifest
    except Exception:
        _clear_audio_outputs(paths)
        raise


def load_audio_manifest(*, run_id: str) -> AudioManifest:
    """读取清单，并确认它引用的音频真实存在。"""

    paths = resolve_run_paths(run_id)
    try:
        manifest = AudioManifest.model_validate_json(
            paths.audio_manifest.read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as error:
        raise ValueError(f"无法读取有效 audio-manifest.json：{error}") from error

    expected_filenames = {f"{scene.scene_id}.wav" for scene in manifest.scenes}
    actual_filenames = {path.name for path in paths.audio_root.glob("*.wav")}
    if actual_filenames != expected_filenames:
        raise ValueError("audio 目录中的 WAV 集合与清单不一致")

    for scene in manifest.scenes:
        audio_path = paths.root / scene.audio_path
        if not audio_path.is_file() or audio_path.stat().st_size <= 44:
            raise ValueError(f"缺少有效音频文件：{scene.audio_path}")
        measured = measure_wav_duration(audio_path.read_bytes())
        if abs(measured - scene.duration_seconds) > 0.001:
            raise ValueError(f"{scene.scene_id} 的 WAV 时长与清单不一致")
    return manifest


def validate_manifest_against_spec(
    manifest: AudioManifest,
    spec: VideoSpec,
) -> None:
    """确认清单中的场景顺序和口播文本没有偏离 VideoSpec。"""

    expected = [(scene.scene_id, scene.narration) for scene in spec.scenes]
    actual = [(scene.scene_id, scene.narration) for scene in manifest.scenes]
    if actual != expected:
        raise ValueError("audio-manifest.json 的场景或口播文本与 VideoSpec 不一致")


def stage_audio_assets_for_project(
    manifest: AudioManifest,
    *,
    run_id: str,
) -> list[Path]:
    """把已冻结的 WAV 复制到视频工程的稳定资源路径。

    DeepAgent 只生成 HTML、JSON 和 Markdown 等文本工程文件。WAV 是二进制
    业务资产，必须由受信任的 Python 进程复制，不让模型处理它的字节。
    """

    paths = resolve_run_paths(run_id)
    target_root = paths.video_project / "assets" / "audio"
    target_root.mkdir(parents=True, exist_ok=True)

    expected_names = {f"{scene.scene_id}.wav" for scene in manifest.scenes}
    for child in target_root.iterdir():
        if (
            child.is_symlink()
            or not child.is_file()
            or child.name not in expected_names
        ):
            raise ValueError(f"视频工程音频目录包含非预期项：{child.name}")

    staged: list[Path] = []
    for scene in manifest.scenes:
        source = paths.root / scene.audio_path
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"缺少可复制的原始音频：{scene.audio_path}")
        target = target_root / f"{scene.scene_id}.wav"
        shutil.copyfile(source, target)
        staged.append(target)
    return staged
