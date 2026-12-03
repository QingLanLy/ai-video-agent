export const GRAPH_ID = "video_workflow";

export type WorkflowStage =
  | "RECEIVED"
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
  design_source: "default";
};

export type VideoWorkflowState = {
  run_id?: string;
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

export type RunStreamHandlers = {
  onAgentRunId?: (runId: string) => void;
  onState: (state: VideoWorkflowState) => void;
};

type ServerError = { detail?: string };
type StreamEvent = { event: string; data: unknown };

export function createWorkflowInput(script: string): VideoWorkflowInput {
  return {
    script: script.trim(),
    design_source: "default",
  };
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

export async function streamVideoWorkflow(
  input: VideoWorkflowInput,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<VideoWorkflowState> {
  // 浏览器请求同源 /agent-api，Vite 再代理到 localhost:2024。
  // 请求使用无状态 Run，本课不创建可恢复的 Thread。
  const response = await fetch("/agent-api/runs/stream", {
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
  let finalState: VideoWorkflowState = {};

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
        handlers.onAgentRunId?.(streamEvent.data.run_id);
      }
      if (
        streamEvent.event === "values" &&
        streamEvent.data &&
        typeof streamEvent.data === "object"
      ) {
        finalState = streamEvent.data as VideoWorkflowState;
        handlers.onState(finalState);
      }
    }

    if (done) {
      break;
    }
  }

  if (!finalState.stage) {
    throw new Error("Agent Server 没有返回工作流最终状态。");
  }
  return finalState;
}
