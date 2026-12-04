"""创建、探测并销毁一个最小 OpenSandbox 短命沙箱。"""

from dataclasses import asdict, dataclass
from datetime import timedelta

from opensandbox.config import ConnectionConfigSync
from opensandbox.models.execd import RunCommandOpts
from opensandbox.models.sandboxes import NetworkPolicy
from opensandbox.sync.sandbox import SandboxSync

from ai_video_agent.config.settings import load_sandbox_settings

SANDBOX_WORKING_DIRECTORY = "/workspace/video-project"
SANDBOX_PROBE_COMMAND = "node /opt/course/bin/sandbox-probe.mjs"


@dataclass(frozen=True)
class SandboxProbeResult:
    """一次最小生命周期的可观察结果。"""

    sandbox_id: str
    image: str
    command: str
    exit_code: int
    stdout: str
    stderr: str
    network_default_action: str = "deny"
    destroyed_after_run: bool = True

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _join_output(messages: list[object]) -> str:
    """把 OpenSandbox 返回的分段日志合并为普通字符串。"""

    return "".join(
        str(getattr(message, "text", "")) for message in messages
    ).strip()


def run_sandbox_probe() -> SandboxProbeResult:
    """执行创建、固定命令和销毁，不上传业务工程。"""

    settings = load_sandbox_settings()
    connection = ConnectionConfigSync(
        api_key=settings.api_key,
        domain=settings.domain,
        protocol=settings.protocol,
        request_timeout=timedelta(seconds=settings.request_timeout_seconds),
        use_server_proxy=settings.use_server_proxy,
    )

    sandbox: SandboxSync | None = None
    result: SandboxProbeResult | None = None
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
                "operation": "sandbox-probe",
            },
        )
        execution = sandbox.commands.run(
            SANDBOX_PROBE_COMMAND,
            opts=RunCommandOpts(
                working_directory=SANDBOX_WORKING_DIRECTORY,
                timeout=timedelta(seconds=settings.command_timeout_seconds),
            ),
        )
        result = SandboxProbeResult(
            sandbox_id=sandbox.id,
            image=settings.image,
            command=SANDBOX_PROBE_COMMAND,
            exit_code=execution.exit_code,
            stdout=_join_output(execution.logs.stdout),
            stderr=_join_output(execution.logs.stderr),
        )
        if result.exit_code != 0:
            detail = result.stderr or result.stdout or "命令没有返回可读日志"
            raise RuntimeError(
                f"沙箱探测失败（exit_code={result.exit_code}）：{detail}"
            )
    finally:
        # close() 只关闭客户端连接；destroy() 才会销毁远端短命沙箱。
        if sandbox is not None:
            sandbox.destroy()

    if result is None:
        raise RuntimeError("沙箱没有返回探测结果。")
    return result
