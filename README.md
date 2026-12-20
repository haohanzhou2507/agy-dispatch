# AGY Dispatch（`agy-dispatch`）

在 Google Antigravity 中以 **Gemini** 为总控技术总监，按能力分工高频自动调度 **本机 OpenAI Codex** 与 **本机 Antigravity 内置 Claude** 的极简签派插件。

- 默认工作目录：`~/Projects/agy-dispatch/`
- 全局插件挂载清单：`~/.gemini/config/plugins.json`

## 核心结构

| 路径 | 用途 |
| --- | --- |
| `plugin.json` | Antigravity 插件清单（v2.0.0） |
| `mcp_config.json` | 挂载宿主机单工具 Codex MCP 服务（`agy-dispatch_codex`） |
| `scripts/mcp_codex.py` | 零依赖极简透传 Stdio MCP 服务（单工具 `codex`：自动定位本机 CLI、支持 `read-only` / `workspace-write` / `worktree`、`session_id` 续接、165s 进程组超时回收） |
| `scripts/ask_claude.py` | 调用本机 `ConversationService` 拉起 `claude-sonnet-5-5-high` / `claude-opus-5-5-high`、取回全文并自动归档 |
| `rules/AGENTS.md` | 精简常驻规则：人机交互闸门 + 三模型能力分工与高频派活规范 |
| `AGENTS.md` | 本仓库自身的开发与极简维护约束 |

## 迁移到另一台电脑

本插件零外部依赖、无硬编码个人路径，在另一台 macOS / Linux 电脑上按以下 3 步即可完整复刻：

1. **前置依赖**：安装并登录 Antigravity；安装并登录本机 Codex CLI（ChatGPT.app / Codex.app 内置，或 `npm i -g @openai/codex && codex login`）。
2. **拉取仓库**：
   ```bash
   mkdir -p ~/Projects
   git clone https://github.com/haohanzhou2507/agy-dispatch.git ~/Projects/agy-dispatch
   ```
3. **挂载到 Antigravity**：在 `~/.gemini/config/plugins.json` 中加入挂载项（将 `<your-username>` 替换为实际用户名）：
   ```json
   {
     "entries": [
       {
         "path": "/Users/<your-username>/Projects",
         "include_only": ["agy-dispatch"]
       }
     ]
   }
   ```
   重启 Antigravity（或在 Plugins 页面确认 `agy-dispatch` 已启用）即可生效；后续在任意电脑更新只需 `git pull`。
