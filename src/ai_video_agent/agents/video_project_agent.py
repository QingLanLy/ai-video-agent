from deepagents import create_deep_agent
from langchain.agents.middleware import TodoListMiddleware
from langchain.messages import HumanMessage
from langchain_core.runnables import RunnableConfig

from ai_video_agent.infrastructure.model import create_model
from ai_video_agent.infrastructure.project_backend import VideoProjectBackend
from ai_video_agent.infrastructure.run_workspace import resolve_run_paths
from ai_video_agent.infrastructure.video_project import (
    VideoProjectSummary,
    reset_video_project_directory,
    validate_video_project,
)

SYSTEM_PROMPT = """
你负责根据课程工作区中的 VideoSpec 和 Design 创建完整的多场景 HyperFrames 工程。

开始后必须先使用 write_todos 制定计划，再查看可用 Skills。找到与视频工程生成匹配的
Skill 后，先完整读取 SKILL.md，再读取 /video-spec.md 和 /design.md。严格按照 Skill 中的工程目录、
时间轴、Composition、文件和完成条件生成 /video-project/。

只能修改 /video-project/。/video-spec.md、/design.md、script.md、/skills/ 和工作区中的上一阶段工程
都是只读输入。不要执行 shell、npm、npx、HyperFrames CLI 或 FFmpeg，也不要声称已经
检查、预览或渲染视频。结束前必须读回 index.html、package.json、build-report.md 和
所有场景文件，确认内容已经真实落盘。
""".strip()


def create_video_project_agent(*, run_id: str):
    """创建只拥有最小工作区写权限的工程生成 DeepAgent。"""

    paths = resolve_run_paths(run_id)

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
) -> tuple[VideoProjectSummary, list[str]]:
    """运行工程生成 Agent，可被独立入口和 LangGraph 节点复用。"""

    paths = resolve_run_paths(run_id)

    missing = [
        name
        for name, path in {
            "design.md": paths.design,
            "video-spec.md": paths.video_spec,
            "video-project Skill": paths.video_project_skill,
        }.items()
        if not path.is_file()
    ]
    if missing:
        raise RuntimeError("缺少工程生成输入：" + "、".join(missing))

    reset_video_project_directory(paths)
    agent = create_video_project_agent(run_id=run_id)
    result = agent.invoke(
        {
            "messages": [
                HumanMessage(
                    content=(
                        "请使用匹配的课程 Skill，读取 /video-spec.md 和 /design.md"
                        "在 /video-project/ 中生成完整的多场景 HyperFrames 工程。"
                        "每一幕都必须有独立 Composition，时间窗口必须连续。"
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
    if not _used_file_tool(calls, "write_file", "video-project/index.html"):
        raise RuntimeError("DeepAgent 没有写入 video-project/index.html")

    for filename in ("index.html", "package.json", "build-report.md"):
        if not _used_file_tool(calls, "read_file", f"video-project/{filename}"):
            raise RuntimeError(f"DeepAgent 写入后没有读回 {filename}")

    summary = validate_video_project(paths)
    print(
        "[video_project] 工程结构检查通过："
        f"{len(summary.scene_ids)} 幕，{summary.duration_seconds} 秒"
    )
    return summary, [str(call["name"]) for call in calls]


def assert_sample_project(*, run_id: str) -> VideoProjectSummary:
    """课堂无需模型即可验证仓库中随附的完成版工程。"""

    paths = resolve_run_paths(run_id)
    if not paths.video_project.exists():
        raise RuntimeError("当前任务的 video-project 不存在")
    return validate_video_project(paths)
