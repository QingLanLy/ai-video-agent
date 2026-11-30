# 项目约定

- 凡涉及 API Key、模型配置或模型调用的代码、示例和文档，如果使用 Anthropic 格式，统一改为 OpenAI 兼容格式。
- API Key 使用 `OPENAI_API_KEY`，API 地址使用 `OPENAI_BASE_URL`，默认模型使用 `OPENAI_DEFAULT_MODEL`。不使用 `ANTHROPIC_*` 环境变量。
- 模型配置使用 `OpenAISettings`；LangChain 模型调用使用 `langchain-openai` 提供的 `ChatOpenAI`，通过 `api_key`、`base_url` 和 `model` 传入配置，兼容 Ark API。
- 实际 API Key 存放在被 Git 忽略的本地 `.env` 中；`.env.example` 的 API Key 留空。不要在代码、文档或日志中写入实际 API Key。
