export const GRAPH_ID = "video_workflow";

export type WorkflowStage =
  | "RECEIVED"
  | "WAITING_FOR_DESIGN"
  | "DESIGN_READY"
  | "SPEC_READY"
  | "AUDIO_READY"
  | "BUILDING"
  | "PROJECT_READY"
  | "VALIDATING"
  | "REVIEWING"
  | "REVIEW_READY"
  | "COMPLETED"
  | "FAILED";

export type VideoWorkflowInput = { script: string };

export type VideoWorkflowState = {
  thread_id?: string;
  run_id?: string;
  design_source?: "pending" | "default" | "custom";
  stage?: WorkflowStage;
  script_path?: string | null;
  design_path?: string | null;
  video_spec_path?: string | null;
  audio_manifest_path?: string | null;
  audio_paths?: string[];
  project_path?: string | null;
  project_state_path?: string | null;
  output_path?: string | null;
  scene_count?: number;
  timeline_duration_seconds?: number;
  errors?: string[];
  [key: string]: unknown;
};

export type DesignChoiceResponse =
  | { design_source: "default" }
  | { design_source: "custom"; design_markdown: string };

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
  response_schema: Record<string, unknown>;
};

export type InterruptRecord = { value?: unknown; id?: string };

export type WorkflowReport = {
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
  if (dataLines.length === 0) return null;
  const rawData = dataLines.join("\n");
  return { event, data: rawData === "null" ? null : JSON.parse(rawData) };
}

function readErrorDetail(value: unknown): string | undefined {
  if (!value || typeof value !== "object" || !("detail" in value)) return undefined;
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
    if (isDesignInterrupt(item.value)) return item.value;
  }
  return null;
}

async function createThread(): Promise<string> {
  const response = await fetch("/agent-api/threads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      graph_id: GRAPH_ID,
      metadata: { __name__: "视频生成", workflow_stage: "design_selection" },
    }),
  });
  const data = (await response.json().catch(() => null)) as ThreadResource | null;
  if (!response.ok || !data?.thread_id) {
    throw new Error(data?.detail || `Agent Server 创建 Thread 失败：HTTP ${response.status}`);
  }
  return data.thread_id;
}

async function readThreadState(threadId: string): Promise<ThreadStateResponse> {
  const response = await fetch(`/agent-api/threads/${threadId}/state`);
  const data = (await response.json().catch(() => null)) as ThreadStateResponse | null;
  if (!response.ok || !data) {
    throw new Error(data?.detail || `Agent Server 读取 Thread State 失败：HTTP ${response.status}`);
  }
  return data;
}

async function streamRun(
  threadId: string,
  body: Record<string, unknown>,
  handlers: RunStreamHandlers,
): Promise<WorkflowReport> {
  const response = await fetch(`/agent-api/threads/${threadId}/runs/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      assistant_id: GRAPH_ID,
      stream_mode: "values",
      on_disconnect: "continue",
      ...body,
    }),
  });
  if (!response.ok) {
    const data = (await response.json().catch(() => null)) as unknown;
    throw new Error(
      readErrorDetail(data) ||
        `Agent Server 返回 HTTP ${response.status}，请检查 Server 终端。`,
    );
  }
  if (!response.body) throw new Error("Agent Server 没有返回可读取的事件流。");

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
      if (!streamEvent) continue;
      if (streamEvent.event === "error") {
        throw new Error(readErrorDetail(streamEvent.data) || "Agent Server 运行失败。");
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
    if (done) break;
  }

  const threadState = await readThreadState(threadId);
  const state = threadState.values ?? {};
  handlers.onState(state);
  return {
    threadId,
    agentRunId,
    state,
    next: threadState.next ?? [],
    interrupts: threadState.interrupts ?? [],
  };
}

export async function streamVideoWorkflow(
  input: VideoWorkflowInput,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<WorkflowReport> {
  const threadId = await createThread();
  const report = await streamRun(
    threadId,
    { input, metadata: { frontend_task_id: frontendTaskId } },
    handlers,
  );
  if (
    report.state.stage !== "WAITING_FOR_DESIGN" ||
    !findDesignInterrupt(report.interrupts)
  ) {
    throw new Error("工作流没有在设计选择处正确暂停。");
  }
  return report;
}

export async function resumeVideoWorkflow(
  threadId: string,
  choice: DesignChoiceResponse,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<WorkflowReport> {
  if (choice.design_source === "custom" && !choice.design_markdown.trim()) {
    throw new Error("自定义设计不能为空。");
  }
  const report = await streamRun(
    threadId,
    {
      command: { resume: choice },
      metadata: { frontend_task_id: frontendTaskId, resumed: true },
    },
    handlers,
  );
  if (report.state.stage !== "REVIEW_READY" && report.state.stage !== "FAILED") {
    throw new Error("恢复后的工作流没有进入终态。");
  }
  return report;
}
