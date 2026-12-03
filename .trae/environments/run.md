# 视频任务应用启动

启动动作保存在 [run.json](run.json)，入口及配置说明见 [README](../../README.md)。
先启动 `agent-server`，再启动 `video-web`；前端代理固定连接 localhost:2024。
首次安装依赖使用 uv sync，以及 npm ci --prefix agent-server-web-client。
真实模型配置由根目录被忽略的 .env 提供，密钥不写入启动配置。

## video-web

已验证 Vite 开发服务在 localhost:5173 返回视频客户端页面，
浏览器能显示口播稿输入和生成进度。启动动作会自动打开浏览器。
目标原有 TypeScript 配置在生产构建时报告 TS5103；
开发服务可以启动，此处保留完整迁入的目标配置。

## agent-server

已验证 localhost:2024/ok 返回 ok=true 和 core_api=healthy。
服务使用根目录 langgraph.json 加载 video_workflow 和 concept_workflow。
Python 客户端是有限任务，会真实调用模型，提交新任务并写入 var/runs/；
它不会像前端或 Agent Server 一样持续提供服务。
