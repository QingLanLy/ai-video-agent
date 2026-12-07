export const GRAPH_ID = "video_workflow";

export type WorkflowStage =
  | "RECEIVED"
  | "DRAFTING_SCRIPT"
  | "WAITING_FOR_SCRIPT_CONFIRMATION"
  | "SCRIPT_READY"
  | "WAITING_FOR_DESIGN"
  | "DESIGN_READY"
  | "SPEC_READY"
  | "AUDIO_READY"
  | "BUILDING"
  | "PROJECT_READY"
  | "VALIDATING"
  | "VALIDATION_FAILED"
  | "REVIEWING"
  | "REVIEW_FAILED"
  | "REVIEW_READY"
  | "WAITING_FOR_REVIEW"
  | "REVISING"
  | "APPROVED"
  | "RENDERING"
  | "RENDER_FAILED"
  | "REPAIRING"
  | "RENDERING_RETRY"
  | "COMPLETED"
  | "FAILED";

export type VideoWorkflowInput = { source_text: string };

export type VideoWorkflowState = {
  thread_id?: string;
  run_id?: string;
  source_text?: string;
  draft_script?: string | null;
  draft_script_char_count?: number;
  script?: string;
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
  sandbox_review_report_path?: string | null;
  sandbox_review_report_paths?: string[];
  sandbox_render_report_path?: string | null;
  sandbox_render_report_paths?: string[];
  technical_error_paths?: string[];
  repair_diagnostic_path?: string | null;
  repair_source?: "none" | "validation" | "sandbox_review" | "sandbox_render";
  review_snapshot_paths?: string[];
  review_decision?:
    | "pending"
    | "approve"
    | "request_revision";
  review_feedback?: string | null;
  review_count?: number;
  repair_count?: number;
  review_attempt?: number;
  render_attempt?: number;
  errors?: string[];
  [key: string]: unknown;
};

export type ScriptConfirmationResponse = { script: string };

