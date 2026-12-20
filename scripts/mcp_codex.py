#!/usr/bin/env python3
"""Minimalist, zero-dependency Stdio MCP server exposing local OpenAI Codex as a single `codex` tool."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

CODEX_CANDIDATES = [
    os.environ.get("CODEX_BIN", ""),
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
    "/Applications/Codex.app/Contents/Resources/bin/codex",
    "/opt/homebrew/bin/codex",
    "/usr/local/bin/codex",
    str(Path.home() / ".local/bin/codex"),
]


def find_codex() -> str:
    for p in CODEX_CANDIDATES:
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    hit = shutil.which("codex")
    if hit:
        return hit
    raise FileNotFoundError("Executable `codex` binary not found.")


def parse_jsonl(stdout_text: str) -> Tuple[Optional[str], str, List[str]]:
    session_id: Optional[str] = None
    messages: List[str] = []
    reasoning: List[str] = []
    for raw in stdout_text.splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        for k in ("thread_id", "session_id", "conversation_id"):
            if isinstance(ev.get(k), str) and ev[k]:
                session_id = ev[k]
        item = ev.get("item")
        if isinstance(item, dict):
            itype = item.get("type")
            if itype in ("agent_message", "message"):
                if isinstance(item.get("text"), str) and item["text"].strip():
                    messages.append(item["text"].strip())
                for part in item.get("content") or []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"].strip():
                        messages.append(part["text"].strip())
            elif itype == "reasoning" and isinstance(item.get("text"), str) and item["text"].strip():
                reasoning.append(item["text"].strip())
    return session_id, "\n\n".join(m for m in messages if m), reasoning[-5:]


def run_codex(args: Dict[str, Any]) -> Dict[str, Any]:
    codex_bin = find_codex()
    prompt = str(args["prompt"]).strip()
    session_id = args.get("session_id")
    sandbox = args.get("sandbox", "read-only")
    effort = args.get("effort", "medium")
    work_dir = os.path.realpath(os.path.expanduser(args["cwd"]) if args.get("cwd") else tempfile.gettempdir())
    if not os.path.isdir(work_dir):
        return {"ok": False, "error": f"cwd does not exist: {work_dir}"}

    # Guard at 165s so we always return cleanly before Antigravity's 180s MCP deadline
    timeout_sec = min(int(args.get("timeout_sec", 160)), 165)

    with tempfile.TemporaryDirectory(prefix="mcp_codex_") as tmp:
        out_file = os.path.join(tmp, "last_msg.txt")
        cmd: List[str] = [codex_bin, "exec"]
        if session_id:
            cmd.extend(["resume", "--all", "--worktree" if sandbox == "worktree" else "--skip-git-repo-check"])
        else:
            cmd.extend(["-C", work_dir])
            if sandbox == "worktree":
                cmd.extend(["-s", "workspace-write", "--worktree"])
            elif sandbox == "workspace-write":
                cmd.extend(["-s", "workspace-write", "--skip-git-repo-check"])
            else:
                cmd.extend(["-s", "read-only", "--skip-git-repo-check"])

        if args.get("model"):
            cmd.extend(["-m", str(args["model"])])
        if effort in ("low", "medium", "high"):
            cmd.extend(["-c", f'model_reasoning_effort="{effort}"'])
        cmd.extend(["--json", "-o", out_file])
        cmd.extend([session_id, "-"] if session_id else ["-"])

        env = {**os.environ, "NO_COLOR": "1"}
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, cwd=work_dir, env=env, start_new_session=True,
        )
        try:
            stdout, stderr = proc.communicate(input=prompt, timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                time.sleep(0.3)
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            return {"ok": False, "error": f"Timed out after {timeout_sec}s; narrow the task or lower effort."}

        sid, fallback_msg, trace = parse_jsonl(stdout or "")
        msg = Path(out_file).read_text(encoding="utf-8", errors="replace").strip() if os.path.isfile(out_file) else ""
        msg = msg or fallback_msg
        if proc.returncode != 0 and not msg:
            return {"ok": False, "exit_code": proc.returncode, "error": (stderr or stdout or "").strip()[-1500:]}
        res: Dict[str, Any] = {"ok": proc.returncode == 0, "session_id": sid or session_id, "response": msg}
        if trace:
            res["reasoning_trace"] = trace
        return res


TOOL_SPEC = {
    "name": "codex",
    "description": (
        "Delegate a self-contained task to local OpenAI Codex (logic/math proof, quantitative analysis, "
        "adversarial review, bug diagnosis, or Unified Diff generation). Defaults to safe `read-only` mode "
        "(works outside Git repos). Pass `session_id` to continue a multi-turn thread."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Self-contained task brief, constraints, and desired output format."},
            "session_id": {"type": "string", "description": "Optional `session_id` from a prior call to resume context."},
            "cwd": {"type": "string", "description": "Optional working directory path when inspecting repo files."},
            "sandbox": {
                "type": "string",
                "enum": ["read-only", "workspace-write", "worktree"],
                "default": "read-only",
                "description": "`read-only` (default; ask for Unified Diff when proposing code edits), `workspace-write`, or `worktree`.",
            },
            "effort": {"type": "string", "enum": ["low", "medium", "high"], "default": "medium"},
        },
        "required": ["prompt"],
    },
}


def send(obj: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        req_id, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if req_id is None:
            continue
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": req_id, "result": {
                "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "agy-dispatch-codex", "version": "1.0.0"},
            }})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": [TOOL_SPEC]}})
        elif method in ("resources/list", "prompts/list"):
            key = "resources" if method.startswith("resources") else "prompts"
            send({"jsonrpc": "2.0", "id": req_id, "result": {key: []}})
        elif method == "tools/call" and params.get("name") == "codex":
            try:
                res = run_codex(params.get("arguments") or {})
            except Exception as exc:  # noqa: BLE001
                res = {"ok": False, "error": str(exc)}
            send({"jsonrpc": "2.0", "id": req_id, "result": {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "isError": not res.get("ok", False),
            }})
        else:
            send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported: {method}"}})


if __name__ == "__main__":
    main()
