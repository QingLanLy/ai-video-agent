"""在一个短命 OpenSandbox 中加载视频工程并生成审核截图。"""

from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path, PurePosixPath
from time import monotonic
from typing import Literal

from opensandbox.config import ConnectionConfigSync
from opensandbox.exceptions import SandboxException
from opensandbox.models.execd import RunCommandOpts
from opensandbox.models.filesystem import DirectoryListEntry, WriteEntry
from opensandbox.models.sandboxes import NetworkPolicy
from opensandbox.sync.sandbox import SandboxSync

from ai_video_agent.config.settings import SandboxSettings, load_sandbox_settings
from ai_video_agent.infrastructure.run_workspace import RUN_ID_PATTERN, RUNS_ROOT

SANDBOX_PROJECT_ROOT = PurePosixPath("/workspace/video-project")
SANDBOX_REVIEW_ROOT = PurePosixPath("/workspace/review")
SANDBOX_GSAP_PATH = SANDBOX_PROJECT_ROOT / "vendor/gsap.min.js"

ROOT_UPLOAD_FILES = {
    ".gitignore",
    "build-report.md",
    "hyperframes.json",
    "index.html",
    "index.motion.json",
    "meta.json",
    "package.json",
}

ToolName = Literal["prepare", "snapshot"]


@dataclass(frozen=True)
class SandboxTool:
    """一条由开发者固定、可审查且有超时上限的沙箱命令。"""

    name: ToolName
    command: str
    timeout_seconds: int


