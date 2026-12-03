"""不依赖模型的最小 Graph，用来观察 Assistant、Run 与 Thread。

这个文件只负责“工作流怎样执行”：

- DemoInput：客户端可以提交的公开输入；
- DemoContext：Assistant 可以保存并注入的运行预设；
- DemoState：Graph 在各节点之间传递的完整内部状态。

"""

from collections.abc import Mapping
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import interrupt


Mode = Literal["one_shot", "approval"]
Stage = Literal[
    "PLAN_READY",
    "WAITING_FOR_APPROVAL",
    "APPROVED",
    "REJECTED",
    "COMPLETED",
]


class DemoInput(TypedDict):
    """客户端允许提交的公开输入。

    客户端不应该提交 stage、plan 等内部字段；它们必须由
    Graph 自己在执行过程中产生。
    """

    topic: str
    mode: Mode


class DemoContext(TypedDict, total=False):
    """Assistant 可以保存并在运行时注入的配置。

    它不是用户这次提交的业务数据。同一张 Graph 可以通过
    不同 Assistant context 呈现不同的预设效果。
    """

    plan_style: Literal["simple", "detailed"]


class DemoState(TypedDict, total=False):
    """Graph 在节点之间传递的完整状态。"""

    topic: str
    mode: Mode
    plan_style: str
    plan: str
    approved: bool
    comment: str
    result: str
    stage: Stage


def prepare_plan(
    state: DemoState,
    runtime: Runtime[DemoContext],
) -> dict[str, object]:
    """同一张 Graph 根据 Assistant context 生成不同详细程度的方案。"""

    topic = str(state["topic"]).strip()

    # 重点：runtime.context 由当前 Run 使用的 Assistant 注入。
    # 默认 Assistant 没有这份 context，因此回退到 simple。
    # 命名 Assistant 保存 plan_style=detailed，因此会走详细方案分支。
    assistant_context = runtime.context or {}
    plan_style = assistant_context.get("plan_style", "simple")
    if plan_style == "detailed":
        plan = (
            f"围绕“{topic}”制作视频：先用问题开场，"
            "再用两个场景解释核心概念，最后给出一句总结。"
        )
    else:
        plan = f"围绕“{topic}”制作一条简短知识视频。"
    return {
        "topic": topic,
        "plan_style": plan_style,
        "plan": plan,
        "stage": "PLAN_READY",
    }


def route_after_plan(state: DemoState) -> Literal["mark_waiting", "finish"]:
    """一次性任务直接完成，需要确认的任务进入中断分支。"""

    # one_shot 用来演示“一个 Run 直接完成”。
    # approval 用来演示“Run 1 暂停，Run 2 通过 Thread 恢复”。
    return "mark_waiting" if state["mode"] == "approval" else "finish"


def mark_waiting(state: DemoState) -> dict[str, object]:
    """在 interrupt 前写入可观察的等待阶段。"""

    # 先把业务阶段写入 State，再进入 interrupt。
    # 这样前端和 Thread State 都能明确看到“正在等待审批”。
    return {"stage": "WAITING_FOR_APPROVAL"}


def request_approval(state: DemoState) -> dict[str, object]:
    """暂停当前 Run，等待外部客户端在同一 Thread 上恢复。"""

    # 第一次执行到这里时，interrupt() 会让当前 Run 暂停，
    # 并把下面这份数据作为中断信息返回给客户端。
    # 客户端在同一 Thread 上发起新 Run 并提交 Command(resume=...)
    # 以后，interrupt() 才会返回 resume 中携带的审批结果。
    # 更严格地说，恢复时会从 checkpoint 重新进入这个节点，而不是从
    # Python 的“下一行指令”继续。因此真实项目中，interrupt() 之前不应放
    # 不可重复执行的副作用。
    answer = interrupt(
        {
            "question": "是否批准当前视频方案？",
            "plan": state["plan"],
            "response": {"approved": "bool", "comment": "str"},
        }
    )
    if not isinstance(answer, Mapping):
        raise TypeError("恢复数据必须是包含 approved 和 comment 的对象")
    approved = bool(answer.get("approved"))
    return {
        "approved": approved,
        "comment": str(answer.get("comment", "")),
        "stage": "APPROVED" if approved else "REJECTED",
    }


def finish(state: DemoState) -> dict[str, object]:
    """生成便于观察的最终结果。"""

    if state["mode"] == "approval" and not state.get("approved", False):
        return {
            "result": f"方案未通过：{state.get('comment', '未填写原因')}",
            "stage": "REJECTED",
        }
    return {
        "result": f"已确认方案：{state['plan']}",
        "stage": "COMPLETED",
    }


def build_graph(checkpointer: Any | None = None):
    """实验 Graph；Agent Server 会提供持久化 Checkpoint。"""

    # 三种 Schema 的边界：
    #   DemoState   -> Graph 内部完整状态
    #   DemoInput   -> 外部客户端可提交的字段
    #   DemoContext -> Assistant 在运行时注入的预设
    builder = StateGraph(
        DemoState,
        input_schema=DemoInput,
        context_schema=DemoContext,
    )
    # 先注册节点，再用边和条件边描述执行顺序。
    builder.add_node("prepare_plan", prepare_plan)
    builder.add_node("mark_waiting", mark_waiting)
    builder.add_node("request_approval", request_approval)
    builder.add_node("finish", finish)

    builder.add_edge(START, "prepare_plan")
    builder.add_conditional_edges(
        "prepare_plan",
        route_after_plan,
        {
            "mark_waiting": "mark_waiting",
            "finish": "finish",
        },
    )
    builder.add_edge("mark_waiting", "request_approval")
    builder.add_edge("request_approval", "finish")
    builder.add_edge("finish", END)
    # 单元测试会传入 MemorySaver，模拟 Thread checkpoint。
    # 通过 Agent Server 运行时，服务端会接管 checkpoint 持久化。
    return builder.compile(checkpointer=checkpointer)


# langgraph.json 导入的就是这个模块级变量。
# 它是“可被 Agent Server 加载的 Graph”，不代表任务已经开始执行。
graph = build_graph()
