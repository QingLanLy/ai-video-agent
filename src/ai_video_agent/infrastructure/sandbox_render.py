"""在全新的短命 OpenSandbox 中渲染已批准的视频工程。"""

from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from time import monotonic
from typing import Literal

from opensandbox.config import ConnectionConfigSync
from opensandbox.exceptions import SandboxException
from opensandbox.models.execd import RunCommandOpts
from opensandbox.models.filesystem import WriteEntry
from opensandbox.models.sandboxes import NetworkPolicy
from opensandbox.sync.sandbox import SandboxSync

from ai_video_agent.config.settings import SandboxSettings, load_sandbox_settings
from ai_video_agent.infrastructure.run_workspace import RUN_ID_PATTERN, RUNS_ROOT
from ai_video_agent.infrastructure.sandbox_review import collect_project_files

SANDBOX_PROJECT_ROOT = PurePosixPath("/workspace/video-project")
SANDBOX_FINAL_VIDEO = SANDBOX_PROJECT_ROOT / "output/final.mp4"

ToolName = Literal["prepare", "render"]


@dataclass(frozen=True)
class SandboxRenderTool:
    """一条最终渲染白名单命令。"""

    name: ToolName
    command: str
    timeout_seconds: int


@dataclass(frozen=True)
class SandboxRenderToolResult:
    """一条渲染命令的完整诊断结果。"""

    name: ToolName
    command: str
    timeout_seconds: int
    duration_seconds: float
    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class SandboxRenderResult:
    """最终渲染的命令、输出与短命沙箱证据。"""

    attempt: int
    sandbox_id: str
    image: str
    project_path: str
    remote_project_path: str
    uploaded_file_count: int
    tools: tuple[SandboxRenderToolResult, ...]
    render_report_path: str
    output_path: str | None
    artifact_error: str | None = None
    runtime_error: str | None = None
    network_default_action: str = "deny"
    destroyed_after_run: bool = True

    @property
    def failed_tool(self) -> SandboxRenderToolResult | None:
        return next((tool for tool in self.tools if not tool.ok), None)

    @property
    def ok(self) -> bool:
        passed = {tool.name for tool in self.tools if tool.ok}
        return (
            {"prepare", "render"}.issubset(passed)
            and self.output_path is not None
            and self.artifact_error is None
            and self.runtime_error is None
            and self.destroyed_after_run
        )

    @property
    def repairable(self) -> bool:
        """只有工程的 render 命令失败才交给修复 Agent。"""

        failed = self.failed_tool
        return (
            failed is not None
            and failed.name == "render"
            and self.runtime_error is None
            and self.destroyed_after_run
        )

    def to_dict(self) -> dict[str, object]:
        value = asdict(self)
        value["ok"] = self.ok
        value["failed_tool"] = (
            self.failed_tool.name if self.failed_tool is not None else None
        )
        value["repairable"] = self.repairable
        return value


def format_render_failure(result: SandboxRenderResult) -> str:
    """保留完整报告，只把短诊断写回工作流。"""

    failed = result.failed_tool
    if failed is None:
        if result.runtime_error:
            return f"渲染沙箱运行失败：{result.runtime_error}"
        if result.artifact_error:
            return f"下载最终视频失败：{result.artifact_error}"
        return "最终视频产物不完整，请查看沙箱渲染报告。"
    detail = (failed.stderr or failed.stdout or "命令没有返回可读日志").strip()
    if len(detail) > 2_000:
        detail = detail[:1_000] + "\n... 日志已截断 ...\n" + detail[-1_000:]
    return (
        f"沙箱工具 {failed.name} 执行失败" f"（exit_code={failed.exit_code}）：{detail}"
    )


def _validate_project_root(
    project_root: Path,
    attempt: int,
) -> tuple[Path, Path, Path]:
    """最终渲染只接受业务运行目录中的 video-project。"""

    if project_root.is_symlink():
        raise ValueError("拒绝上传符号链接视频工程")
    project_root = project_root.resolve()
    run_root = project_root.parent
    if (
        project_root.name != "video-project"
        or run_root.parent != RUNS_ROOT.resolve()
        or not RUN_ID_PATTERN.fullmatch(run_root.name)
    ):
        raise ValueError("只允许渲染当前任务的 video-project")
    if not project_root.is_dir():
        raise FileNotFoundError(f"视频工程目录不存在：{project_root}")
    if attempt < 1:
        raise ValueError("沙箱渲染尝试次数必须大于 0")
    return (
        project_root,
        run_root / "reports" / f"sandbox-render-attempt-{attempt}.json",
        project_root / "output" / "final.mp4",
    )


def _directory_entries(files: list[WriteEntry]) -> list[WriteEntry]:
    directories = {SANDBOX_PROJECT_ROOT}
    for entry in files:
        current = PurePosixPath(entry.path).parent
        while current != SANDBOX_PROJECT_ROOT.parent:
            directories.add(current)
            current = current.parent
    return [
        WriteEntry(path=str(path), mode=755)
        for path in sorted(directories, key=lambda item: (len(item.parts), str(item)))
    ]


