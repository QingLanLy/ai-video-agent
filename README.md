# ai-video-agent

## 项目结构

```text
src/ai_video_agent/
├── agents/                 # Agent 工具与中间件
│   ├── __init__.py
│   ├── middleware.py
│   └── tools.py
├── application/            # 工作流编排
│   ├── __init__.py
│   └── workflow.py
├── config/                 # 配置与项目根路径
│   ├── __init__.py
│   └── settings.py
├── domain/                 # 请求、响应与工作流状态
│   ├── __init__.py
│   └── schemas.py
├── infrastructure/         # 模型接入、文件存储
│   ├── __init__.py
│   ├── model.py
│   └── storage.py
├── interfaces/             # 外部入口
│   ├── __init__.py
│   ├── main.py
│   └── studio_graph.py
├── __init__.py
└── __main__.py
workspace/                  # 工作流生成的产物（位于项目根目录）
```

命令行和 Studio 入口调用 `application` 中的工作流；工作流使用
`domain` 中的数据结构以及 `infrastructure` 中的模型和存储能力。
`agents` 保留课程工具和模型调用中间件，供后续 Agent 使用。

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
