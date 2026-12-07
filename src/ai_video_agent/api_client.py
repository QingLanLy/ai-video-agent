"""通过 LangGraph SDK 创建 Thread，再在同一 Thread 上回答并恢复。"""

import argparse
import asyncio
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph_sdk import get_client
from langgraph_sdk.errors import LangGraphError
from pydantic import ValidationError

from ai_video_agent.config.settings import (
    AgentServerSettings,
    load_agent_server_settings,
)
from ai_video_agent.domain.design_choice import DesignChoiceResponse
from ai_video_agent.domain.schemas import VideoWorkflowInput
from ai_video_agent.domain.video_review import ReviewDecisionResponse

DEFAULT_SCRIPT = (
    "一个可观察的 Agent 工作流，会把任务拆成明确阶段。"
    "客户端创建持久化 Thread，服务端先保存脚本并等待设计答案，"
    "然后在同一 Thread 上恢复后续节点。"
)


@dataclass(frozen=True)
class WorkflowReport:
    """一次新建或恢复 Run 后的服务端资源。"""

    thread_id: str
    agent_run_id: str
    stages: tuple[str, ...]
    final_state: dict[str, Any]
    thread_state: dict[str, Any]
    runs: tuple[dict[str, Any], ...]


def _require_mapping(value: object, message: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise RuntimeError(message)
    return dict(value)


async def _stream_run(
    api: Any,
    *,
    thread_id: str,
    graph_id: str,
    input_value: dict[str, object] | None = None,
    command: dict[str, object] | None = None,
) -> tuple[str, tuple[str, ...], dict[str, Any]]:
    """消费一次 Agent Server Run 的 values 事件。"""

    run_metadata: dict[str, str] = {}
    stages: list[str] = []
    final_state: dict[str, Any] = {}

    def remember_run(metadata: Mapping[str, object]) -> None:
        run_id = metadata.get("run_id")
        if isinstance(run_id, str):
            run_metadata["run_id"] = run_id

    kwargs: dict[str, object] = {
        "thread_id": thread_id,
        "assistant_id": graph_id,
        "stream_mode": "values",
        "on_run_created": remember_run,
    }
    if input_value is not None:
        kwargs["input"] = input_value
    if command is not None:
        kwargs["command"] = command

    async for chunk in api.runs.stream(**kwargs):
        if chunk.event != "values" or not isinstance(chunk.data, Mapping):
            continue
        final_state = dict(chunk.data)
        stage = final_state.get("stage")
        if isinstance(stage, str) and (not stages or stages[-1] != stage):
            stages.append(stage)
            print(f"[阶段] {stage}")

    agent_run_id = run_metadata.get("run_id")
    if not agent_run_id:
        raise RuntimeError("Agent Server 没有返回 Run ID。")
    return agent_run_id, tuple(stages), final_state


async def _read_report(
    api: Any,
    *,
    thread_id: str,
    agent_run_id: str,
    stages: tuple[str, ...],
    final_state: dict[str, Any],
) -> WorkflowReport:
    thread_state = _require_mapping(
        await api.threads.get_state(thread_id),
        "Agent Server 没有返回 Thread 的最新 Checkpoint。",
    )
    persisted_values = thread_state.get("values")
    if isinstance(persisted_values, Mapping):
        final_state = dict(persisted_values)

    run_items = await api.runs.list(thread_id, limit=10)
    if not isinstance(run_items, list) or not all(
        isinstance(item, Mapping) for item in run_items
    ):
        raise RuntimeError("Agent Server 没有返回可读取的 Run 列表。")
    return WorkflowReport(
        thread_id=thread_id,
        agent_run_id=agent_run_id,
        stages=stages,
        final_state=final_state,
        thread_state=thread_state,
        runs=tuple(dict(item) for item in run_items),
    )


async def submit_video_workflow(
    workflow_input: VideoWorkflowInput,
    *,
    settings: AgentServerSettings,
    client: Any | None = None,
) -> WorkflowReport:
    """创建 Thread，让第一次 Run 执行到 interrupt。"""

    api = client or get_client(url=settings.url, timeout=settings.timeout_seconds)
    await api.assistants.get_graph(settings.graph_id)
    thread = _require_mapping(
        await api.threads.create(
            graph_id=settings.graph_id,
            metadata={"__name__": "视频生成", "workflow_stage": "design_selection"},
        ),
        "Agent Server 创建 Thread 后没有返回可读取的资源。",
    )
    thread_id = thread.get("thread_id")
    if not isinstance(thread_id, str) or not thread_id:
        raise RuntimeError("Agent Server 创建 Thread 后没有返回 thread_id。")

    run_id, stages, final_state = await _stream_run(
        api,
        thread_id=thread_id,
        graph_id=settings.graph_id,
        input_value=workflow_input.model_dump(),
    )
    report = await _read_report(
        api,
        thread_id=thread_id,
        agent_run_id=run_id,
        stages=stages,
        final_state=final_state,
    )
    if report.final_state.get("stage") != "WAITING_FOR_DESIGN":
        raise RuntimeError("工作流没有停在 WAITING_FOR_DESIGN。")
    if not report.thread_state.get("interrupts"):
        raise RuntimeError("Thread State 中没有设计选择中断。")
    return report


async def resume_design_workflow(
    thread_id: str,
    choice: DesignChoiceResponse,
    *,
    settings: AgentServerSettings,
    client: Any | None = None,
) -> WorkflowReport:
    """提交设计选择，让原 Thread 继续运行到视频审核。"""

    api = client or get_client(url=settings.url, timeout=settings.timeout_seconds)
    run_id, stages, final_state = await _stream_run(
        api,
        thread_id=thread_id,
        graph_id=settings.graph_id,
        command={"resume": choice.model_dump(exclude_none=True)},
    )
    report = await _read_report(
        api,
        thread_id=thread_id,
        agent_run_id=run_id,
        stages=stages,
        final_state=final_state,
    )
    if report.final_state.get("stage") not in {"WAITING_FOR_REVIEW", "FAILED"}:
        raise RuntimeError("设计选择后工作流没有进入视频审核。")
    if report.final_state.get(
        "stage"
    ) == "WAITING_FOR_REVIEW" and not report.thread_state.get("interrupts"):
        raise RuntimeError("Thread State 中没有视频审核中断。")
    return report


async def resume_review_workflow(
    thread_id: str,
    decision: ReviewDecisionResponse,
    *,
    settings: AgentServerSettings,
    client: Any | None = None,
) -> WorkflowReport:
    """提交审核决定；通过后渲染，全流程最多技术修复两次。"""

    api = client or get_client(url=settings.url, timeout=settings.timeout_seconds)
    run_id, stages, final_state = await _stream_run(
        api,
        thread_id=thread_id,
        graph_id=settings.graph_id,
        command={"resume": decision.model_dump(exclude_none=True)},
    )
    report = await _read_report(
        api,
        thread_id=thread_id,
        agent_run_id=run_id,
        stages=stages,
        final_state=final_state,
    )
    expected = {"WAITING_FOR_REVIEW", "COMPLETED", "FAILED"}
    if report.final_state.get("stage") not in expected:
        raise RuntimeError("审核决定后工作流没有进入预期阶段。")
    return report


async def async_main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--script", default=DEFAULT_SCRIPT, help="最终中文口播稿")
    parser.add_argument(
        "--design-source", choices=("default", "custom"), default="default"
    )
    parser.add_argument(
        "--design-file",
        type=Path,
        help="自定义设计覆盖 Markdown；custom 时必填",
    )
    args = parser.parse_args()

    try:
        design_markdown = (
            args.design_file.read_text(encoding="utf-8") if args.design_file else None
        )
        settings = load_agent_server_settings()
        workflow_input = VideoWorkflowInput(script=args.script)
        choice = DesignChoiceResponse(
            design_source=args.design_source,
            design_markdown=design_markdown,
        )
        paused = await submit_video_workflow(workflow_input, settings=settings)
        business_run_id = paused.final_state.get("run_id")
        print(f"Thread ID：{paused.thread_id}")
        print(f"第一次 Agent Server Run ID：{paused.agent_run_id}")
        print(f"业务 Run ID：{business_run_id}")
        print("已在设计选择处暂停，现在恢复原 Thread……")
        review_pending = await resume_design_workflow(
            paused.thread_id,
            choice,
            settings=settings,
        )
        if review_pending.final_state.get("stage") == "FAILED":
            raise RuntimeError("视频审核材料生成失败。")
        print(f"第二次 Agent Server Run ID：{review_pending.agent_run_id}")
        print(
            "沙箱审核报告："
            f"{review_pending.final_state.get('sandbox_review_report_path')}"
        )
        print(f"审核截图：{review_pending.final_state.get('review_snapshot_paths')}")
        print("已在视频审核处暂停，终端示例选择通过……")
        completed = await resume_review_workflow(
            paused.thread_id,
            ReviewDecisionResponse(decision="approve"),
            settings=settings,
        )
    except (OSError, ValidationError) as error:
        raise SystemExit(f"输入校验失败：{error}") from None
    except (LangGraphError, RuntimeError) as error:
        raise SystemExit(f"Agent Server 调用失败：{error}") from None

    if completed.final_state.get("run_id") != business_run_id:
        raise SystemExit("恢复后业务 Run ID 发生变化。")
    print(f"第三次 Agent Server Run ID：{completed.agent_run_id}")
    print(f"最终阶段：{completed.final_state.get('stage')}")
    print(f"当前 Thread 的 Run 数：{len(completed.runs)}")
    print(f"设计文件：{completed.final_state.get('design_path')}")
    print(f"分镜文件：{completed.final_state.get('video_spec_path')}")
    print(f"音频清单：{completed.final_state.get('audio_manifest_path')}")
    print(f"逐幕音频：{completed.final_state.get('audio_paths')}")
    print(f"视频工程：{completed.final_state.get('project_path')}")
    print(f"审核决定：{completed.final_state.get('review_decision')}")
    print(f"视觉修改次数：{completed.final_state.get('review_count')}")
    print(f"技术修复次数：{completed.final_state.get('repair_count')}")
    print(
        "全部渲染报告：" f"{completed.final_state.get('sandbox_render_report_paths')}"
    )
    print(f"技术失败诊断：{completed.final_state.get('technical_error_paths')}")
    print(f"最终视频：{completed.final_state.get('output_path')}")


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()