export type ScriptConfirmationInterruptPayload = {
  kind: "script_confirmation";
  version: 1;
  question: string;
  draft_script: string;
  character_count: number;
  min_characters: 180;
  max_characters: 360;
  instruction: string;
  response_schema: Record<string, unknown>;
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

export type ReviewDecision =
  | "approve"
  | "request_revision";

export type ReviewDecisionResponse =
  | { decision: "approve" }
  | { decision: "request_revision"; feedback: string };

export type ReviewDecisionOption = {
  value: ReviewDecision;
  label: string;
  description: string;
};

export type ReviewInterruptPayload = {
  kind: "video_review";
  version: 1;
  question: string;
  report_path: string;
  snapshot_paths: string[];
  project_path: string;
  review_count: number;
  max_revision_count: 1;
  options: ReviewDecisionOption[];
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

export function createWorkflowInput(sourceText: string): VideoWorkflowInput {
  return { source_text: sourceText.trim() };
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

function isScriptConfirmationInterrupt(
  value: unknown,
): value is ScriptConfirmationInterruptPayload {
  return Boolean(
    value &&
      typeof value === "object" &&
      "kind" in value &&
      value.kind === "script_confirmation" &&
      "version" in value &&
      value.version === 1 &&
      "draft_script" in value &&
      typeof value.draft_script === "string" &&
      "min_characters" in value &&
      value.min_characters === 180 &&
      "max_characters" in value &&
      value.max_characters === 360,
  );
}

function isReviewInterrupt(value: unknown): value is ReviewInterruptPayload {
  return Boolean(
    value &&
      typeof value === "object" &&
      "kind" in value &&
      value.kind === "video_review" &&
      "version" in value &&
      value.version === 1 &&
      "snapshot_paths" in value &&
      Array.isArray(value.snapshot_paths) &&
      value.snapshot_paths.length === 4 &&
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

export function findScriptConfirmationInterrupt(
  interrupts: InterruptRecord[],
): ScriptConfirmationInterruptPayload | null {
  for (const item of interrupts) {
    if (isScriptConfirmationInterrupt(item.value)) return item.value;
  }
  return null;
}

export function findReviewInterrupt(
  interrupts: InterruptRecord[],
): ReviewInterruptPayload | null {
  for (const item of interrupts) {
    if (isReviewInterrupt(item.value)) return item.value;
  }
  return null;
}

export function reviewAssetUrl(
  runId: string,
  snapshotPath: string,
  reviewCount: number,
): string {
  const filename = snapshotPath.split(/[\\/]/).at(-1);
  if (!/^[0-9a-f]{32}$/.test(runId) || !filename || !/^frame-\d{2}\.png$/.test(filename)) {
    throw new Error("审核截图路径不合法。");
  }
  return `/review-assets/${runId}/${filename}?revision=${reviewCount}`;
}

export function finalVideoUrl(runId: string, outputPath: string): string {
  const normalized = outputPath.replaceAll("\\", "/");
  if (
    !/^[0-9a-f]{32}$/.test(runId) ||
    !normalized.endsWith(`/var/runs/${runId}/video-project/output/final.mp4`)
  ) {
    throw new Error("最终视频路径不合法。");
  }
  return `/final-assets/${runId}/final.mp4`;
}

async function createThread(): Promise<string> {
  const response = await fetch("/agent-api/threads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      graph_id: GRAPH_ID,
      metadata: { __name__: "视频生成", workflow_stage: "script_drafting" },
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
    report.state.stage !== "WAITING_FOR_SCRIPT_CONFIRMATION" ||
    !findScriptConfirmationInterrupt(report.interrupts)
  ) {
    throw new Error("工作流没有在口播稿确认处正确暂停。");
  }
  return report;
}

export async function resumeScriptWorkflow(
  threadId: string,
  confirmation: ScriptConfirmationResponse,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<WorkflowReport> {
  const characterCount = Array.from(confirmation.script.trim()).length;
  if (characterCount < 180 || characterCount > 360) {
    throw new Error("最终口播稿必须是 180～360 个字符。");
  }
  const report = await streamRun(
    threadId,
    {
      command: { resume: { script: confirmation.script.trim() } },
      metadata: {
        frontend_task_id: frontendTaskId,
        resumed: true,
        script_confirmed: true,
      },
    },
    handlers,
  );
  if (
    report.state.stage !== "WAITING_FOR_DESIGN" ||
    !findDesignInterrupt(report.interrupts)
  ) {
    throw new Error("口播稿确认后工作流没有进入设计选择。");
  }
  return report;
}

export async function resumeDesignWorkflow(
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
  if (
    report.state.stage !== "WAITING_FOR_REVIEW" &&
    report.state.stage !== "FAILED"
  ) {
    throw new Error("设计选择后的工作流没有进入视频审核。");
  }
  if (
    report.state.stage === "WAITING_FOR_REVIEW" &&
    !findReviewInterrupt(report.interrupts)
  ) {
    throw new Error("Thread 已暂停，但没有返回可读取的视频审核问题。");
  }
  return report;
}

export async function resumeReviewWorkflow(
  threadId: string,
  decision: ReviewDecisionResponse,
  frontendTaskId: string,
  handlers: RunStreamHandlers,
): Promise<WorkflowReport> {
  if (decision.decision === "request_revision" && !decision.feedback.trim()) {
    throw new Error("请填写明确的视觉修改反馈。");
  }
  const report = await streamRun(
    threadId,
    {
      command: { resume: decision },
      metadata: {
        frontend_task_id: frontendTaskId,
        resumed: true,
        review_decision: decision.decision,
      },
    },
    handlers,
  );
  const expected = ["WAITING_FOR_REVIEW", "COMPLETED", "FAILED"];
  if (!report.state.stage || !expected.includes(report.state.stage)) {
    throw new Error("审核决定后的工作流没有进入预期阶段。");
  }
  if (
    report.state.stage === "WAITING_FOR_REVIEW" &&
    !findReviewInterrupt(report.interrupts)
  ) {
    throw new Error("修改后的工作流没有返回新的审核中断。");
  }
  return report;
}
