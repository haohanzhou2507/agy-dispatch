# AGY Dispatch 项目维护约定

- 默认使用中文沟通；保持极简主义（Simplicity First），严禁向插件塞入多余的 MCP 工具槽位、硬编码角色字典或双写状态文件。
- 本仓库（`~/Projects/agy-dispatch/`）为插件的**唯一源码维护位置**，通过 `~/.gemini/config/plugins.json` 全局挂载至 Antigravity（不在 `~/.gemini/config/plugins/` 下保留重复拷贝）。
- 修改 `scripts/mcp_codex.py` 或 `scripts/ask_claude.py` 后，必须执行 `python3 -m py_compile scripts/*.py` 及 MCP Stdio `initialize` / `tools/list` 冒烟校验。
- 任何认证凭证、本地主机名或个人隐私目录路径严禁硬编码写入受 Git 追踪的文件。
