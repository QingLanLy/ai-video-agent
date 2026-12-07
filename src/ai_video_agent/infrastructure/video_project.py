"""视频工程的本地管理与确定性验收。

这个模块不负责让模型“设计”视频，也不负责调用 DeepAgent。
它专门处理普通 Python 更擅长的两类事情：

1. 在生成前安全地准备固定输出目录；
2. 在生成后按照 VideoSpec 和音频清单精确检查真实文件。
"""

import json
import re
import shutil
from dataclasses import dataclass
from html.parser import HTMLParser

from ai_video_agent.domain.audio_manifest import AudioManifest
from ai_video_agent.domain.schemas import VideoSpec
from ai_video_agent.domain.video_spec_artifact import parse_video_spec_markdown
from ai_video_agent.infrastructure.audio_assets import (
    load_audio_manifest,
    validate_manifest_against_spec,
)
from ai_video_agent.infrastructure.qwen_tts import measure_wav_duration
from ai_video_agent.infrastructure.run_workspace import RunPaths


@dataclass(frozen=True)
class VideoProjectSummary:
    """验收通过后返回给命令入口的精简摘要。

    frozen=True 表示创建后不允许再改字段，避免“已验收结果”被意外篡改。
    """

    project_path: str
    scene_ids: tuple[str, ...]
    duration_seconds: float


class VideoProjectValidationError(ValueError):
    """带有可修复分类的确定性工程校验错误。"""

    def __init__(self, message: str, *, repairable: bool) -> None:
        super().__init__(message)
        self.repairable = repairable


class _TagCollector(HTMLParser):
    """只收集 HTML 开始标签及属性的轻量解析器。

    本课只需检查 data-composition-id、data-start 等属性，
    不需要引入浏览器或完整 DOM 库。类名以下划线开头，表示它是模块内部工具。
    """

    def __init__(self) -> None:
        super().__init__()
        self.tags: list[dict[str, str]] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        # HTMLParser 把属性交给我们时是二元组列表，先转成字典方便后续按名字查找。
        # 属性可能没有值，这里统一转成空字符串，避免后续处理 None。
        values = {name: value or "" for name, value in attrs}
        # 标签名原本不在 attrs 中，用一个内部键一起保存，便于区分 main、section 等元素。
        values["__tag__"] = tag
        self.tags.append(values)


def reset_video_project_directory(paths: RunPaths) -> None:
    """清空当前任务的输出目录，避免旧场景残留。"""

    # shutil.rmtree() 会递归删除目录，所以删除前必须再做一次安全边界检查：
    # 1. 目标的直接父目录必须是本课 workspace；
    # 2. 目标不能是指向其他位置的符号链接。
    # 这道检查不是业务需求，而是对破坏性文件操作的防护。
    if paths.video_project.parent != paths.root or paths.video_project.is_symlink():
        raise RuntimeError("拒绝清理非预期的视频工程目录")

    # 必须整体清理，而不是覆盖同名文件。
    # 例如上一轮有 scene-04，这一轮只有三幕，仅覆盖会让旧 scene-04 继续留在工程中。
    if paths.video_project.exists():
        shutil.rmtree(paths.video_project)

    # 清理后立即重建空目录，让 Agent 后续可以直接在其中写文件。
    paths.video_project.mkdir(parents=True)


def load_video_spec(paths: RunPaths) -> VideoSpec:
    """读取 Markdown VideoSpec，并转换为稳定的业务对象。"""

    try:
        markdown = paths.video_spec.read_text(encoding="utf-8")
    except OSError as error:
        # 把底层读取错误转成课程领域中更容易理解的错误，同时保留原始异常链。
        raise ValueError(f"无法读取 video-spec.md：{error}") from error

    # 后续校验统一使用 VideoSpec/场景对象，不在每个函数里重复解析 Markdown。
    return parse_video_spec_markdown(markdown)


def _require_files(
    spec: VideoSpec,
    manifest: AudioManifest,
    paths: RunPaths,
) -> None:
    """确认顶层固定文件和每幕场景文件都已落盘。"""

    # 这些是每个 HyperFrames 工程都必须拥有的固定文件。
    required = {
        paths.video_project / "index.html",
        paths.video_project / "package.json",
        paths.video_project / "hyperframes.json",
        paths.video_project / "meta.json",
        paths.video_project / ".gitignore",
        paths.video_project / "build-report.md",
    }

    # 场景文件不能写死：VideoSpec 有几幕，就动态加入几个期望文件。
    required.update(
        paths.video_project / "compositions" / f"{scene.scene_id}.html"
        for scene in spec.scenes
    )
    required.update(
        paths.video_project / "assets" / "audio" / f"{scene.scene_id}.wav"
        for scene in manifest.scenes
    )

    # 错误信息只显示相对于 video-project 的路径，学生更容易在工程树中定位。
    missing = sorted(
        path.relative_to(paths.video_project).as_posix()
        for path in required
        if not path.is_file()
    )
    if missing:
        raise ValueError("视频工程缺少文件：" + "、".join(missing))


