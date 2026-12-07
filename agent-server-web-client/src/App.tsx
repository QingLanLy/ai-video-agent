import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  Circle,
  CircleAlert,
  Clapperboard,
  Clock3,
  Images,
  LoaderCircle,
  MessageSquareText,
  Play,
  RotateCcw,
  ShieldCheck,
  Wrench,
} from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  createWorkflowInput,
  finalVideoUrl,
  findDesignInterrupt,
  findReviewInterrupt,
  findScriptConfirmationInterrupt,
  resumeDesignWorkflow,
  resumeReviewWorkflow,
  resumeScriptWorkflow,
  reviewAssetUrl,
  streamVideoWorkflow,
  type DesignChoiceResponse,
  type DesignInterruptPayload,
  type ReviewDecision,
  type ReviewDecisionResponse,
  type ReviewInterruptPayload,
  type ScriptConfirmationInterruptPayload,
  type WorkflowStage,
  type VideoWorkflowState,
} from "@/lib/agent-server";


const DEFAULT_SOURCE_TEXT = `很多人会把 Agent 理解成一次模型调用：把一大段要求发给模型，然后等它一次给出最终结果。这种做法在任务很短时没有问题，但当任务包含内容生成、文件处理、人工确认和渲染时，问题就出现了。

如果所有事都在一次调用里完成，我们很难知道它走到哪一步，也很难在某一步失败后只重做那一步。可靠的 Agent 工作流会把任务拆成边界清晰的节点。状态记录任务当前走到哪里，文件保存下一个阶段真正需要的产物，确定性程序负责检查结果是否合格。

当工作流遇到需要人决定的地方，它不需要一直占用运行资源。它可以把当前状态保存下来，暂停并等待用户回答。用户提交选择后，工作流会在同一个 Thread 上从原来的位置继续，而不是从头重做。所以，Agent 的可靠性不是来自一次更长的 Prompt，而是来自可观察、可恢复、可校验的工作流。`;

const MIN_SCRIPT_CHARACTERS = 180;
const MAX_SCRIPT_CHARACTERS = 360;

const CUSTOM_DESIGN_EXAMPLE = `# Custom Design Overrides

## Colors
- background: #FFF7ED
- primary: #EA580C
- text: #431407

## Typography
- title: 圆体粗体，大字号，居中
- emphasis: 使用橙色色块标记关键词

## Motion
- transition: 温和淡入与轻微缩放`;

const STAGES: Array<{
  key: Exclude<WorkflowStage, "FAILED">;
  label: string;
  detail: string;
}> = [
  { key: "RECEIVED", label: "接收任务", detail: "内容已进入处理流程" },
  { key: "DRAFTING_SCRIPT", label: "整理口播稿", detail: "Agent 提炼主线并控制字数" },
  {
    key: "WAITING_FOR_SCRIPT_CONFIRMATION",
    label: "等待口播稿确认",
    detail: "候选稿可以直接确认或编辑",
  },
  { key: "SCRIPT_READY", label: "口播稿已确认", detail: "最终内容写入 script.md" },
  {
    key: "WAITING_FOR_DESIGN",
    label: "等待设计选择",
    detail: "任务已保存，等待用户决定视觉方案",
  },
  { key: "DESIGN_READY", label: "分析文稿", detail: "提取主题与叙事结构" },
  { key: "SPEC_READY", label: "规划分镜", detail: "将内容拆分为连续场景" },
  {
    key: "AUDIO_READY",
    label: "生成逐幕配音",
    detail: "冻结 WAV 并记录真实时长",
  },
  { key: "BUILDING", label: "生成视频工程", detail: "构建画面与场景内容" },
  { key: "PROJECT_READY", label: "检查工程", detail: "确认场景结构完整" },
  { key: "VALIDATING", label: "校验内容", detail: "检查生成结果是否可用" },
  {
    key: "VALIDATION_FAILED",
    label: "保存校验诊断",
    detail: "记录工程契约中的确定性错误",
  },
  {
    key: "REPAIRING",
    label: "技术修复中",
    detail: "全流程共享最多两次受限修复",
  },
  { key: "REVIEWING", label: "沙箱审核", detail: "加载工程并生成固定帧" },
  {
    key: "REVIEW_FAILED",
    label: "保存审核诊断",
    detail: "记录真实加载或截图错误",
  },
  { key: "REVIEW_READY", label: "整理审核材料", detail: "四张真实截图已回到本地" },
  {
    key: "WAITING_FOR_REVIEW",
    label: "等待视频审核",
    detail: "任务已暂停，等待通过或一轮修改",
  },
  { key: "REVISING", label: "修改视频工程", detail: "根据明确反馈调整本地工程" },
  { key: "APPROVED", label: "审核通过", detail: "工程已锁定，可进入最终渲染" },
  { key: "RENDERING", label: "最终渲染", detail: "在全新短命沙箱中生成 MP4" },
  {
    key: "RENDER_FAILED",
    label: "保存渲染诊断",
    detail: "保留退出码、stdout 和 stderr",
  },
  {
    key: "RENDERING_RETRY",
    label: "重新渲染",
    detail: "校验修复结果并启动全新短命沙箱",
  },
  { key: "COMPLETED", label: "生成完成", detail: "最终视频和渲染报告已回到本地" },
];

