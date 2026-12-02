# ai-video-agent

## 项目结构

```text
src/ai_video_agent/
├── agents/                 # Agent 工具与中间件
│   ├── __init__.py
│   ├── middleware.py
│   ├── tools.py
│   ├── video_spec_agent.py
│   └── video_project_agent.py
├── application/            # 工作流编排
│   ├── __init__.py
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

此命令读取完整 VideoSpec 和 `workspace/skills/video-project/SKILL.md`，
重新创建 `workspace/video-project/`，为每幕生成独立 Composition、总时间轴、
工程配置和 `build-report.md`，并用 Python 检查文件、业务文字和时间窗口。
重新生成会清空旧的 `video-project/`，请将需要保留的手工修改另存。

该入口与主工作流独立；主工作流的建工程和渲染节点仍是教学占位节点。
工程生成 Agent 不执行 HyperFrames CLI，不代表已经渲染出视频。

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
