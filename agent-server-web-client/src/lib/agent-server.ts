export const GRAPH_ID = "video_workflow";

export type WorkflowStage =
  | "RECEIVED"
  | "WAITING_FOR_DESIGN"
  | "DESIGN_READY"
  | "SPEC_READY"
  | "BUILDING"
  | "PROJECT_READY"
  | "VALIDATING"
  | "RENDERING"
  | "COMPLETED"
  | "FAILED";

export type VideoWorkflowInput = {
  script: string;
};

export type VideoWorkflowState = {
  thread_id?: string;
  run_id?: string;
  design_source?: "pending" | "default" | "custom";
  stage?: WorkflowStage;
  script_path?: string | null;
  video_spec_path?: string | null;
  project_path?: string | null;
  project_state_path?: string | null;
  output_path?: string | null;
  scene_count?: number;
  errors?: string[];
  [key: string]: unknown;
};

export type DesignChoiceOption = {
  value: "default" | "custom";
  label: string;
  description: string;
};

export type DesignInterruptPayload = {
  kind: "design_choice";
  version: 1;
  question: string;
  options: DesignChoiceOption[];
  instruction: string;
};

export type InterruptRecord = {
  value?: unknown;
  id?: string;
};

export type PausedWorkflowReport = {
  threadId: string;
  agentRunId?: string;
  state: VideoWorkflowState;
  next: string[];
  interrupts: InterruptRecord[];
};

export type RunStreamHandlers = {
  onState: (state: VideoWorkflowState) => void;
};

type ServerError = { detail?: string };
type StreamEvent = { event: string; data: unknown };
type ThreadResource = { thread_id?: string; detail?: string };
type ThreadStateResponse = {
  values?: VideoWorkflowState;
  next?: string[];
  interrupts?: InterruptRecord[];
  detail?: string;
};

export function createWorkflowInput(script: string): VideoWorkflowInput {
  return { script: script.trim() };
}

function parseEventBlock(block: string): StreamEvent | null {
  let event = "message";
  const dataLines: string[] = [];

  for (const line of block.split(/\r?\n/)) {
    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice("data:".length).trimStart());
    }
  }

  if (dataLines.length === 0) {
    return null;
  }
  const rawData = dataLines.join("\n");
  return {
    event,
    data: rawData === "null" ? null : JSON.parse(rawData),
  };
}

function readErrorDetail(value: unknown): string | undefined {
  if (!value || typeof value !== "object" || !("detail" in value)) {
    return undefined;
  }
  const detail = (value as ServerError).detail;
  return typeof detail === "string" ? detail : undefined;
}

function isDesignInterrupt(value: unknown): value is DesignInterruptPayload {
  return Boolean(
    value &&
      typeof value === "object" &&
      "kind" in value &&
      value.kind === "design_choice" &&
      "version" in value &&
      value.version === 1 &&
      "question" in value &&
      typeof value.question === "string" &&
      "options" in value &&
      Array.isArray(value.options),
  );
}

export function findDesignInterrupt(
  interrupts: InterruptRecord[],
): DesignInterruptPayload | null {
  for (const item of interrupts) {
    if (isDesignInterrupt(item.value)) {
      return item.value;
    }
  }
  return null;
}

async function createThread(): Promise<string> {
  const response = await fetch("/agent-api/threads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      graph_id: GRAPH_ID,
      metadata: {
        __name__: "等待设计选择",
        workflow_stage: "design_selection",
      },
    }),
  });
  const data = (await response.json().catch(() => null)) as ThreadResource | null;
  if (!response.ok || !data?.thread_id) {
    throw new Error(
      data?.detail || `Agent Server 创建 Thread 失败：HTTP ${response.status}`,
    );
  }
  return data.thread_id;
}

async function readThreadState(threadId: string): Promise<ThreadStateResponse> {
  const response = await fetch(`/agent-api/threads/${threadId}/state`);
  const data = (await response.json().catch(() => null)) as
    | ThreadStateResponse
    | null;
  if (!response.ok || !data) {
    throw new Error(
      data?.detail || `Agent Server 读取 Thread State 失败：HTTP ${response.status}`,
    );
  }
  return data;
}

export async function streamVideoWorkflow(
  input: VideoWorkflowInput,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<PausedWorkflowReport> {
  const threadId = await createThread();
  const response = await fetch(`/agent-api/threads/${threadId}/runs/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      assistant_id: GRAPH_ID,
      input,
      stream_mode: "values",
      metadata: { frontend_task_id: frontendTaskId },
      on_disconnect: "continue",
    }),
  });

  if (!response.ok) {
    const data = (await response.json().catch(() => null)) as unknown;
    throw new Error(
      readErrorDetail(data) ||
        `Agent Server 返回 HTTP ${response.status}，请检查 Server 终端。`,
    );
  }
  if (!response.body) {
    throw new Error("Agent Server 没有返回可读取的事件流。");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let agentRunId: string | undefined;

  while (true) {
    const { done, value } = await reader.read();
    buffer += decoder.decode(value, { stream: !done }).replaceAll("\r\n", "\n");

    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    if (done && buffer.trim()) {
      blocks.push(buffer);
      buffer = "";
    }

    for (const block of blocks) {
      const streamEvent = parseEventBlock(block);
      if (!streamEvent) {
        continue;
      }
      if (
        streamEvent.event === "metadata" &&
        streamEvent.data &&
        typeof streamEvent.data === "object" &&
        "run_id" in streamEvent.data &&
        typeof streamEvent.data.run_id === "string"
      ) {
        agentRunId = streamEvent.data.run_id;
      }
      if (
        streamEvent.event === "values" &&
        streamEvent.data &&
        typeof streamEvent.data === "object"
      ) {
        handlers.onState(streamEvent.data as VideoWorkflowState);
      }
    }
    if (done) {
      break;
    }
  }

  const threadState = await readThreadState(threadId);
  const state = threadState.values ?? {};
  const interrupts = threadState.interrupts ?? [];
  if (state.stage !== "WAITING_FOR_DESIGN" || !findDesignInterrupt(interrupts)) {
    throw new Error("工作流没有在设计选择处正确暂停。");
  }

  handlers.onState(state);
  return {
    threadId,
    agentRunId,
    state,
    next: threadState.next ?? [],
    interrupts,
  };
}
