"""通过 Agent Server 真实观察五个核心对象。

这个客户端按固定顺序完成六次观察：

1. 读取 Agent Server 已加载的 Graph；
2. 对比默认 Assistant 和命名 Assistant；
3. 执行一次不使用持久 Thread 的 Run；
4. 显式创建一个 Thread；
5. 创建 Run 1，在 interrupt 处暂停；
6. 创建 Run 2，从同一 Thread 的 checkpoint 恢复。

"""

import asyncio
import os
from collections.abc import Mapping
from typing import Any

from langgraph_sdk import get_client
from langgraph_sdk.errors import LangGraphError


# langgraph.json 中注册的 Graph ID。
GRAPH_ID = "concept_workflow"

# 使用固定 UUID 是为了让实验可重复运行。
# 配合 if_exists="do_nothing"，再次运行时不会重复创建 Assistant。
DETAILED_ASSISTANT_ID = "7d40a7fc-0c0e-4ab5-9f3c-2bb36df68f81"


def require_mapping(value: object, message: str) -> dict[str, Any]:
    """确认 SDK 返回的数据是“键值对象”，并统一转成普通 dict。

    Agent Server SDK 的返回值在类型标注中可能比较宽泛，但后面的代码
    需要使用 `.get()` 读取 assistant_id、thread_id 和 values 等字段。

    因此这个小函数负责两件事：

    1. 如果返回值不是 Mapping，立即用更清楚的业务错误中止实验；
    2. 如果类型正确，复制成普通 dict，让后续代码使用统一类型。

    `message` 由调用方提供，用来说明是哪一步的返回数据不符合预期。
    """

    if not isinstance(value, Mapping):
        raise RuntimeError(message)
    return dict(value)


async def stream_run(
    api: Any,
    *,
    thread_id: str | None,
    assistant_id: str,
    input_value: dict[str, object] | None = None,
    command: dict[str, object] | None = None,
) -> tuple[str, dict[str, Any]]:
    """创建一次 Run，返回 Agent Server Run ID 和最后一份 values State。"""

    metadata: dict[str, str] = {}
    final_state: dict[str, Any] = {}

    def remember_run(value: Mapping[str, object]) -> None:
        # on_run_created 在 Run 创建后立即回调。
        # 这里保存的是 Agent Server Run ID，不是视频项目的业务 run_id。
        run_id = value.get("run_id")
        if isinstance(run_id, str):
            metadata["run_id"] = run_id

    # input 和 command 代表两种不同的 Run：
    #   input   -> 从业务输入开始一次执行；
    #   command -> 使用 resume 数据恢复已中断的 Thread。
    kwargs: dict[str, object] = {
        "thread_id": thread_id,
        "assistant_id": assistant_id,
        "stream_mode": "values",
        "on_run_created": remember_run,
    }
    if input_value is not None:
        kwargs["input"] = input_value
    if command is not None:
        kwargs["command"] = command

    # values 事件携带当前完整 State。
    # 这里不断覆盖 final_state，循环结束后留下最后一份 State。
    async for chunk in api.runs.stream(**kwargs):
        if chunk.event == "values" and isinstance(chunk.data, Mapping):
            final_state = dict(chunk.data)

    run_id = metadata.get("run_id")
    if not run_id:
        raise RuntimeError("Agent Server 没有返回 Run ID")
    return run_id, final_state


async def wait_for_stateless_run(
    api: Any,
    *,
    assistant_id: str,
    input_value: dict[str, object],
) -> tuple[str, dict[str, Any]]:
    """执行一次无 Thread 任务，并等待最终输出。"""

    metadata: dict[str, str] = {}

    def remember_run(value: Mapping[str, object]) -> None:
        run_id = value.get("run_id")
        if isinstance(run_id, str):
            metadata["run_id"] = run_id

    # thread_id=None 表示这次实验不使用可持续恢复的 Thread。
    # runs.wait() 会等到 Graph 执行完成，直接返回最终输出。
    output = await api.runs.wait(
        thread_id=None,
        assistant_id=assistant_id,
        input=input_value,
        on_run_created=remember_run,
    )
    run_id = metadata.get("run_id")
    if not run_id:
        raise RuntimeError("Agent Server 没有返回 Run ID")
    return run_id, require_mapping(output, "无状态 Run 没有返回最终输出")


