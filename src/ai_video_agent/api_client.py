"""通过 LangGraph SDK 提交无状态视频任务，并读取阶段变化。"""

import argparse
import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from langgraph_sdk import get_client
from langgraph_sdk.errors import LangGraphError
from pydantic import ValidationError

from ai_video_agent.config.settings import (
    AgentServerSettings,
    load_agent_server_settings,
)
from ai_video_agent.domain.schemas import VideoWorkflowInput


DEFAULT_SCRIPT = (
    "一个可观察的 Agent 工作流，会把任务拆成明确阶段。"
    "客户端只提交公开输入，服务端生成独立运行目录，"
    "后续节点再依次保存脚本、规划场景并生成视频工程。"
)


@dataclass(frozen=True)
class WorkflowReport:
    """客户端为课堂展示汇总的一次运行。"""

    agent_run_id: str
    stages: tuple[str, ...]
    final_state: dict[str, Any]


async def submit_video_workflow(
    workflow_input: VideoWorkflowInput,
    *,
    settings: AgentServerSettings,
    client: Any | None = None,
) -> WorkflowReport:
    """选中服务端中的业务图，并读取 values 流。"""

    api = client or get_client(
        url=settings.url,
        timeout=settings.timeout_seconds,
    )
    await api.assistants.get_graph(settings.graph_id)

    run_metadata: dict[str, str | None] = {}
    stages: list[str] = []
    final_state: dict[str, Any] = {}

    def remember_run(metadata: Mapping[str, object]) -> None:
        run_metadata["run_id"] = str(metadata["run_id"])
        thread_id = metadata.get("thread_id")
        run_metadata["thread_id"] = str(thread_id) if thread_id else None

    async for chunk in api.runs.stream(
        thread_id=None,
        assistant_id=settings.graph_id,
        input=workflow_input.model_dump(),
        stream_mode="values",
        on_run_created=remember_run,
    ):
        if chunk.event != "values" or not isinstance(chunk.data, Mapping):
            continue
        final_state = dict(chunk.data)
        stage = final_state.get("stage")
        if isinstance(stage, str) and (not stages or stages[-1] != stage):
            stages.append(stage)
            print(f"[阶段] {stage}")

    agent_run_id = run_metadata.get("run_id")
    if not isinstance(agent_run_id, str) or not agent_run_id:
        raise RuntimeError("Agent Server 没有返回 Run ID。")
    if not final_state:
        raise RuntimeError("Agent Server 没有返回可读取的最终状态。")

    return WorkflowReport(
        agent_run_id=agent_run_id,
        stages=tuple(stages),
        final_state=final_state,
    )


async def async_main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", default=DEFAULT_SCRIPT, help="最终中文口播稿")
    args = parser.parse_args()

    try:
        settings = load_agent_server_settings()
        workflow_input = VideoWorkflowInput(script=args.script)
        report = await submit_video_workflow(workflow_input, settings=settings)
    except ValidationError as error:
        print("输入校验失败：")
        for item in error.errors():
            print(f"- {item['loc'][0]}：{item['msg']}")
        raise SystemExit(1) from None
    except (LangGraphError, RuntimeError) as error:
        raise SystemExit(f"Agent Server 调用失败：{error}") from None

    result = report.final_state
    print(f"Agent Server Run ID：{report.agent_run_id}")
    print(f"业务 Run ID：{result.get('run_id')}")
    print("可恢复 Thread：本课未创建")
    print(f"阶段轨迹：{' -> '.join(report.stages)}")
    print(f"最终阶段：{result.get('stage')}")
    print(f"任务目录：{result.get('project_state_path')}")

    if result.get("stage") != "COMPLETED":
        for message in result.get("errors") or ["服务端未返回具体错误。"]:
            print(f"- {message}")
        raise SystemExit(1)


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