type RequestStatus =
  | "idle"
  | "running"
  | "waiting-script"
  | "waiting-design"
  | "waiting-review"
  | "success"
  | "error";

function formatElapsed(seconds: number) {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const rest = (seconds % 60).toString().padStart(2, "0");
  return `${minutes}:${rest}`;
}

function App() {
  const [sourceText, setSourceText] = useState(DEFAULT_SOURCE_TEXT);
  const [confirmedScript, setConfirmedScript] = useState("");
  const [status, setStatus] = useState<RequestStatus>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [currentStage, setCurrentStage] = useState<WorkflowStage | null>(null);
  const [stageHistory, setStageHistory] = useState<WorkflowStage[]>([]);
  const [errorMessage, setErrorMessage] = useState("");
  const [scriptPrompt, setScriptPrompt] =
    useState<ScriptConfirmationInterruptPayload | null>(null);
  const [scriptError, setScriptError] = useState("");
  const [designPrompt, setDesignPrompt] =
    useState<DesignInterruptPayload | null>(null);
  const [reviewPrompt, setReviewPrompt] =
    useState<ReviewInterruptPayload | null>(null);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [frontendTaskId, setFrontendTaskId] = useState<string | null>(null);
  const [businessRunId, setBusinessRunId] = useState<string | null>(null);
  const [designSource, setDesignSource] =
    useState<"default" | "custom">("default");
  const [customDesign, setCustomDesign] = useState(CUSTOM_DESIGN_EXAMPLE);
  const [designError, setDesignError] = useState("");
  const [reviewDecision, setReviewDecision] =
    useState<ReviewDecision>("approve");
  const [reviewFeedback, setReviewFeedback] = useState("");
  const [reviewError, setReviewError] = useState("");
  const [completedState, setCompletedState] =
    useState<VideoWorkflowState | null>(null);
  const progressScrollRef = useRef<HTMLDivElement>(null);

  const workflowInput = useMemo(() => createWorkflowInput(sourceText), [sourceText]);
  const sourceLength = Array.from(sourceText.trim()).length;
  const confirmedScriptLength = Array.from(confirmedScript.trim()).length;
  const isWaiting =
    status === "waiting-script" ||
    status === "waiting-design" ||
    status === "waiting-review";

  const reviewImages = useMemo(() => {
    if (!reviewPrompt || !businessRunId) return [];
    return reviewPrompt.snapshot_paths.map((snapshotPath) => ({
      path: snapshotPath,
      url: reviewAssetUrl(
        businessRunId,
        snapshotPath,
        reviewPrompt.review_count,
      ),
    }));
  }, [businessRunId, reviewPrompt]);

  const completedVideoUrl = useMemo(() => {
    if (!businessRunId || !completedState?.output_path) return null;
    return finalVideoUrl(businessRunId, completedState.output_path);
  }, [businessRunId, completedState]);

  function rememberWorkflowState(state: VideoWorkflowState) {
    if (state.run_id) setBusinessRunId(state.run_id);
    if (!state.stage) return;
    setCurrentStage(state.stage);
    setStageHistory((history) =>
      history.at(-1) === state.stage
        ? history
        : [...history, state.stage as WorkflowStage],
    );
  }

  useEffect(() => {
    if (status !== "running") {
      return;
    }
    const timer = window.setInterval(() => {
      setElapsed((current) => current + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [status]);

  useEffect(() => {
    if (!currentStage || !progressScrollRef.current) {
      return;
    }
    const activeStage = progressScrollRef.current.querySelector<HTMLElement>(
      `[data-stage="${currentStage}"]`,
    );
    if (!activeStage) {
      return;
    }
    progressScrollRef.current.scrollTo({
      top: Math.max(
        0,
        activeStage.offsetTop - progressScrollRef.current.offsetTop - 20,
      ),
      behavior: "smooth",
    });
  }, [currentStage]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workflowInput.source_text) {
      setStatus("error");
      setErrorMessage("请输入需要整理的原始内容。");
      return;
    }

    const nextFrontendTaskId = crypto.randomUUID();
    setStatus("running");
    setElapsed(0);
    setCurrentStage(null);
    setStageHistory([]);
    setErrorMessage("");
    setScriptPrompt(null);
    setConfirmedScript("");
    setScriptError("");
    setDesignPrompt(null);
    setReviewPrompt(null);
    setThreadId(null);
    setBusinessRunId(null);
    setFrontendTaskId(nextFrontendTaskId);
    setDesignSource("default");
    setDesignError("");
    setReviewDecision("approve");
    setReviewFeedback("");
    setReviewError("");
    setCompletedState(null);

    try {
      const report = await streamVideoWorkflow(
        workflowInput,
        nextFrontendTaskId,
        {
          onState: rememberWorkflowState,
        },
      );
      const finalState = report.state;

      if (finalState.stage === "WAITING_FOR_SCRIPT_CONFIRMATION") {
        const prompt = findScriptConfirmationInterrupt(report.interrupts);
        if (!prompt) {
          throw new Error("Thread 已暂停，但没有返回可读取的口播稿。");
        }
        setScriptPrompt(prompt);
        setConfirmedScript(prompt.draft_script);
        setThreadId(report.threadId);
        setCurrentStage("WAITING_FOR_SCRIPT_CONFIRMATION");
        setStatus("waiting-script");
        return;
      }
      const messages = finalState.errors?.filter(Boolean) ?? [];
      setErrorMessage(messages.join("\n") || "任务没有正常完成。");
      setStatus("error");
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : "任务提交失败，请稍后重试。",
      );
      setStatus("error");
    }
  }

  async function handleScriptResume() {
    if (!threadId || !frontendTaskId || !scriptPrompt) {
      setScriptError("缺少可恢复的口播稿确认 Thread。");
      return;
    }
    if (
      confirmedScriptLength < scriptPrompt.min_characters ||
      confirmedScriptLength > scriptPrompt.max_characters
    ) {
      setScriptError(
        `最终口播稿必须是 ${scriptPrompt.min_characters}～${scriptPrompt.max_characters} 个字符。`,
      );
      return;
    }

    setScriptError("");
    setStatus("running");
    try {
      const report = await resumeScriptWorkflow(
        threadId,
        { script: confirmedScript.trim() },
        frontendTaskId,
        { onState: rememberWorkflowState },
      );
      const prompt = findDesignInterrupt(report.interrupts);
      if (!prompt) {
        throw new Error("工作流没有返回设计选择。");
      }
      setScriptPrompt(null);
      setDesignPrompt(prompt);
      setCurrentStage("WAITING_FOR_DESIGN");
      setStatus("waiting-design");
    } catch (error) {
      setScriptError(
        error instanceof Error ? error.message : "提交口播稿失败。",
      );
      setStatus("waiting-script");
      setCurrentStage("WAITING_FOR_SCRIPT_CONFIRMATION");
    }
  }

  async function handleDesignResume() {
    if (!threadId || !frontendTaskId) {
      setDesignError("缺少可恢复的 Thread，请重新创建任务。");
      return;
    }
    if (designSource === "custom" && !customDesign.trim()) {
      setDesignError("请填写自定义设计 Markdown。");
      return;
    }

    const choice: DesignChoiceResponse =
      designSource === "default"
        ? { design_source: "default" }
        : { design_source: "custom", design_markdown: customDesign.trim() };

    setDesignError("");
    setStatus("running");
    try {
      const report = await resumeDesignWorkflow(
        threadId,
        choice,
        frontendTaskId,
        {
          onState: rememberWorkflowState,
        },
      );
      if (report.state.stage === "WAITING_FOR_REVIEW") {
        const prompt = findReviewInterrupt(report.interrupts);
        if (!prompt) {
          throw new Error("Thread 已暂停，但没有视频审核上下文。");
        }
        setReviewPrompt(prompt);
        setReviewDecision("approve");
        setReviewFeedback("");
        setCurrentStage("WAITING_FOR_REVIEW");
        setStatus("waiting-review");
        return;
      }
      const messages = report.state.errors?.filter(Boolean) ?? [];
      setErrorMessage(messages.join("\n") || "恢复后的任务执行失败。");
      setStatus("error");
    } catch (error) {
      setDesignError(
        error instanceof Error ? error.message : "提交设计选择失败。",
      );
      setStatus("waiting-design");
      setCurrentStage("WAITING_FOR_DESIGN");
    }
  }

  async function handleReviewResume() {
    if (!threadId || !frontendTaskId || !reviewPrompt) {
      setReviewError("缺少可恢复的视频审核 Thread。");
      return;
    }
    if (reviewDecision === "request_revision" && !reviewFeedback.trim()) {
      setReviewError("请填写具体的视觉修改反馈。");
      return;
    }

    const decision: ReviewDecisionResponse =
      reviewDecision === "request_revision"
        ? { decision: "request_revision", feedback: reviewFeedback.trim() }
        : { decision: reviewDecision };

    setReviewError("");
    setStatus("running");
    try {
      const report = await resumeReviewWorkflow(
        threadId,
        decision,
        frontendTaskId,
        { onState: rememberWorkflowState },
      );
      if (report.state.stage === "WAITING_FOR_REVIEW") {
        const prompt = findReviewInterrupt(report.interrupts);
        if (!prompt) throw new Error("工作流没有返回新的审核材料。");
        setReviewPrompt(prompt);
        setReviewDecision("approve");
        setReviewFeedback("");
        setStatus("waiting-review");
        return;
      }
      if (report.state.stage === "COMPLETED" && report.state.output_path) {
        setReviewPrompt(null);
        setCompletedState(report.state);
        setStatus("success");
        return;
      }
      const messages = report.state.errors?.filter(Boolean) ?? [];
      setReviewPrompt(null);
      setCompletedState(report.state);
      setErrorMessage(messages.join("\n") || "视频审核恢复失败。");
      setStatus("error");
    } catch (error) {
      setReviewError(error instanceof Error ? error.message : "提交审核决定失败。");
      setStatus("waiting-review");
      setCurrentStage("WAITING_FOR_REVIEW");
    }
  }

  function resetTask() {
    setStatus("idle");
    setElapsed(0);
    setCurrentStage(null);
    setStageHistory([]);
    setErrorMessage("");
    setScriptPrompt(null);
    setConfirmedScript("");
    setScriptError("");
    setDesignPrompt(null);
    setReviewPrompt(null);
    setThreadId(null);
    setBusinessRunId(null);
    setFrontendTaskId(null);
    setDesignSource("default");
    setCustomDesign(CUSTOM_DESIGN_EXAMPLE);
    setDesignError("");
    setReviewDecision("approve");
    setReviewFeedback("");
    setReviewError("");
    setCompletedState(null);
  }

  return (
    <div className="min-h-screen bg-[radial-gradient(circle_at_top_left,_hsl(245_70%_96%),_transparent_32%),linear-gradient(to_bottom,_white,_hsl(210_20%_98%))] text-foreground">
      <header className="border-b bg-white/80 backdrop-blur">
        <div className="container flex h-16 items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="flex size-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <Clapperboard className="size-5" />
            </div>
            <div>
              <p className="text-sm font-semibold leading-none">AI Video Studio</p>
              <p className="mt-1 text-xs text-muted-foreground">知识短视频创作</p>
            </div>
          </div>
        </div>
      </header>

      <main className="container max-w-6xl py-6 pb-10 sm:py-8">
        <section className="mb-5 max-w-2xl">
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">创建知识短视频</h1>
          <p className="mt-2 leading-7 text-muted-foreground">
            输入文章、笔记或提纲，先由 Agent 整理为口播稿。
          </p>
        </section>

        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
          <div className="min-w-0">
            {confirmedScript && (
              <Card className="mb-6 overflow-hidden border-amber-200 shadow-[0_18px_60px_rgba(30,41,59,0.10)]">
                <CardHeader className="border-b bg-amber-50/70">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <CardTitle className="flex items-center gap-2">
                        <MessageSquareText className="size-5 text-amber-700" />
                        处理后的口播稿
                      </CardTitle>
                      <CardDescription className="mt-2">
                        {status === "waiting-script"
                          ? "Agent 已完成整理，请确认或直接修改。"
                          : "这是已确认的最终口播稿，后续流程会一直使用它。"}
                      </CardDescription>
                    </div>
                    <span
                      className={`shrink-0 rounded-full px-3 py-1 text-xs font-medium ${
                        status === "waiting-script"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-emerald-100 text-emerald-700"
                      }`}
                    >
                      {status === "waiting-script" ? "待确认" : "已确认"}
                    </span>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4 pt-6">
                  <div className="space-y-2">
                    <div className="flex items-center justify-between gap-4">
                      <Label htmlFor="confirmed-script">最终中文口播稿</Label>
                      <span
                        className={`text-xs font-medium ${
                          confirmedScriptLength < MIN_SCRIPT_CHARACTERS ||
                          confirmedScriptLength > MAX_SCRIPT_CHARACTERS
                            ? "text-red-600"
                            : "text-emerald-700"
                        }`}
                      >
                        {confirmedScriptLength} / {MIN_SCRIPT_CHARACTERS}～
                        {MAX_SCRIPT_CHARACTERS} 字符
                      </span>
                    </div>
                    <Textarea
                      id="confirmed-script"
                      value={confirmedScript}
                      onChange={(event) => {
                        setConfirmedScript(event.target.value);
                        setScriptError("");
                      }}
                      disabled={status !== "waiting-script"}
                      maxLength={MAX_SCRIPT_CHARACTERS}
                      className="min-h-64 bg-white text-[15px] leading-7 disabled:cursor-default disabled:opacity-100"
                    />
                    <p className="text-xs leading-5 text-slate-600">
                      只有用户确认后的内容才会写入 script.md，并交给分镜、配音和视频工程。
                    </p>
                  </div>

                  {scriptError && status === "waiting-script" && (
                    <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                      {scriptError}
                    </p>
                  )}
                </CardContent>
                {status === "waiting-script" && (
                  <CardFooter className="justify-end border-t bg-white py-5">
                    <Button
                      type="button"
                      onClick={handleScriptResume}
                      disabled={
                        confirmedScriptLength < MIN_SCRIPT_CHARACTERS ||
                        confirmedScriptLength > MAX_SCRIPT_CHARACTERS
                      }
                      className="bg-amber-600 hover:bg-amber-700"
                    >
                      <Play className="size-4 fill-current" />
                      确认口播稿并继续
                    </Button>
                  </CardFooter>
                )}
              </Card>
            )}

            <Card className="min-h-[30rem] overflow-hidden border-0 shadow-[0_18px_60px_rgba(30,41,59,0.10)]">
              <form className="flex min-h-[30rem] flex-col" onSubmit={handleSubmit}>
                <CardHeader className="border-b bg-slate-50/50">
                  <CardTitle>原始内容</CardTitle>
                  <CardDescription>
                    不需要提前写成口播稿，Agent 会提炼主线并控制在 180～360 字符。
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-1 flex-col space-y-5 pt-6">
                  <div className="flex flex-1 flex-col gap-2">
                    <div className="flex items-center justify-between gap-4">
                      <Label htmlFor="source-text">文章、笔记或提纲</Label>
                      <span className="text-xs text-muted-foreground">{sourceLength} 字符</span>
                    </div>
                    <Textarea
                      id="source-text"
                      value={sourceText}
                      onChange={(event) => setSourceText(event.target.value)}
                      disabled={status === "running" || isWaiting}
                      maxLength={20_000}
                      className="min-h-72 flex-1 resize-none border-slate-200 bg-slate-50/60 text-[15px] leading-7 focus-visible:ring-indigo-500"
                      placeholder="请输入需要整理的原始内容……"
                    />
                  </div>

                  {status === "error" && (
                    <Alert variant="destructive">
                      <CircleAlert className="size-4" />
                      <AlertTitle>任务失败</AlertTitle>
                      <AlertDescription className="whitespace-pre-wrap">
                        {errorMessage}
                        {completedState?.repair_diagnostic_path && (
                          <span className="mt-3 block break-all text-xs">
                            最新诊断：{completedState.repair_diagnostic_path}
                          </span>
                        )}
                        {typeof completedState?.repair_count === "number" && (
                          <span className="mt-1 block text-xs">
                            技术修复：{completedState.repair_count} / 2 次
                          </span>
                        )}
                      </AlertDescription>
                    </Alert>
                  )}

                  {status === "waiting-design" && designPrompt && (
                    <Alert className="border-indigo-200 bg-indigo-50/70">
                      <Clock3 className="size-4 text-indigo-600" />
                      <AlertTitle>{designPrompt.question}</AlertTitle>
                      <AlertDescription className="space-y-4">
                        <div className="grid gap-2 sm:grid-cols-2">
                          {designPrompt.options.map((option) => (
                            <button
                              type="button"
                              key={option.value}
                              onClick={() => {
                                setDesignSource(option.value);
                                setDesignError("");
                              }}
                              className={`rounded-lg border p-3 text-left transition ${
                                designSource === option.value
                                  ? "border-indigo-500 bg-white ring-2 ring-indigo-100"
                                  : "border-slate-200 bg-white/70 hover:border-indigo-300"
                              }`}
                            >
                              <span className="block font-medium text-slate-900">
                                {option.label}
                              </span>
                              <span className="mt-1 block text-xs leading-5 text-slate-600">
                                {option.description}
                              </span>
                            </button>
                          ))}
                        </div>

                        {designSource === "custom" && (
                          <div className="space-y-2">
                            <Label htmlFor="custom-design">自定义设计覆盖</Label>
                            <Textarea
                              id="custom-design"
                              value={customDesign}
                              onChange={(event) => setCustomDesign(event.target.value)}
                              maxLength={4_000}
                              className="min-h-48 bg-white font-mono text-xs leading-5"
                            />
                            <p className="text-xs text-slate-600">
                              只填需要覆盖的允许字段，其余字段会继承默认设计。
                            </p>
                          </div>
                        )}

                        {designError && (
                          <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                            {designError}
                          </p>
                        )}

                        <Button
                          type="button"
                          onClick={handleDesignResume}
                          className="bg-indigo-600 hover:bg-indigo-700"
                        >
                          <Play className="size-4 fill-current" />
                          确认设计并继续生成
                        </Button>
                      </AlertDescription>
                    </Alert>
                  )}
                </CardContent>
                <CardFooter className="gap-3 border-t bg-white py-5">
                  <Button
                    type="submit"
                    size="lg"
                    className="bg-indigo-600 px-6 hover:bg-indigo-700"
                    disabled={
                      status === "running" || isWaiting || !sourceText.trim()
                    }
                  >
                    {status === "running" ? (
                      <>
                        <LoaderCircle className="size-4 animate-spin" />
                        正在生成
                      </>
                    ) : status === "waiting-script" ? (
                      <>
                        <Clock3 className="size-4" />
                        等待口播稿确认
                      </>
                    ) : status === "waiting-design" ? (
                      <>
                        <Clock3 className="size-4" />
                        等待设计选择
                      </>
                    ) : status === "waiting-review" ? (
                      <>
                        <Images className="size-4" />
                        等待视频审核
                      </>
                    ) : (
                      <>
                        <Play className="size-4 fill-current" />
                        整理并生成视频
                      </>
                    )}
                  </Button>
                  {(status === "error" || status === "success" || isWaiting) && (
                    <Button type="button" variant="outline" onClick={resetTask}>
                      <RotateCcw className="size-4" />
                      新任务
                    </Button>
                  )}
                </CardFooter>
              </form>
            </Card>

            {reviewPrompt && (
              <Card className="mt-6 overflow-hidden border-0 shadow-[0_18px_60px_rgba(30,41,59,0.10)]">
                <CardHeader className="border-b bg-slate-50/60">
                  <div className="flex items-start justify-between gap-4">
                    <div>
                      <CardTitle className="flex items-center gap-2">
                        <Images className="size-5 text-indigo-600" />
                        审核视频画面
                      </CardTitle>
                      <CardDescription className="mt-2">
                        {reviewPrompt.question}
                      </CardDescription>
                    </div>
                    <span className="shrink-0 rounded-full bg-indigo-100 px-3 py-1 text-xs font-medium text-indigo-700">
                      已修改 {reviewPrompt.review_count} / {reviewPrompt.max_revision_count} 轮
                    </span>
                  </div>
                </CardHeader>
                <CardContent className="space-y-6 pt-6">
                  <div className="grid gap-4 sm:grid-cols-2">
                    {reviewImages.map((image, index) => (
                      <a
                        key={image.path}
                        href={image.url}
                        target="_blank"
                        rel="noreferrer"
                        className="group overflow-hidden rounded-xl border bg-slate-950 shadow-sm"
                      >
                        <img
                          src={image.url}
                          alt={`审核截图 ${index + 1}`}
                          className="aspect-[9/16] w-full object-contain transition group-hover:scale-[1.01]"
                        />
                        <span className="block border-t border-white/10 px-3 py-2 text-center text-xs text-slate-300">
                          审核帧 {index + 1}
                        </span>
                      </a>
                    ))}
                  </div>

                  <div className="grid gap-3 rounded-xl border bg-slate-50 p-4 text-sm sm:grid-cols-2">
                    <div>
                      <p className="font-medium text-slate-900">沙箱执行报告</p>
                      <p className="mt-1 break-all text-xs leading-5 text-slate-600">
                        {reviewPrompt.report_path}
                      </p>
                    </div>
                    <div>
                      <p className="font-medium text-slate-900">本地事实工程</p>
                      <p className="mt-1 break-all text-xs leading-5 text-slate-600">
                        {reviewPrompt.project_path}
                      </p>
                    </div>
                  </div>

                  <div className="space-y-3">
                    <Label>审核决定</Label>
                    <div className="grid gap-3 lg:grid-cols-3">
                      {reviewPrompt.options.map((option) => (
                        <button
                          key={option.value}
                          type="button"
                          disabled={status !== "waiting-review"}
                          onClick={() => {
                            setReviewDecision(option.value);
                            setReviewError("");
                          }}
                          className={`rounded-xl border p-4 text-left transition disabled:opacity-60 ${
                            reviewDecision === option.value
                              ? "border-indigo-500 bg-indigo-50 ring-2 ring-indigo-100"
                              : "border-slate-200 bg-white hover:border-indigo-300"
                          }`}
                        >
                          <span className="flex items-center gap-2 font-medium text-slate-900">
                            {option.value === "approve" ? (
                              <ShieldCheck className="size-4 text-emerald-600" />
                            ) : (
                              <MessageSquareText className="size-4 text-amber-600" />
                            )}
                            {option.label}
                          </span>
                          <span className="mt-2 block text-xs leading-5 text-slate-600">
                            {option.description}
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>

                  {reviewDecision === "request_revision" && (
                    <div className="space-y-2">
                      <Label htmlFor="review-feedback">具体修改反馈</Label>
                      <Textarea
                        id="review-feedback"
                        value={reviewFeedback}
                        onChange={(event) => setReviewFeedback(event.target.value)}
                        disabled={status !== "waiting-review"}
                        maxLength={2_000}
                        className="min-h-32"
                        placeholder="例如：第二帧的关键词与字幕重叠，请把关键词上移并增加对比度。"
                      />
                    </div>
                  )}

                  {reviewError && (
                    <p className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-700">
                      {reviewError}
                    </p>
                  )}
                </CardContent>
                <CardFooter className="justify-end border-t bg-white py-5">
                  <Button
                    type="button"
                    onClick={handleReviewResume}
                    disabled={status !== "waiting-review"}
                    className="bg-indigo-600 hover:bg-indigo-700"
                  >
                    {status === "running" ? (
                      <>
                        <LoaderCircle className="size-4 animate-spin" />
                        正在继续工作流
                      </>
                    ) : (
                      <>
                        <Play className="size-4 fill-current" />
                        提交审核决定
                      </>
                    )}
                  </Button>
                </CardFooter>
              </Card>
            )}

            {status === "success" && completedState && completedVideoUrl && (
              <Card className="mt-6 overflow-hidden border-emerald-200 shadow-[0_18px_60px_rgba(30,41,59,0.10)]">
                <CardHeader className="border-b bg-emerald-50/80">
                  <CardTitle className="flex items-center gap-2 text-emerald-900">
                    <ShieldCheck className="size-5" />
                    最终视频已生成
                  </CardTitle>
                  <CardDescription>
                    已批准工程在独立短命沙箱中渲染完成，共执行
                    {completedState.repair_count ?? 0} 次技术修复。
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-5 pt-6">
                  <div className="mx-auto max-w-sm overflow-hidden rounded-2xl bg-slate-950 shadow-lg">
                    <video
                      controls
                      preload="metadata"
                      src={completedVideoUrl}
                      className="aspect-[9/16] w-full object-contain"
                    >
                      当前浏览器不支持播放 MP4。
                    </video>
                  </div>
                  <div className="grid gap-3 rounded-xl border bg-slate-50 p-4 text-sm sm:grid-cols-2">
                    <div>
                      <p className="font-medium text-slate-900">最终视频</p>
                      <p className="mt-1 break-all text-xs leading-5 text-slate-600">
                        {completedState.output_path}
                      </p>
                    </div>
                    <div>
                      <p className="font-medium text-slate-900">沙箱渲染报告</p>
                      <p className="mt-1 break-all text-xs leading-5 text-slate-600">
                        {completedState.sandbox_render_report_path}
                      </p>
                    </div>
                    <div>
                      <p className="flex items-center gap-1 font-medium text-slate-900">
                        <Wrench className="size-4" />
                        技术修复
                      </p>
                      <p className="mt-1 text-xs leading-5 text-slate-600">
                        {completedState.repair_count ?? 0} / 2 次
                      </p>
                    </div>
                    <div>
                      <p className="font-medium text-slate-900">全部渲染报告</p>
                      <p className="mt-1 break-all text-xs leading-5 text-slate-600">
                        {(completedState.sandbox_render_report_paths ?? []).join("\n")}
                      </p>
                    </div>
                    <div className="sm:col-span-2">
                      <p className="font-medium text-slate-900">技术错误诊断</p>
                      <p className="mt-1 whitespace-pre-wrap break-all text-xs leading-5 text-slate-600">
                        {(completedState.technical_error_paths ?? []).join("\n") || "未发生技术修复"}
                      </p>
                    </div>
                  </div>
                </CardContent>
              </Card>
            )}
          </div>

          <aside className="min-w-0 lg:sticky lg:top-6">
            <Card className="flex h-96 flex-col overflow-hidden border-0 shadow-[0_18px_60px_rgba(30,41,59,0.10)] lg:h-[30rem]">
              <CardHeader className="shrink-0 gap-2 border-b bg-slate-50/60 p-5">
                <div className="flex items-center justify-between gap-3">
                  <CardTitle className="text-lg">生成进度</CardTitle>
                  <div className="flex items-center gap-2 rounded-full border bg-white px-3 py-1.5 font-mono text-xs">
                    <Clock3 className="size-3.5 text-muted-foreground" />
                    {formatElapsed(elapsed)}
                  </div>
                </div>
                <CardDescription>任务状态会自动更新。</CardDescription>
              </CardHeader>
              <CardContent ref={progressScrollRef} className="min-h-0 overflow-y-auto py-5">
                <div className="space-y-0">
                  {STAGES.map((stage, index) => {
                    const reached = stageHistory.includes(stage.key);
                    const active = currentStage === stage.key && status === "running";
                    const waiting = currentStage === stage.key && isWaiting;
                    return (
                      <div
                        key={stage.key}
                        data-stage={stage.key}
                        className="relative flex gap-3 pb-4 last:pb-0"
                      >
                        {index < STAGES.length - 1 && (
                          <div
                            className={`absolute left-[13px] top-7 h-[calc(100%-1rem)] w-px ${
                              reached ? "bg-indigo-300" : "bg-slate-200"
                            }`}
                          />
                        )}
                        <div
                          className={`relative z-10 flex size-7 shrink-0 items-center justify-center rounded-full border-2 bg-white ${
                            active
                              ? "border-indigo-600 text-indigo-600 shadow-[0_0_0_5px_rgba(79,70,229,0.10)]"
                              : waiting
                                ? "border-amber-500 bg-amber-50 text-amber-700 shadow-[0_0_0_5px_rgba(245,158,11,0.10)]"
                              : reached
                                ? "border-indigo-500 bg-indigo-500 text-white"
                                : "border-slate-200 text-slate-300"
                          }`}
                        >
                          {active ? (
                            <LoaderCircle className="size-4 animate-spin" />
                          ) : waiting ? (
                            <Clock3 className="size-4" />
                          ) : reached ? (
                            <Check className="size-4" />
                          ) : (
                            <Circle className="size-3" />
                          )}
                        </div>
                        <div className="min-w-0 pt-0.5">
                          <p className={`text-sm font-medium leading-5 ${active ? "text-indigo-700" : waiting ? "text-amber-700" : ""}`}>
                            {stage.label}
                          </p>
                          <p className="mt-0.5 text-xs leading-5 text-muted-foreground">{stage.detail}</p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </CardContent>
            </Card>
          </aside>
        </div>
      </main>
    </div>
  );
}

export default App;