async def async_main() -> None:
    server_url = os.getenv("AGENT_SERVER_URL", "http://127.0.0.1:2024")

    # SDK 客户端只和 Agent Server 通信，它不直接导入 graph.py。
    api = get_client(url=server_url)

    # ------------------------------------------------------------------
    # 观察 1：Graph
    # ------------------------------------------------------------------
    # 这个请求只是查看 Graph 结构，不会创建 Run。
    graph_info = await api.assistants.get_graph(GRAPH_ID)
    node_names = [str(item.get("id")) for item in graph_info.get("nodes", [])]
    print("\n=== 1. Graph：服务端已经加载工作流定义 ===")
    print(f"Graph ID：{GRAPH_ID}")
    print(f"节点：{', '.join(node_names)}")

    # ------------------------------------------------------------------
    # 观察 2：Assistant
    # ------------------------------------------------------------------
    # Graph 注册后会有默认 Assistant。先查询它，再创建一个
    # context 不同的命名 Assistant，便于对比“同图不同预设”。
    default_candidates = await api.assistants.search(graph_id=GRAPH_ID, limit=20)
    if not default_candidates:
        raise RuntimeError("没有找到 Graph 的默认 Assistant")
    default_assistant = require_mapping(
        default_candidates[0],
        "默认 Assistant 记录无法读取",
    )
    detailed_assistant = require_mapping(
        await api.assistants.create(
            graph_id=GRAPH_ID,
            assistant_id=DETAILED_ASSISTANT_ID,
            name="详细方案 Assistant",
            # 这份 context 会在 Run 执行时注入 runtime.context。
            context={"plan_style": "detailed"},
            metadata={"purpose": "five-concepts-demo"},
            # 保证实验可以反复运行，而不会因 Assistant 已存在而报错。
            if_exists="do_nothing",
        ),
        "命名 Assistant 创建失败",
    )
    print("\n=== 2. Assistant：同一张 Graph 的两份配置记录 ===")
    print(
        "默认 Assistant："
        f"{default_assistant.get('assistant_id')} -> {default_assistant.get('graph_id')}"
    )
    print(
        "命名 Assistant："
        f"{detailed_assistant.get('assistant_id')} -> "
        f"context={detailed_assistant.get('context')}"
    )

    # ------------------------------------------------------------------
    # 观察 3：一次不使用持久 Thread 的 Run
    # ------------------------------------------------------------------
    # assistant_id 传 Graph ID 时，Agent Server 会使用它的默认 Assistant。
    # 因此这次 Run 会使用 simple 方案。
    stateless_run_id, stateless_state = await wait_for_stateless_run(
        api,
        assistant_id=GRAPH_ID,
        input_value={"topic": "为什么天空是蓝色", "mode": "one_shot"},
    )
    print("\n=== 3. Run：默认 Assistant 的一次无状态执行 ===")
    print(f"Agent Server Run ID：{stateless_run_id}")
    print("Thread ID：None")
    print(f"方案风格：{stateless_state.get('plan_style')}")
    print(f"最终阶段：{stateless_state.get('stage')}")
    print(f"方案：{stateless_state.get('plan')}")

    # ------------------------------------------------------------------
    # 观察 4：Thread
    # ------------------------------------------------------------------
    # Thread 不是用户账号，而是保存 State 和 checkpoint 历史的容器。
    thread = require_mapping(
        await api.threads.create(
            graph_id=GRAPH_ID,
            metadata={"purpose": "approval-demo"},
        ),
        "Thread 创建失败",
    )
    thread_id = thread.get("thread_id")
    if not isinstance(thread_id, str) or not thread_id:
        raise RuntimeError("Agent Server 没有返回 Thread ID")
    print("\n=== 4. Thread：创建可保存 Checkpoint 的任务档案 ===")
    print(f"Thread ID：{thread_id}")

    # ------------------------------------------------------------------
    # 观察 5：Run 1 在 interrupt 处暂停
    # ------------------------------------------------------------------
    # 这次使用命名 Assistant，所以 Graph 能读到 detailed 预设。
    # mode=approval 会让 Graph 进入 request_approval 节点并暂停。
    first_run_id, _ = await stream_run(
        api,
        thread_id=thread_id,
        assistant_id=DETAILED_ASSISTANT_ID,
        input_value={"topic": "为什么天空是蓝色", "mode": "approval"},
    )
    # Run 1 已经结束，但它写入 Thread 的 State 仍然可以读取。
    paused_snapshot = require_mapping(
        await api.threads.get_state(thread_id),
        "无法读取暂停后的 Thread State",
    )
    paused_values = require_mapping(
        paused_snapshot.get("values"),
        "暂停后的 Thread 中没有 State",
    )
    paused_interrupts = paused_snapshot.get("interrupts") or []

    # runs.stream() 遇到 interrupt 时会正常结束事件流，不会把中断当成异常抛出。
    # 因此不能通过 try/except 判断 Run 1 是否中断。真正的证据是：
    #   1. Thread State 的 stage 停在 WAITING_FOR_APPROVAL；
    #   2. Thread Snapshot 的 interrupts 中存在待处理中断。
    if not paused_interrupts:
        raise RuntimeError("Run 1 没有在预期的 interrupt 处暂停")

    print("\n=== 5. Run 1：执行到 interrupt 并写入 Thread ===")
    print(f"第一次 Run ID：{first_run_id}")
    print(f"阶段：{paused_values.get('stage')}")
    print(f"方案风格：{paused_values.get('plan_style')}")
    print(f"Interrupt 数量：{len(paused_interrupts)}")
    print("中断证据：Thread 中存在待处理 interrupt")

    # ------------------------------------------------------------------
    # 观察 6：Run 2 在同一 Thread 上恢复
    # ------------------------------------------------------------------
    # 下面三点合在一起，就是“从中断状态恢复”的代码证据：
    #   1. 仍然使用 Run 1 的 thread_id，因此能读到上次 checkpoint；
    #   2. 没有再传 input_value，因此不是把 Graph 当成新任务从 START 运行；
    #   3. 传入 command.resume，它的值会成为 graph.py 中 interrupt() 的返回值。
    # 请注意：这会创建新 Run，不是重新打开 Run 1。
    second_run_id, _ = await stream_run(
        api,
        thread_id=thread_id,
        assistant_id=DETAILED_ASSISTANT_ID,
        command={
            "resume": {
                "approved": True,
                "comment": "方案清楚，可以继续。",
            }
        },
    )
    # 恢复完成后，再从 Thread 读取最新 State，而不是依赖本地变量。
    completed_snapshot = require_mapping(
        await api.threads.get_state(thread_id),
        "无法读取恢复后的 Thread State",
    )
    completed_values = require_mapping(
        completed_snapshot.get("values"),
        "恢复后的 Thread 中没有 State",
    )
    completed_interrupts = completed_snapshot.get("interrupts") or []

    # 恢复后 interrupts 应该被消费，而且之前生成的 plan 仍保留在 State 中。
    # 如果 Run 2 是一个全新任务，它没有 topic 输入，根本无法重新生成这份方案。
    if completed_interrupts:
        raise RuntimeError("Run 2 完成后仍然存在未处理的 interrupt")
    # 查询该 Thread 的 Run 历史，应该能看到 Run 1 和 Run 2。
    thread_runs = await api.runs.list(thread_id, limit=10)
    print("\n=== 6. Run 2：在同一个 Thread 上恢复 ===")
    print(f"第二次 Run ID：{second_run_id}")
    print(f"Thread ID 仍然是：{thread_id}")
    print("Run 2 重新提交业务 input：False")
    print("Run 2 提交 command.resume：True")
    print(f"恢复后 Interrupt 数量：{len(completed_interrupts)}")
    print(f"恢复前的方案仍然保留：{completed_values.get('plan') == paused_values.get('plan')}")
    print(f"最终阶段：{completed_values.get('stage')}")
    print(f"最终结果：{completed_values.get('result')}")
    print(f"这个 Thread 中的 Run 数量：{len(thread_runs)}")

    print("\n=== 结论 ===")
    print(f"两个 Run ID 不同：{first_run_id != second_run_id}")
    print("两个 Run 共用同一个 Thread：True")
    print("Assistant 提供配置，Run 负责执行，Thread 保存跨 Run 的状态。")


def main() -> None:
    try:
        asyncio.run(async_main())
    except (LangGraphError, RuntimeError) as error:
        raise SystemExit(f"实验失败：{error}") from None


if __name__ == "__main__":
    main()
