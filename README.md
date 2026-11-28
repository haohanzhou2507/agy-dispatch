# AGY Dispatch（`agy-dispatch`）

在 Google Antigravity 中以 **Gemini** 为总控大脑，基于风险与可证伪性无感调度 **本机 OpenAI Codex** 与 **本机 Antigravity 内置 Claude** 的极简签派插件。

- 默认工作目录：`~/Projects/agy-dispatch/`
- 全局插件挂载清单：`~/.gemini/config/plugins.json`

## 核心结构

| 路径 | 用途 |
| --- | --- |
| `plugin.json` | Antigravity 插件清单 |
| `mcp_config.json` | 挂载宿主机单工具 Codex MCP 服务（`agy-dispatch_codex`） |
| `scripts/mcp_codex.py` | 零依赖单工具（`codex`）Stdio MCP 服务（自动定位 `ChatGPT.app` / PATH 中的 CLI、`read-only` 非 Git 目录兼容、`session_id` 续接、165s 进程组超时回收） |
| `scripts/ask_claude.py` | 调用本机 `ConversationService` 拉起 `claude-sonnet-5-5-high` / `claude-opus-5-5-high`、取回全文并自动归档 |
| `rules/AGENTS.md` | 全局常驻基于爆炸半径的 L0/L1/L2 静默分流与因模施教派单规则 |
| `AGENTS.md` | 本仓库自身的开发与极简维护约束 |