def _join_output(messages: list[object]) -> str:
    return "".join(str(getattr(message, "text", "")) for message in messages).strip()


def build_render_tools(settings: SandboxSettings) -> tuple[SandboxRenderTool, ...]:
    """最终阶段准备冻结资源并执行严格渲染。"""

    return (
        SandboxRenderTool(
            name="prepare",
            command=(
                "mkdir -p vendor output && "
                "cp /opt/course-assets/gsap.min.js vendor/gsap.min.js"
            ),
            timeout_seconds=settings.command_timeout_seconds,
        ),
        SandboxRenderTool(
            name="render",
            command=(
                "hyperframes render --quality draft --fps 30 "
                "--strict --output output/final.mp4"
            ),
            timeout_seconds=settings.render_timeout_seconds,
        ),
    )


def _run_tool(
    sandbox: SandboxSync,
    tool: SandboxRenderTool,
) -> SandboxRenderToolResult:
    started_at = monotonic()
    execution = sandbox.commands.run(
        tool.command,
        opts=RunCommandOpts(
            working_directory=str(SANDBOX_PROJECT_ROOT),
            timeout=timedelta(seconds=tool.timeout_seconds),
        ),
    )
    return SandboxRenderToolResult(
        name=tool.name,
        command=tool.command,
        timeout_seconds=tool.timeout_seconds,
        duration_seconds=round(monotonic() - started_at, 3),
        exit_code=execution.exit_code,
        stdout=_join_output(execution.logs.stdout),
        stderr=_join_output(execution.logs.stderr),
    )


def _download_final_video(
    sandbox: SandboxSync,
    local_output_path: Path,
) -> str:
    data = sandbox.files.read_bytes(str(SANDBOX_FINAL_VIDEO))
    if not data:
        raise RuntimeError("沙箱生成的 final.mp4 为空")
    local_output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = local_output_path.with_suffix(".mp4.part")
    temporary_path.write_bytes(data)
    temporary_path.replace(local_output_path)
    return str(local_output_path)


def run_sandbox_render(
    project_root: Path,
    *,
    attempt: int = 1,
) -> SandboxRenderResult:
    """上传已批准工程，渲染并下载 final.mp4 后销毁沙箱。"""

    project_root, render_report_path, local_output_path = _validate_project_root(
        project_root,
        attempt,
    )
    settings = load_sandbox_settings()
    files = collect_project_files(project_root)
    connection = ConnectionConfigSync(
        api_key=settings.api_key,
        domain=settings.domain,
        protocol=settings.protocol,
        request_timeout=timedelta(seconds=settings.request_timeout_seconds),
        use_server_proxy=settings.use_server_proxy,
    )

    sandbox: SandboxSync | None = None
    sandbox_id = ""
    tool_results: list[SandboxRenderToolResult] = []
    output_path: str | None = None
    artifact_error: str | None = None
    runtime_error: str | None = None
    destroyed_after_run = False
    try:
        sandbox = SandboxSync.create(
            settings.image,
            connection_config=connection,
            timeout=timedelta(seconds=settings.lifetime_seconds),
            ready_timeout=timedelta(seconds=settings.ready_timeout_seconds),
            resource={"cpu": settings.cpu, "memory": settings.memory},
            network_policy=NetworkPolicy(defaultAction="deny", egress=[]),
            metadata={
                "project": "ai-video-agent",
                "operation": "sandbox-render",
                "attempt": str(attempt),
            },
        )
        sandbox_id = sandbox.id
        sandbox.files.create_directories(_directory_entries(files))
        sandbox.files.write_files(files)

        for tool in build_render_tools(settings):
            result = _run_tool(sandbox, tool)
            tool_results.append(result)
            if not result.ok:
                break

        if len(tool_results) == 2 and all(result.ok for result in tool_results):
            try:
                output_path = _download_final_video(sandbox, local_output_path)
            except (OSError, RuntimeError, SandboxException) as error:
                artifact_error = str(error)
    except (OSError, RuntimeError, SandboxException) as error:
        runtime_error = str(error)
    finally:
        if sandbox is not None:
            try:
                sandbox.destroy()
                destroyed_after_run = True
            except (OSError, RuntimeError, SandboxException) as error:
                destroy_error = f"销毁渲染沙箱失败：{error}"
                runtime_error = (
                    f"{runtime_error}；{destroy_error}"
                    if runtime_error
                    else destroy_error
                )

    return SandboxRenderResult(
        attempt=attempt,
        sandbox_id=sandbox_id,
        image=settings.image,
        project_path=str(project_root),
        remote_project_path=str(SANDBOX_PROJECT_ROOT),
        uploaded_file_count=len(files),
        tools=tuple(tool_results),
        render_report_path=str(render_report_path),
        output_path=output_path,
        artifact_error=artifact_error,
        runtime_error=runtime_error,
        destroyed_after_run=destroyed_after_run,
    )
