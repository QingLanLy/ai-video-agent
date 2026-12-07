"""调用阿里云百炼 Qwen-Audio-TTS，下载并验证单幕 WAV。"""

from dataclasses import dataclass
from io import BytesIO
import struct
from urllib.parse import urlparse
import wave

import requests

from ai_video_agent.config.settings import DashScopeSettings


MODEL = "qwen-audio-3.1-tts-flash"
VOICE = "longanlingxin_v3.1"
LANGUAGE = "zh"
AUDIO_FORMAT = "wav"
SAMPLE_RATE = 24_000
SPEED = 1.0
SEED = 0
ENDPOINT_PATH = "/api/v1/services/audio/tts/SpeechSynthesizer"


@dataclass(frozen=True)
class SynthesisResult:
    """一次成功合成后下游需要的最小结果。"""

    audio_bytes: bytes
    duration_seconds: float
    request_id: str


def _normalize_wav_header(wav_bytes: bytes) -> bytes:
    """修正流式 WAV 中可能残留的占位块长度。"""

    if (
        len(wav_bytes) < 12
        or wav_bytes[:4] != b"RIFF"
        or wav_bytes[8:12] != b"WAVE"
    ):
        raise RuntimeError("配音服务返回的内容不是可读取的 WAV。")

    normalized = bytearray(wav_bytes)
    offset = 12
    data_found = False
    while offset + 8 <= len(normalized):
        chunk_id = bytes(normalized[offset : offset + 4])
        declared_size = struct.unpack_from("<I", normalized, offset + 4)[0]
        payload_start = offset + 8
        available_size = len(normalized) - payload_start

        if chunk_id == b"data":
            data_found = True
            if declared_size > available_size:
                struct.pack_into("<I", normalized, offset + 4, available_size)
            break

        if declared_size > available_size:
            raise RuntimeError("配音服务返回的 WAV 块长度无效。")
        offset = payload_start + declared_size + (declared_size % 2)

    if not data_found:
        raise RuntimeError("配音服务返回的 WAV 缺少 data 音频块。")

    struct.pack_into("<I", normalized, 4, len(normalized) - 8)
    return bytes(normalized)


def _duration_seconds(wav_bytes: bytes) -> float:
    """从 WAV 帧数和采样率计算实测时长。"""

    try:
        with wave.open(BytesIO(wav_bytes), "rb") as wav_file:
            frame_rate = wav_file.getframerate()
            frame_count = wav_file.getnframes()
    except (EOFError, wave.Error) as error:
        raise RuntimeError("配音服务返回的内容不是可读取的 WAV。") from error
    if frame_rate <= 0 or frame_count <= 0:
        raise RuntimeError("配音服务返回的 WAV 没有有效音频帧。")
    return round(frame_count / frame_rate, 3)


def measure_wav_duration(wav_bytes: bytes) -> float:
    """验证完整 WAV 并返回实测时长。"""

    return _duration_seconds(_normalize_wav_header(wav_bytes))


def _audio_url(value: object) -> str:
    """只允许下载阿里云结果域名下的临时音频。"""

    if not isinstance(value, str) or not value:
        raise RuntimeError("配音服务响应缺少音频下载地址。")
    parsed = urlparse(value)
    hostname = (parsed.hostname or "").lower()
    if (
        parsed.scheme not in {"http", "https"}
        or not hostname.endswith(".aliyuncs.com")
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise RuntimeError("配音服务响应包含不允许的音频下载地址。")
    return value


def _error_summary(payload: object) -> str:
    """只提取排错字段，避免输出带签名的音频 URL。"""

    if not isinstance(payload, dict):
        return "响应不是 JSON 对象"
    code = payload.get("code") or payload.get("error_code") or "unknown"
    message = payload.get("message") or payload.get("error_message") or "未返回错误说明"
    request_id = payload.get("request_id") or "unknown"
    return f"code={code}, message={message}, request_id={request_id}"


class QwenTtsClient:
    """课程固定的单供应商 TTS 客户端。"""

    def __init__(
        self,
        settings: DashScopeSettings,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.settings = settings
        self.session = session or requests.Session()

    @property
    def endpoint(self) -> str:
        return (
            f"https://{self.settings.workspace_id}.cn-beijing.maas.aliyuncs.com"
            f"{ENDPOINT_PATH}"
        )

    def synthesize(self, text: str) -> SynthesisResult:
        """合成一段普通话，及时下载 WAV，并读取真实时长。"""

        normalized = text.strip()
        if not normalized:
            raise ValueError("不能为空口播生成配音。")

        try:
            response = self.session.post(
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {self.settings.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": MODEL,
                    "input": {
                        "text": normalized,
                        "voice": VOICE,
                        "format": AUDIO_FORMAT,
                        "sample_rate": SAMPLE_RATE,
                        "rate": SPEED,
                        "seed": SEED,
                        "language_hints": [LANGUAGE],
                    },
                },
                timeout=self.settings.request_timeout_seconds,
            )
        except requests.RequestException as error:
            raise RuntimeError(
                f"连接配音服务失败：{type(error).__name__}。"
            ) from error

        try:
            payload = response.json()
        except ValueError as error:
            raise RuntimeError(
                f"配音服务返回了非 JSON 响应（HTTP {response.status_code}）。"
            ) from error
        if response.status_code != 200:
            raise RuntimeError(f"配音请求失败：{_error_summary(payload)}")

        output = payload.get("output") if isinstance(payload, dict) else None
        if not isinstance(output, dict) or output.get("finish_reason") != "stop":
            raise RuntimeError(f"配音未正常完成：{_error_summary(payload)}")
        audio = output.get("audio")
        if not isinstance(audio, dict):
            raise RuntimeError("配音响应缺少 output.audio。")

        download_url = _audio_url(audio.get("url"))
        try:
            audio_response = self.session.get(
                download_url,
                timeout=self.settings.download_timeout_seconds,
            )
        except requests.RequestException as error:
            raise RuntimeError(
                f"下载配音 WAV 失败：{type(error).__name__}。"
            ) from error
        if audio_response.status_code != 200:
            raise RuntimeError(
                f"下载配音 WAV 失败（HTTP {audio_response.status_code}）。"
            )

        wav_bytes = _normalize_wav_header(bytes(audio_response.content))
        request_id = str(payload.get("request_id") or "unknown")
        return SynthesisResult(
            audio_bytes=wav_bytes,
            duration_seconds=measure_wav_duration(wav_bytes),
            request_id=request_id,
        )
