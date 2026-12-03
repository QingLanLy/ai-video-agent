"""通过 LangGraph SDK 创建 Thread，并观察设计选择中断。"""

import argparse
import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
import json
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
    "客户端创建持久化 Thread，服务端先保存脚本和等待状态，"
    "用户完成设计选择以后，昂贵的生成节点才会继续执行。"
)


@dataclass(frozen=True)
class PausedWorkflowReport:
    """第一次 Run 暂停后需要观察的服务端资源。"""

    thread_id: str
    agent_run_id: str
    stages: tuple[str, ...]
    final_state: dict[str, Any]
    thread: dict[str, Any]
    thread_state: dict[str, Any]
    runs: tuple[dict[str, Any], ...]


def _require_mapping(value: object, message: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise RuntimeError(message)
    return dict(value)


async def submit_video_workflow(
    workflow_input: VideoWorkflowInput,
    *,
    settings: AgentServerSettings,
    client: Any | None = None,
) -> PausedWorkflowReport:
    """创建 Thread，让第一次 Run 执行到 interrupt，再读取 Checkpoint。"""

    api = client or get_client(
        url=settings.url,
        timeout=settings.timeout_seconds,
    )
    await api.assistants.get_graph(settings.graph_id)

    thread = await api.threads.create(
        graph_id=settings.graph_id,
        metadata={
            "__name__": "等待设计选择",
            "workflow_stage": "design_selection",
        },
    )
    thread_data = _require_mapping(
        thread,
        "Agent Server 创建 Thread 后没有返回可读取的资源。",
    )
    thread_id = thread_data.get("thread_id")
    if not isinstance(thread_id, str) or not thread_id:
        raise RuntimeError("Agent Server 创建 Thread 后没有返回 thread_id。")

    run_metadata: dict[str, str] = {}
    stages: list[str] = []
    final_state: dict[str, Any] = {}

    def remember_run(metadata: Mapping[str, object]) -> None:
        run_id = metadata.get("run_id")
        if isinstance(run_id, str):
            run_metadata["run_id"] = run_id

    async for chunk in api.runs.stream(
        thread_id=thread_id,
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

    current_thread = _require_mapping(
        await api.threads.get(thread_id),
        "Agent Server 没有返回 Thread 资源。",
    )
    thread_state = _require_mapping(
        await api.threads.get_state(thread_id),
        "Agent Server 没有返回 Thread 的最新 Checkpoint。",
    )
    run_items = await api.runs.list(thread_id, limit=10)
    if not isinstance(run_items, list) or not all(
        isinstance(item, Mapping) for item in run_items
    ):
        raise RuntimeError("Agent Server 没有返回可读取的 Run 列表。")

    persisted_values = thread_state.get("values")
    if isinstance(persisted_values, Mapping):
        final_state = dict(persisted_values)

    agent_run_id = run_metadata.get("run_id")
    if not agent_run_id:
        raise RuntimeError("Agent Server 没有返回 Run ID。")
    if final_state.get("stage") != "WAITING_FOR_DESIGN":
        raise RuntimeError("工作流没有停在 WAITING_FOR_DESIGN。")
    if not thread_state.get("interrupts"):
        raise RuntimeError("Thread State 中没有设计选择中断。")

    return PausedWorkflowReport(
        thread_id=thread_id,
        agent_run_id=agent_run_id,
        stages=tuple(stages),
        final_state=final_state,
        thread=current_thread,
        thread_state=thread_state,
        runs=tuple(dict(item) for item in run_items),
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

    checkpoint = report.thread_state.get("checkpoint")
    checkpoint_data = checkpoint if isinstance(checkpoint, Mapping) else {}
    next_nodes = report.thread_state.get("next") or []
    interrupts = report.thread_state.get("interrupts") or []

    print(f"Agent Server Run ID：{report.agent_run_id}")
    print(f"Thread ID：{report.thread_id}")
    print(f"业务 Run ID：{report.final_state.get('run_id')}")
    print(f"Thread 状态：{report.thread.get('status')}")
    print(f"业务阶段：{report.final_state.get('stage')}")
    print(f"阶段轨迹：{' -> '.join(report.stages)}")
    print(f"最新 Checkpoint ID：{checkpoint_data.get('checkpoint_id')}")
    print(f"待继续节点：{', '.join(map(str, next_nodes)) or '无'}")
    print(f"该 Thread 已有 Run 数：{len(report.runs)}")

    first_interrupt = interrupts[0]
    if isinstance(first_interrupt, Mapping):
        print("设计中断载荷：")
        print(
            json.dumps(
                first_interrupt.get("value"),
                ensure_ascii=False,
                indent=2,
            )
        )

    print("当前客户端只读取暂停状态，不提交设计答案。")
    print("请保留 Thread ID，下一阶段将在同一个 Thread 上恢复运行。")


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