def _load_json(filename: str, paths: RunPaths) -> dict[str, object]:
    """读取一个顶层 JSON 配置，并确保其根结构是对象。"""

    path = paths.video_project / filename
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        # 同时捕获“文件读不到”和“JSON 语法错误”，对上层都表示配置不可用。
        raise ValueError(f"{filename} 不是可读取的 JSON：{error}") from error

    # package.json 等配置的顶层应该是 { ... }，不接受数组、字符串或数字。
    if not isinstance(value, dict):
        raise ValueError(f"{filename} 顶层必须是对象")
    return value


def _validate_configuration(paths: RunPaths) -> None:
    """检查工程配置是否遵守本课锁定的 HyperFrames 契约。"""

    package = _load_json("package.json", paths)
    scripts = package.get("scripts")
    if not isinstance(scripts, dict):
        raise ValueError("package.json 缺少 scripts")

    # 四个入口命令都必须显式锁定课程指定版本，
    # 避免不同时间运行时拉取到不同 CLI 版本，导致行为不可复现。
    for name in ("dev", "timeline", "snapshot", "render"):
        command = scripts.get(name)
        if not isinstance(command, str) or "hyperframes@0.9.19" not in command:
            raise ValueError(f"package.json 的 {name} 没有锁定 HyperFrames 0.9.19")

    config = _load_json("hyperframes.json", paths)
    # authoringSkill 记录这个工程采用哪套创作规范，不是 Python 导入路径。
    if config.get("authoringSkill") != "general-video":
        raise ValueError("hyperframes.json 缺少 general-video authoringSkill")

    meta = _load_json("meta.json", paths)
    # id 和 name 是工程的最小身份信息，不只检查键存在，还要检查值的类型。
    if not isinstance(meta.get("id"), str) or not isinstance(meta.get("name"), str):
        raise ValueError("meta.json 必须包含字符串 id 和 name")


def _float_attr(tag: dict[str, str], name: str, label: str) -> float:
    """取出 HTML 数值属性，统一处理缺失值和非法数字。"""

    try:
        return float(tag[name])
    except (KeyError, ValueError) as error:
        raise ValueError(f"{label} 缺少有效的 {name}") from error


def _validate_audio_assets(manifest: AudioManifest, paths: RunPaths) -> None:
    """确认工程内的 WAV 与当前任务的冻结音频完全一致。"""

    target_root = paths.video_project / "assets" / "audio"
    expected = {f"{scene.scene_id}.wav" for scene in manifest.scenes}
    actual = {path.name for path in target_root.iterdir() if path.is_file()}
    if actual != expected:
        raise ValueError("视频工程的音频资产集合与清单不一致")

    for scene in manifest.scenes:
        source = paths.root / scene.audio_path
        target = target_root / f"{scene.scene_id}.wav"
        if target.is_symlink() or source.read_bytes() != target.read_bytes():
            raise ValueError(f"{scene.scene_id} 的工程音频不是当前任务的冻结 WAV")
        measured = measure_wav_duration(target.read_bytes())
        if abs(measured - scene.duration_seconds) > 0.001:
            raise ValueError(f"{scene.scene_id} 的工程音频时长与清单不一致")


