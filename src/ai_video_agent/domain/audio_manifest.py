"""配音节点与后续视频工程共用的音频清单契约。"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AudioScene(BaseModel):
    """一幕已冻结的配音产物。"""

    model_config = ConfigDict(extra="forbid")

    scene_id: str = Field(pattern=r"^scene-\d{2}$")
    narration: str = Field(min_length=1)
    audio_path: str = Field(pattern=r"^audio/scene-\d{2}\.wav$")
    duration_seconds: float = Field(gt=0)
    request_id: str = Field(min_length=1)


class AudioManifest(BaseModel):
    """已生成音频的可验证清单。"""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["aliyun-model-studio"] = "aliyun-model-studio"
    model: Literal["qwen-audio-3.1-tts-plus"] = "qwen-audio-3.1-tts-plus"
    voice: Literal["longanlingxin_v3.1"] = "longanlingxin_v3.1"
    language: Literal["zh"] = "zh"
    audio_format: Literal["wav"] = "wav"
    sample_rate: Literal[24000] = 24000
    speed: Literal[1.0] = 1.0
    seed: Literal[0] = 0
    total_duration_seconds: float = Field(gt=0)
    scenes: list[AudioScene] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def validate_scenes(self):
        expected_ids = [
            f"scene-{index:02d}" for index in range(1, len(self.scenes) + 1)
        ]
        actual_ids = [scene.scene_id for scene in self.scenes]
        if actual_ids != expected_ids:
            raise ValueError("audio-manifest 的 scene_id 必须从 scene-01 连续编号")

        for scene in self.scenes:
            expected_path = f"audio/{scene.scene_id}.wav"
            if scene.audio_path != expected_path:
                raise ValueError(
                    f"{scene.scene_id} 的 audio_path 必须是 {expected_path}"
                )

        measured_total = round(
            sum(scene.duration_seconds for scene in self.scenes),
            3,
        )
        if abs(measured_total - self.total_duration_seconds) > 0.001:
            raise ValueError("audio-manifest 的总时长与分幕实测时长之和不一致")
        return self