@dataclass(frozen=True)
class SandboxToolResult:
    """单个白名单工具的完整执行结果。"""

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
class SandboxReviewResult:
    """审核沙箱的命令、报告、截图和生命周期证据。"""

    attempt: int
    sandbox_id: str
    image: str
    project_path: str
    remote_project_path: str
    uploaded_file_count: int
    tools: tuple[SandboxToolResult, ...]
    review_report_path: str
    snapshot_paths: tuple[str, ...]
    preview_vendor_path: str | None
    runtime_error: str | None = None
    network_default_action: str = "deny"
    destroyed_after_run: bool = True

    @property
    def failed_tool(self) -> SandboxToolResult | None:
        return next((tool for tool in self.tools if not tool.ok), None)

    @property
    def ok(self) -> bool:
        passed = {tool.name for tool in self.tools if tool.ok}
        return (
            {"prepare", "snapshot"}.issubset(passed)
            and len(self.snapshot_paths) == 4
            and self.preview_vendor_path is not None
            and self.runtime_error is None
            and self.destroyed_after_run
        )

    @property
    def repairable(self) -> bool:
        """只有真正加载工程的 snapshot 命令失败才允许修复工程。"""

        failed = self.failed_tool
        return (
            failed is not None
            and failed.name == "snapshot"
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


def format_review_failure(result: SandboxReviewResult) -> str:
    """把工具失败压缩成可以写回工作流的短消息。"""

    failed = result.failed_tool
    if failed is None:
        if result.runtime_error:
            return f"审核沙箱运行失败：{result.runtime_error}"
        return "审核产物不完整，请查看沙箱报告。"
    detail = (failed.stderr or failed.stdout or "命令没有返回可读日志").strip()
    if len(detail) > 2_000:
        detail = detail[:1_000] + "\n... 日志已截断 ...\n" + detail[-1_000:]
    return (
        f"沙箱工具 {failed.name} 执行失败" f"（exit_code={failed.exit_code}）：{detail}"
    )


def _validate_project_root(
    project_root: Path,
    attempt: int,
) -> tuple[Path, Path, Path, Path]:
    """确保输入就是某个业务任务的 video-project。"""

    if project_root.is_symlink():
        raise ValueError("拒绝上传符号链接视频工程")
    project_root = project_root.resolve()
    run_root = project_root.parent
    if (
        project_root.name != "video-project"
        or run_root.parent != RUNS_ROOT.resolve()
        or not RUN_ID_PATTERN.fullmatch(run_root.name)
    ):
        raise ValueError("只允许上传当前任务的 video-project")
    if not project_root.is_dir():
        raise FileNotFoundError(f"视频工程目录不存在：{project_root}")
    if attempt < 1:
        raise ValueError("审核沙箱尝试次数必须大于 0")
    return (
        project_root,
        run_root / "reports" / f"sandbox-review-attempt-{attempt}.json",
        run_root / "review",
        project_root / "vendor" / "gsap.min.js",
    )


def _is_allowed_file(relative: Path) -> bool:
    """使用工程契约白名单，避免把密钥或其他运行目录带入沙箱。"""

    parts = relative.parts
    if len(parts) == 1:
        return relative.name in ROOT_UPLOAD_FILES
    if len(parts) == 2 and parts[0] == "compositions":
        return relative.suffix == ".html" or relative.name.endswith(".motion.json")
    if len(parts) == 3 and parts[:2] == ("assets", "audio"):
        return relative.suffix.lower() == ".wav"
    return False


def collect_project_files(project_root: Path) -> list[WriteEntry]:
    """把当前任务工程转换为 OpenSandbox 批量写入条目。"""

    entries: list[WriteEntry] = []
    for local_path in sorted(project_root.rglob("*")):
        if local_path.is_symlink():
            raise ValueError(f"视频工程不得包含符号链接：{local_path.name}")
        if not local_path.is_file():
            continue
        relative = local_path.relative_to(project_root)
        if not _is_allowed_file(relative):
            continue
        remote = SANDBOX_PROJECT_ROOT.joinpath(*relative.parts)
        entries.append(
            WriteEntry(path=str(remote), data=local_path.read_bytes(), mode=644)
        )
    if not entries:
        raise ValueError("视频工程中没有可上传文件")
    return entries


def _directory_entries(files: list[WriteEntry]) -> list[WriteEntry]:
    """从文件清单推导需要先创建的远程目录。"""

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


def build_review_tools(settings: SandboxSettings) -> tuple[SandboxTool, ...]:
    """审核阶段只允许准备资源和生成截图。"""

    return (
        SandboxTool(
            name="prepare",
            command=(
                "mkdir -p vendor /workspace/review && "
                "cp /opt/course-assets/gsap.min.js vendor/gsap.min.js"
            ),
            timeout_seconds=settings.command_timeout_seconds,
        ),
        SandboxTool(
            name="snapshot",
            command=("hyperframes snapshot --frames 4 --output /workspace/review"),
            timeout_seconds=settings.snapshot_timeout_seconds,
        ),
    )


def _run_tool(sandbox: SandboxSync, tool: SandboxTool) -> SandboxToolResult:
    started_at = monotonic()
    execution = sandbox.commands.run(
        tool.command,
        opts=RunCommandOpts(
            working_directory=str(SANDBOX_PROJECT_ROOT),
            timeout=timedelta(seconds=tool.timeout_seconds),
        ),
    )
    return SandboxToolResult(
        name=tool.name,
        command=tool.command,
        timeout_seconds=tool.timeout_seconds,
        duration_seconds=round(monotonic() - started_at, 3),
        exit_code=execution.exit_code,
        stdout=_join_output(execution.logs.stdout),
        stderr=_join_output(execution.logs.stderr),
    )


def _download_file(
    sandbox: SandboxSync,
    remote_path: PurePosixPath,
    local_path: Path,
) -> str:
    data = sandbox.files.read_bytes(str(remote_path))
    if not data:
        raise RuntimeError(f"沙箱产物为空：{remote_path}")
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(data)
    return str(local_path)


def _download_snapshots(
    sandbox: SandboxSync,
    review_root: Path,
) -> tuple[str, ...]:
    entries = sandbox.files.list_directory(
        DirectoryListEntry(path=str(SANDBOX_REVIEW_ROOT), depth=2)
    )
    remote_paths = sorted(
        PurePosixPath(entry.path)
        for entry in entries
        if PurePosixPath(entry.path).suffix.lower() == ".png"
    )
    if len(remote_paths) != 4:
        raise RuntimeError(f"snapshot 应产生 4 张 PNG，实际得到 {len(remote_paths)} 张")

    review_root.mkdir(parents=True, exist_ok=True)
    for old_path in review_root.glob("frame-*.png"):
        if old_path.is_file() and not old_path.is_symlink():
            old_path.unlink()

    local_paths = []
    for index, remote_path in enumerate(remote_paths, start=1):
        local_path = review_root / f"frame-{index:02d}.png"
        local_paths.append(_download_file(sandbox, remote_path, local_path))
    return tuple(local_paths)


def run_sandbox_review(
    project_root: Path,
    *,
    attempt: int = 1,
) -> SandboxReviewResult:
    """上传当前工程，生成截图并下载证据后销毁沙箱。"""

    (
        project_root,
        review_report_path,
        review_root,
        local_vendor_path,
    ) = _validate_project_root(project_root, attempt)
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
    tool_results: list[SandboxToolResult] = []
    snapshot_paths: tuple[str, ...] = ()
    preview_vendor_path: str | None = None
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
                "operation": "sandbox-review",
                "attempt": str(attempt),
            },
        )
        sandbox_id = sandbox.id
        sandbox.files.create_directories(_directory_entries(files))
        sandbox.files.write_files(files)

        for tool in build_review_tools(settings):
            result = _run_tool(sandbox, tool)
            tool_results.append(result)
            if not result.ok:
                break

        if len(tool_results) == 2 and all(result.ok for result in tool_results):
            preview_vendor_path = _download_file(
                sandbox,
                SANDBOX_GSAP_PATH,
                local_vendor_path,
            )
            snapshot_paths = _download_snapshots(sandbox, review_root)
    except (OSError, RuntimeError, SandboxException) as error:
        runtime_error = str(error)
    finally:
        if sandbox is not None:
            try:
                sandbox.destroy()
                destroyed_after_run = True
            except (OSError, RuntimeError, SandboxException) as error:
                destroy_error = f"销毁审核沙箱失败：{error}"
                runtime_error = (
                    f"{runtime_error}；{destroy_error}"
                    if runtime_error
                    else destroy_error
                )

    return SandboxReviewResult(
        attempt=attempt,
        sandbox_id=sandbox_id,
        image=settings.image,
        project_path=str(project_root),
        remote_project_path=str(SANDBOX_PROJECT_ROOT),
        uploaded_file_count=len(files),
        tools=tuple(tool_results),
        review_report_path=str(review_report_path),
        snapshot_paths=snapshot_paths,
        preview_vendor_path=preview_vendor_path,
        runtime_error=runtime_error,
        destroyed_after_run=destroyed_after_run,
    )