def _validate_index(
    spec: VideoSpec,
    manifest: AudioManifest,
    paths: RunPaths,
) -> None:
    """检查顶层 Composition、场景挂载关系和全局时间窗口。"""

    source = (paths.video_project / "index.html").read_text(encoding="utf-8")

    if re.search(r"https?://", source, flags=re.IGNORECASE):
        raise ValueError("index.html 不得依赖网络资源")
    if not re.search(
        r'<script\b[^>]*\bsrc=["\']vendor/gsap\.min\.js["\'][^>]*>',
        source,
        flags=re.IGNORECASE,
    ):
        raise ValueError("index.html 必须从 vendor/gsap.min.js 加载 GSAP")
    # 先解析标签属性，后面的检查就不需要用正则表达式猜测 HTML 结构。
    collector = _TagCollector()
    collector.feed(source)

    # 顶层必须只有一个 video-root；没有它无法渲染，多个则会让入口不明确。
    roots = [
        tag
        for tag in collector.tags
        if tag.get("data-composition-id") == "video-root"
        and tag.get("__tag__") == "main"
    ]
    if len(roots) != 1:
        raise ValueError("index.html 必须有且只有一个 video-root")
    root = roots[0]

    # 本课统一使用 1080×1920 竖屏；顶层时长必须等于实测音频总时长。
    if root.get("data-width") != "1080" or root.get("data-height") != "1920":
        raise ValueError("video-root 必须使用 1080×1920 画布")
    if (
        abs(
            _float_attr(root, "data-duration", "video-root")
            - manifest.total_duration_seconds
        )
        > 0.01
    ):
        raise ValueError("video-root 总时长与音频清单不一致")

    hosts = [tag for tag in collector.tags if tag.get("data-composition-src")]

    # 先检查挂载数量，避免少幕或重复挂载某一幕。
    if len(hosts) != len(spec.scenes):
        raise ValueError("index.html 的场景挂载数量与 VideoSpec 不一致")

    # start 保存“当前场景理论上应该从哪一秒开始”。
    # 它从 0 开始，每检查完一幕就累加该幕时长，因而能发现空隙和重叠。
    audio_by_id = {scene.scene_id: scene for scene in manifest.scenes}
    start = 0.0
    for scene in spec.scenes:
        expected_src = f"compositions/{scene.scene_id}.html"

        # 场景 ID 和源文件必须同时匹配，防止 scene-01 错挂到 scene-02.html。
        matches = [
            tag
            for tag in hosts
            if tag.get("data-composition-id") == scene.scene_id
            and tag.get("data-composition-src") == expected_src
        ]
        if len(matches) != 1:
            raise ValueError(f"index.html 没有正确挂载 {scene.scene_id}")
        host = matches[0]

        # clip 类是 HyperFrames 识别时间轴片段的工程契约之一。
        classes = set(host.get("class", "").split())
        if "clip" not in classes:
            raise ValueError(f"{scene.scene_id} 的挂载点缺少 clip 类")
        if host.get("data-track-index") != "1":
            raise ValueError(f"{scene.scene_id} 必须位于视觉轨道 1")
        if host.get("data-width") != "1080" or host.get("data-height") != "1920":
            raise ValueError(f"{scene.scene_id} 的挂载画布必须是 1080×1920")
        if abs(_float_attr(host, "data-start", scene.scene_id) - start) > 0.01:
            raise ValueError(f"{scene.scene_id} 的 data-start 不连续")

        expected_duration = audio_by_id[scene.scene_id].duration_seconds
        if (
            abs(_float_attr(host, "data-duration", scene.scene_id) - expected_duration)
            > 0.01
        ):
            raise ValueError(f"{scene.scene_id} 的 data-duration 不正确")
        start += expected_duration

    audio_tags = [tag for tag in collector.tags if tag.get("__tag__") == "audio"]
    if len(audio_tags) != len(manifest.scenes):
        raise ValueError("index.html 的配音数量与场景数不一致")
    audio_ids = [tag.get("id", "") for tag in audio_tags]
    if "" in audio_ids or len(audio_ids) != len(set(audio_ids)):
        raise ValueError("每个 audio 必须有唯一且非空的 id")

    start = 0.0
    for scene in manifest.scenes:
        matches = [
            tag for tag in audio_tags if tag.get("id") == f"voice-{scene.scene_id}"
        ]
        if len(matches) != 1:
            raise ValueError(f"index.html 没有唯一配音 voice-{scene.scene_id}")
        audio = matches[0]
        if audio.get("src") != f"assets/audio/{scene.scene_id}.wav":
            raise ValueError(f"{scene.scene_id} 的配音 src 不正确")
        if "crossorigin" in audio:
            raise ValueError(f"{scene.scene_id} 的 audio 不得使用 crossorigin")
        if abs(_float_attr(audio, "data-start", scene.scene_id) - start) > 0.01:
            raise ValueError(f"{scene.scene_id} 的配音开始时间不正确")
        if (
            abs(
                _float_attr(audio, "data-duration", scene.scene_id)
                - scene.duration_seconds
            )
            > 0.01
        ):
            raise ValueError(f"{scene.scene_id} 的配音时长不正确")
        if audio.get("data-track-index") != "2":
            raise ValueError(f"{scene.scene_id} 的配音必须位于音频轨道 2")
        if abs(_float_attr(audio, "data-volume", scene.scene_id) - 1.0) > 0.001:
            raise ValueError(f"{scene.scene_id} 的配音音量必须是 1")
        start += scene.duration_seconds

    # 标签解析器只能检查 HTML 结构，时间轴创建和注册位于 JavaScript 中，
    # 因此这两条使用文本/正则检查。时间轴必须 paused，才能由 HyperFrames 外部驱动。
    if not re.search(r'window\.__timelines\[["\']video-root["\']\]', source):
        raise ValueError("index.html 没有注册 video-root 时间轴")
    if "gsap.timeline({ paused: true })" not in source:
        raise ValueError("index.html 没有创建暂停时间轴")


