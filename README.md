# ai-video-agent

## 项目结构

```text
src/ai_video_agent/
├── agent_server_concepts/  # Agent Server 五个核心对象实验
│   ├── __init__.py
│   ├── graph.py
│   └── client.py
├── agents/                 # Agent 工具与中间件
│   ├── __init__.py
│   ├── middleware.py
│   ├── tools.py
│   ├── video_spec_agent.py
│   └── video_project_agent.py
├── application/            # 工作流编排
│   ├── __init__.py
│   ├── project_nodes.py
│   └── workflow.py
├── config/                 # 配置与项目根路径
│   ├── __init__.py
│   └── settings.py
├── domain/                 # 请求、响应与工作流状态
│   ├── __init__.py
│   ├── schemas.py
│   └── video_spec_artifact.py
├── infrastructure/         # 模型接入、文件存储
│   ├── __init__.py
│   ├── model.py
│   ├── storage.py
│   ├── project_backend.py
│   └── video_project.py
├── interfaces/             # 外部入口
│   ├── __init__.py
│   ├── main.py
│   ├── project_builder.py
│   └── studio_graph.py
├── __init__.py
└── __main__.py
workspace/
├── skills/video-project/   # 工程生成规范，纳入版本管理
├── hyperframes-template1/  # 手工单幕教学模板
├── hyperframes-template2/  # VideoSpec 第一幕数据绑定模板
├── hyperframes-template3/  # 前三幕组合教学模板
└── video-project/          # Agent 生成的工程（忽略生成产物）
```

命令行和 Studio 入口调用 `application` 中的工作流；工作流使用
`domain` 中的数据结构以及 `infrastructure` 中的模型和存储能力。
`agents` 包含 VideoSpec 和完整视频工程的 DeepAgent，以及课程工具和中间件。

## 启动项目

在项目根目录运行，加载本地 `.env` 配置：

```bash
uv run --env-file .env ai-video-agent
```

也可以使用模块入口：

```bash
uv run --env-file .env python -m ai_video_agent
```

## LangGraph 开发服务

在项目根目录运行，使用 `langgraph.json` 加载工作流和 `.env`：

```bash
uv run langgraph dev
```

## 生成完整 HyperFrames 工程

先通过命令行或 Studio 生成 `workspace/video-spec.md`，再运行：

```bash
uv run --env-file .env ai-video-project
```

主工作流已在生成 VideoSpec 后自动调用工程生成 Agent：

```text
save_video_spec → begin_project_build（BUILDING）
               → build_project（PROJECT_READY）
               → validate_demo → render_demo → complete_demo
```

`build_project` 传递当前运行配置，检查 VideoSpec 路径和工程场景数量，
将成功的工程路径写回状态；生成失败会清空工程路径、记录错误，
经失败分支保存项目状态。

独立命令和主工作流都读取完整 VideoSpec 和 `workspace/skills/video-project/SKILL.md`，
重新创建 `workspace/video-project/`，为每幕生成独立 Composition、总时间轴、
工程配置和 `build-report.md`，并用 Python 检查文件、业务文字和时间窗口。
重新生成会清空旧的 `video-project/`，请将需要保留的手工修改另存。

独立命令用于复用已有 VideoSpec，主工作流则串联口播稿、VideoSpec 和工程生成。
主工作流的 `render_demo` 仍生成 `preview.txt` 占位产物；工程生成 Agent 不执行
HyperFrames CLI，工作流显示 `COMPLETED` 不代表已经渲染出 MP4。

生成完成后，在工程目录执行：

```bash
cd workspace/video-project
npm run check
npm run timeline
npm run dev
npm run render
```

渲染输出为 `workspace/video-project/output/preview.mp4`。
生成工程的脚本固定使用 HyperFrames `0.9.19`；运行需要 Node.js 22 及以上、
FFmpeg/ffprobe 和可用的浏览器环境。

`hyperframes-template1/2/3` 是迁入的教学参考工程，保留在本地工作区，
不复制参考项目的历史渲染、缓存和生成状态。

## Agent Server 五个核心对象实验

同一个开发服务加载 `video_workflow` 和 `concept_workflow` 两张图。
`concept_workflow` 使用固定规则生成方案，不调用模型，不写视频工程。

第一个终端启动服务：

```bash
uv run langgraph dev
```

第二个终端运行 SDK 客户端：

```bash
uv run --env-file .env concept-demo
```

客户端默认连接 `http://127.0.0.1:2024`；可通过 `.env` 中的
`AGENT_SERVER_URL` 指定服务地址。

实验会读取 Graph、查询默认 Assistant、创建带有
`context={"plan_style": "detailed"}` 的命名 Assistant，执行一次无持久 Thread
的 Run，然后创建一个 Thread，分别用两个 Run 演示中断和恢复。
第二次 Run 使用同一 Thread 的 `command.resume`，保留前一次生成的方案。
客户端提交固定的同意结果作为教学演示。

Studio 中也可以选择 `concept_workflow`，输入 `topic` 和 `mode`；
`mode="one_shot"` 直接完成，`mode="approval"` 暂停等待恢复。
Graph 使用 Agent Server 提供的 Checkpoint 保存跨 Run 状态。

参考课程锁定了较早的 LangGraph/SDK；本项目保留已安装兼容版本
`langgraph==1.2.24`、`langgraph-sdk==0.4.14`，避免影响视频生成依赖。
