from deepagents import HarnessProfile, create_deep_agent, register_harness_profile
from langchain.agents.middleware import TodoListMiddleware
from langchain.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from ai_video_agent.domain.video_spec_artifact import parse_video_spec_markdown
from ai_video_agent.infrastructure.model import create_model
from ai_video_agent.infrastructure.project_backend import VideoProjectBackend
from ai_video_agent.infrastructure.run_workspace import resolve_run_paths
from ai_video_agent.infrastructure.audio_assets import (
    load_audio_manifest,
    stage_audio_assets_for_project,
    validate_manifest_against_spec,
)
from ai_video_agent.infrastructure.video_project import (
    VideoProjectSummary,
    reset_video_project_directory,
    validate_video_project,
)

SYSTEM_PROMPT = """
你负责根据课程工作区中的 VideoSpec、Design 和音频清单创建完整的多场景
HyperFrames 工程。

开始后必须先使用 write_todos 制定计划，再查看可用 Skills。找到与视频工程生成匹配的
Skill 后，先完整读取 SKILL.md，再读取 /video-spec.md、/design.md 和
/audio-manifest.json。严格按照 Skill 中的工程目录、时间轴、Composition、文件和
完成条件生成 /video-project/。音频清单中的实测时长覆盖 VideoSpec 的估算时长；
每幕 narration 必须原样显示为整幕字幕。

只能修改 /video-project/。/video-spec.md、/design.md、/audio-manifest.json、script.md、/skills/
和工作区中的上一阶段工程都是只读输入。不要伪造或重写 WAV；外层 Python 会在文本工程
生成后创建 assets/audio 并复制二进制音频。不要创建 assets、output、vendor、
占位文件或其他未在 Skill 中列出的文件。不要执行 shell、npm、npx、HyperFrames CLI 或 FFmpeg，也不要声称已经
检查、预览或渲染视频。结束前必须读回 index.html、package.json、build-report.md 和
所有场景文件，确认内容已经真实落盘。
""".strip()


def create_video_project_agent(*, run_id: str):
    """创建只拥有最小工作区写权限的工程生成 DeepAgent。"""

    paths = resolve_run_paths(run_id)

    register_harness_profile(
        "anthropic",
        HarnessProfile(
            excluded_middleware=frozenset({"AnthropicPromptCachingMiddleware"})
        ),
    )
    return create_deep_agent(
        model=create_model(),
        system_prompt=SYSTEM_PROMPT,
        middleware=[TodoListMiddleware()],
        backend=VideoProjectBackend(
            root_dir=paths.root,
            virtual_mode=True,
        ),
        skills=["/skills/"],
    )


def _tool_calls(messages: list[object]) -> list[dict[str, object]]:
    return [
        tool_call
        for message in messages
        for tool_call in getattr(message, "tool_calls", [])
        if isinstance(tool_call, dict) and "name" in tool_call
    ]


def _used_file_tool(
    tool_calls: list[dict[str, object]],
    tool_name: str,
    path_text: str,
) -> bool:
    return any(
        call["name"] == tool_name and path_text in str(call.get("args", {}))
        for call in tool_calls
    )


def generate_video_project(
    *,
    run_id: str,
    config: RunnableConfig | None = None,
    validate_output: bool = True,
) -> tuple[VideoProjectSummary, list[str]]:
    """运行工程生成 Agent，可被独立入口和 LangGraph 节点复用。"""

    paths = resolve_run_paths(run_id)

    missing = [
        name
        for name, path in {
            "video-spec.md": paths.video_spec,
            "design.md": paths.design,
            "audio-manifest.json": paths.audio_manifest,
            "video-project Skill": paths.video_project_skill,
        }.items()
        if not path.is_file()
    ]
    if missing:
        raise RuntimeError("缺少工程生成输入：" + "、".join(missing))

    spec = parse_video_spec_markdown(paths.video_spec.read_text(encoding="utf-8"))
    manifest = load_audio_manifest(run_id=run_id)
    validate_manifest_against_spec(manifest, spec)

    reset_video_project_directory(paths)
    agent = create_video_project_agent(run_id=run_id)
    result = agent.invoke(
        {
            "messages": [
                HumanMessage(
                    content=(
                        "请使用匹配的课程 Skill，读取 /video-spec.md、/design.md "
                        "和 /audio-manifest.json，"
                        "在 /video-project/ 中生成完整的多场景 HyperFrames 工程。"
                        "每一幕都必须有独立 Composition，时间窗口必须按真实音频时长"
                        "连续排列，并在顶层挂载对应的配音。"
                        "不要执行任何命令；写完后读回全部关键文件。"
                    )
                )
            ]
        },
        config=config,
    )

    calls = _tool_calls(result["messages"])
    if not any(
        call["name"] == "read_file"
        and "video-project" in str(call.get("args", {}))
        and "SKILL.md" in str(call.get("args", {}))
        for call in calls
    ):
        raise RuntimeError("DeepAgent 没有读取 video-project Skill")
    if not _used_file_tool(calls, "read_file", "video-spec.md"):
        raise RuntimeError("DeepAgent 没有读取 video-spec.md")
    if not _used_file_tool(calls, "read_file", "design.md"):
        raise RuntimeError("DeepAgent 没有读取 design.md")
    if not _used_file_tool(calls, "read_file", "audio-manifest.json"):
        raise RuntimeError("DeepAgent 没有读取 audio-manifest.json")
    if not _used_file_tool(calls, "write_file", "video-project/index.html"):
        raise RuntimeError("DeepAgent 没有写入 video-project/index.html")

    for filename in ("index.html", "package.json", "build-report.md"):
        if not _used_file_tool(calls, "read_file", f"video-project/{filename}"):
            raise RuntimeError(f"DeepAgent 写入后没有读回 {filename}")

    # Agent 只生成文本工程；原始 WAV 由确定性 Python 复制到稳定资源路径。
    stage_audio_assets_for_project(manifest, run_id=run_id)
    if validate_output:
        summary = validate_video_project(paths)
        print(
            "[video_project] 工程结构检查通过："
            f"{len(summary.scene_ids)} 幕，{summary.duration_seconds:g} 秒"
        )
    else:
        # LangGraph 中由独立 validate_project 节点分类错误，
        # 这样工程契约错误才能进入共享技术修复分支。
        summary = VideoProjectSummary(
            project_path=str(paths.video_project),
            scene_ids=tuple(scene.scene_id for scene in spec.scenes),
            duration_seconds=manifest.total_duration_seconds,
        )
        print("[video_project] 工程已生成，等待工作流独立校验")
    return summary, [str(call["name"]) for call in calls]


def assert_sample_project(*, run_id: str) -> VideoProjectSummary:
    """课堂无需模型即可验证仓库中随附的完成版工程。"""

    paths = resolve_run_paths(run_id)
    if not paths.video_project.exists():
        raise RuntimeError("当前任务的 video-project 不存在")
    return validate_video_project(paths)