def _visible_text(source: str) -> str:
    """提取用户在画面上真正可见的文字，并忽略样式和脚本。"""

    # 先整块移除 style/script。
    # 否则模型可能把 narration 只写在 JavaScript 字符串或 CSS 注释中，
    # 简单的“全文搜索”仍会误判为画面已经展示了这段文字。
    without_code = re.sub(
        r"<(style|script)\b[^>]*>.*?</\1>",
        " ",
        source,
        flags=re.IGNORECASE | re.DOTALL,
    )

    # 再移除其他 HTML 标签，只留元素之间的文本内容。
    without_tags = re.sub(r"<[^>]+>", " ", without_code)

    # 忽略换行、缩进和普通空格，避免同一句话因 HTML 排版换行而匹配失败。
    return re.sub(r"\s+", "", without_tags)


def _validate_scenes(
    spec: VideoSpec,
    manifest: AudioManifest,
    paths: RunPaths,
) -> None:
    """逐幕检查 Sub-composition 文件的结构、文字和局部时间轴。"""

    compositions = paths.video_project / "compositions"
    expected = {f"{scene.scene_id}.html" for scene in spec.scenes}
    actual = {path.name for path in compositions.glob("*.html")}

    # 这里不只检查“必需文件是否存在”，而是要求实际集合与期望集合完全相等。
    # 因此既能发现缺少场景，也能发现上一轮残留的多余场景。
    if actual != expected:
        raise ValueError("compositions 中的场景文件与 VideoSpec 不完全一致")

    duration_by_id = {
        scene.scene_id: scene.duration_seconds for scene in manifest.scenes
    }
    for scene in spec.scenes:
        path = compositions / f"{scene.scene_id}.html"
        source = path.read_text(encoding="utf-8")

        if re.search(r"https?://", source, flags=re.IGNORECASE):
            raise ValueError(f"{path.name} 不得依赖网络资源")

        # Sub-composition 必须用 template 封装，让顶层工程可以加载它而不直接污染外层 DOM。
        template_match = re.search(
            r"<template(?:\s[^>]*)?>(.*?)</template>",
            source,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if not template_match:
            raise ValueError(f"{path.name} 缺少 template 包装")
        template = template_match.group(1)

        # 样式和场景脚本也要位于 template 内，保持每幕的封装边界。
        if "<style" not in template or "<script" not in template:
            raise ValueError(f"{path.name} 的 style 和 script 必须位于 template 内")

        collector = _TagCollector()
        collector.feed(source)

        # 每幕只能有一个 id=root，而且 data-composition-id 必须与 VideoSpec 场景 ID 一致。
        roots = [
            tag
            for tag in collector.tags
            if tag.get("data-composition-id") == scene.scene_id
            and tag.get("id") == "root"
        ]
        if len(roots) != 1:
            raise ValueError(f"{path.name} 的场景根节点不正确")
        root = roots[0]

        # 局部场景和顶层工程使用同一画布尺寸，时长服从音频清单。
        if root.get("data-width") != "1080" or root.get("data-height") != "1920":
            raise ValueError(f"{path.name} 必须使用 1080×1920 画布")
        if (
            abs(
                _float_attr(root, "data-duration", scene.scene_id)
                - duration_by_id[scene.scene_id]
            )
            > 0.01
        ):
            raise ValueError(f"{path.name} 的时长与真实音频时长不一致")

        # 业务文字是否真正进入画面，不能只靠模型在最终消息中声称“已完成”。
        # 本课要求 narration 和所有 text_elements 都出现在 template 的可见文本中。
        visible = _visible_text(template)
        required_text = [scene.narration, *scene.text_elements]
        missing_text = [
            text for text in required_text if re.sub(r"\s+", "", text) not in visible
        ]
        if missing_text:
            raise ValueError(f"{path.name} 缺少业务文字：" + "、".join(missing_text))

        subtitle_matches = list(
            re.finditer(
                r"<(?P<tag>[a-zA-Z][\w:-]*)"
                r'(?P<attrs>[^>]*\bdata-role=["\']subtitle["\'][^>]*)>'
                r"(?P<body>.*?)</(?P=tag)>",
                template,
                flags=re.IGNORECASE | re.DOTALL,
            )
        )
        if len(subtitle_matches) != 1:
            raise ValueError(f"{path.name} 必须有且只有一个整幕字幕")
        subtitle = subtitle_matches[0]
        subtitle_attrs = subtitle.group("attrs").lower()
        if any(
            name in subtitle_attrs
            for name in ("data-start", "data-duration", "data-hidden")
        ):
            raise ValueError(f"{path.name} 的整幕字幕不得设置局部时间窗口")
        subtitle_text = _visible_text(subtitle.group("body"))
        if re.sub(r"\s+", "", scene.narration) not in subtitle_text:
            raise ValueError(f"{path.name} 的整幕字幕与 narration 不一致")

        # 每幕的注册键必须就是它自己的 scene_id，否则顶层无法找到正确的局部时间轴。
        if not re.search(
            rf'window\.__timelines\[["\']{re.escape(scene.scene_id)}["\']\]',
            source,
        ):
            raise ValueError(f"{path.name} 没有注册匹配的时间轴")

        # “刚好一个”同时防止没有时间轴，以及多个时间轴造成驱动歧义。
        if source.count("gsap.timeline({ paused: true })") != 1:
            raise ValueError(f"{path.name} 必须创建且只创建一个暂停时间轴")


def _validate_report(spec: VideoSpec, paths: RunPaths) -> None:
    """检查生成报告是否如实记录场景和本课未执行的操作。"""

    report = (paths.video_project / "build-report.md").read_text(encoding="utf-8")

    # 报告应该覆盖 VideoSpec 中的每个场景，方便人工回看生成结果。
    missing = [scene.scene_id for scene in spec.scenes if scene.scene_id not in report]
    if missing:
        raise ValueError("build-report.md 缺少场景：" + "、".join(missing))
    if "audio-manifest.json" not in report:
        raise ValueError("build-report.md 没有记录音频清单输入")

    # 本课禁止 Agent 执行 CLI 和渲染，因此报告必须明确留下“未执行”的边界，
    # 而不能让学生误以为 Agent 已经生成审核截图或完成最终渲染。
    if "snapshot" not in report or "render" not in report:
        raise ValueError("build-report.md 没有记录未执行的截图和渲染")


def validate_video_project(paths: RunPaths) -> VideoProjectSummary:
    """用确定性 Python 检查 Agent 是否真的生成了完整工程。"""

    # 验收顺序从“输入契约”到“文件存在”，再到“文件内容正确”。
    # 前一步不通过就立即抛错，避免后面出现更难理解的连锁错误。
    try:
        spec = load_video_spec(paths)
        manifest = load_audio_manifest(run_id=paths.root.name)
        validate_manifest_against_spec(manifest, spec)
    except (OSError, ValueError) as error:
        raise VideoProjectValidationError(
            str(error),
            repairable=False,
        ) from error

    try:
        _require_files(spec, manifest, paths)
    except (OSError, ValueError) as error:
        message = str(error)
        raise VideoProjectValidationError(
            message,
            repairable=(
                "assets/audio/" not in message and "compositions/" not in message
            ),
        ) from error

    try:
        _validate_audio_assets(manifest, paths)
    except (OSError, ValueError) as error:
        raise VideoProjectValidationError(
            str(error),
            repairable=False,
        ) from error

    for check in (
        _validate_configuration,
        lambda current_paths: _validate_index(spec, manifest, current_paths),
        lambda current_paths: _validate_scenes(spec, manifest, current_paths),
        lambda current_paths: _validate_report(spec, current_paths),
    ):
        try:
            check(paths)
        except (OSError, ValueError) as error:
            raise VideoProjectValidationError(
                str(error),
                repairable=True,
            ) from error

    # 只有上面所有检查都没有抛出异常，才会返回这份摘要。
    # 命令入口用它向学生输出工程路径、场景列表和总时长。
    return VideoProjectSummary(
        project_path=str(paths.video_project),
        scene_ids=tuple(scene.scene_id for scene in spec.scenes),
        duration_seconds=manifest.total_duration_seconds,
    )
