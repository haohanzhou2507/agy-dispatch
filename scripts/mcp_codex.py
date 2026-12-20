#!/usr/bin/env python3
"""Minimalist, zero-dependency Stdio MCP server exposing local OpenAI Codex
as two guardrail-enforced tools: `codex_review` (read-only) and `codex_implement` (scoped write)."""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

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


def git_status_files(work_dir: str) -> Optional[Set[str]]:
    """Return set of modified/untracked repo-relative paths, or None if not a git repo."""
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain", "-uall"],
            cwd=work_dir, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    files: Set[str] = set()
    for line in res.stdout.splitlines():
        if len(line) < 4:
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        path_part = path_part.strip('"')
        if path_part:
            files.add(path_part)
    return files


def git_diff_stat(work_dir: str) -> str:
    try:
        res = subprocess.run(
            ["git", "diff", "--stat"],
            cwd=work_dir, capture_output=True, text=True, timeout=5,
        )
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def normalize_rel(p: str) -> str:
    norm = os.path.normpath(p.strip().lstrip("./"))
    return "" if norm == "." else norm


def is_in_scope(rel_path: str, scope_files: List[str]) -> bool:
    rp = normalize_rel(rel_path)
    for raw_scope in scope_files:
        sp = normalize_rel(raw_scope)
        if not sp:
            return True
        if rp == sp or rp.startswith(sp.rstrip("/") + "/"):
            return True
    return False


def build_review_prompt(args: Dict[str, Any]) -> str:
    parts = [f"Objective:\n{args['objective'].strip()}"]
    targets = [str(p).strip() for p in (args.get("target_paths") or []) if str(p).strip()]
    if targets:
        parts.append("Target files/paths:\n" + "\n".join(f"- {p}" for p in targets))
    if args.get("invariants"):
        parts.append(f"Invariants / Constraints:\n{str(args['invariants']).strip()}")
    parts.append(
        "Output requirements:\n"
        "- Operate read-only; cite concrete evidence (file:line, counterexample, or trigger).\n"
        "- Classify findings by severity (P0 / P1 / P2). If no real issues exist, reply 'No P0/P1 found'.\n"
        "- If proposing a code fix, provide a minimal Unified Diff or exact patch description."
    )
    return "\n\n".join(parts)


def build_implement_prompt(args: Dict[str, Any], scope_files: List[str]) -> str:
    parts = [
        f"Objective:\n{args['objective'].strip()}",
        "Allowed scope (ONLY modify or create files within these paths):\n"
        + "\n".join(f"- {p}" for p in scope_files),
        f"Acceptance criteria:\n{args['acceptance_criteria'].strip()}",
    ]
    if args.get("invariants"):
        parts.append(f"Invariants / Do NOT break:\n{str(args['invariants']).strip()}")
    parts.append(
        "Execution rules:\n"
        "- Keep changes minimal and strictly inside Allowed scope.\n"
        "- Run relevant local checks/tests if available, then return a concise summary of changes and verification results."
    )
    return "\n\n".join(parts)


def exec_codex(
    prompt: str,
    work_dir: str,
    sandbox: str,
    effort: str = "medium",
    session_id: Optional[str] = None,
    model: Optional[str] = None,
    timeout_sec: int = 160,
) -> Dict[str, Any]:
    codex_bin = find_codex()
    timeout_sec = min(int(timeout_sec), 165)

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

        if model:
            cmd.extend(["-m", str(model)])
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


def handle_review(args: Dict[str, Any]) -> Dict[str, Any]:
    objective = str(args.get("objective") or "").strip()
    if not objective:
        return {"ok": False, "error": "`objective` is required and cannot be empty."}
    work_dir = os.path.realpath(os.path.expanduser(args["cwd"]) if args.get("cwd") else tempfile.gettempdir())
    if not os.path.isdir(work_dir):
        return {"ok": False, "error": f"cwd does not exist: {work_dir}"}
    prompt = build_review_prompt(args)
    return exec_codex(
        prompt=prompt,
        work_dir=work_dir,
        sandbox="read-only",
        effort=str(args.get("effort") or "medium"),
        session_id=args.get("session_id"),
        model=args.get("model"),
        timeout_sec=int(args.get("timeout_sec") or 160),
    )


def handle_implement(args: Dict[str, Any]) -> Dict[str, Any]:
    objective = str(args.get("objective") or "").strip()
    acceptance = str(args.get("acceptance_criteria") or "").strip()
    raw_cwd = str(args.get("cwd") or "").strip()
    scope_files = [str(p).strip() for p in (args.get("scope_files") or []) if str(p).strip()]

    if not objective:
        return {"ok": False, "error": "`objective` is required."}
    if not raw_cwd:
        return {"ok": False, "error": "`cwd` is required for `codex_implement`."}
    work_dir = os.path.realpath(os.path.expanduser(raw_cwd))
    if not os.path.isdir(work_dir):
        return {"ok": False, "error": f"cwd does not exist: {work_dir}"}
    if not scope_files:
        return {"ok": False, "error": "`scope_files` must be a non-empty list of allowed file/directory paths."}
    if not acceptance:
        return {"ok": False, "error": "`acceptance_criteria` is required so changes can be verified."}

    sandbox = str(args.get("sandbox") or "workspace-write")
    if sandbox not in ("workspace-write", "worktree"):
        return {"ok": False, "error": "`sandbox` must be `workspace-write` or `worktree`."}

    before_files = git_status_files(work_dir) if sandbox == "workspace-write" else None
    prompt = build_implement_prompt(args, scope_files)
    res = exec_codex(
        prompt=prompt,
        work_dir=work_dir,
        sandbox=sandbox,
        effort=str(args.get("effort") or "medium"),
        session_id=args.get("session_id"),
        model=args.get("model"),
        timeout_sec=int(args.get("timeout_sec") or 160),
    )

    if before_files is not None:
        after_files = git_status_files(work_dir)
        if after_files is not None:
            newly_touched = sorted(after_files - before_files)
            all_dirty = sorted(after_files)
            violations = [f for f in newly_touched if not is_in_scope(f, scope_files)]
            res["changed_files"] = newly_touched if newly_touched else all_dirty
            diff_stat = git_diff_stat(work_dir)
            if diff_stat:
                res["diff_stat"] = diff_stat
            if violations:
                res["scope_violations"] = violations
    return res


TOOL_SPECS = [
    {
        "name": "codex_review",
        "description": (
            "Read-only delegation to local OpenAI Codex for root-cause bug diagnosis, "
            "adversarial code/diff review (P0/P1/P2), math/logic verification, or architecture stress-testing. "
            "Physically locked to `read-only` sandbox."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "objective": {"type": "string", "description": "Concrete question, bug symptom, or review goal."},
                "target_paths": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of relevant file or directory paths to inspect.",
                },
                "invariants": {"type": "string", "description": "Optional constraints, assumptions, or expected invariants."},
                "cwd": {"type": "string", "description": "Working directory path when inspecting repo files."},
                "effort": {"type": "string", "enum": ["low", "medium", "high"], "default": "medium"},
                "session_id": {"type": "string", "description": "Optional session_id from a prior call to continue context."},
            },
            "required": ["objective"],
        },
    },
    {
        "name": "codex_implement",
        "description": (
            "Scoped code implementation delegation to local OpenAI Codex for non-trivial features, "
            "backend/algorithm/script logic, module refactoring, or rigorous unit tests. "
            "Enforces a mandatory `scope_files` allowlist and reports git diff + any out-of-scope edits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "objective": {"type": "string", "description": "Single, well-bounded implementation objective."},
                "cwd": {"type": "string", "description": "Absolute project root directory."},
                "scope_files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Non-empty allowlist of repo-relative files or directories Codex may modify/create.",
                },
                "acceptance_criteria": {
                    "type": "string",
                    "description": "Concrete verification standard (e.g. test command or expected behavior).",
                },
                "invariants": {"type": "string", "description": "Optional contracts or constraints that must not break."},
                "sandbox": {
                    "type": "string",
                    "enum": ["workspace-write", "worktree"],
                    "default": "workspace-write",
                    "description": "`workspace-write` (default for serial tasks) or `worktree` (for parallel isolated tasks).",
                },
                "effort": {"type": "string", "enum": ["low", "medium", "high"], "default": "medium"},
                "session_id": {"type": "string", "description": "Optional session_id to resume an implementation thread."},
            },
            "required": ["objective", "cwd", "scope_files", "acceptance_criteria"],
        },
    },
]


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
                "serverInfo": {"name": "agy-dispatch-codex", "version": "2.0.0"},
            }})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_SPECS}})
        elif method in ("resources/list", "prompts/list"):
            key = "resources" if method.startswith("resources") else "prompts"
            send({"jsonrpc": "2.0", "id": req_id, "result": {key: []}})
        elif method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            try:
                if name == "codex_review":
                    res = handle_review(arguments)
                elif name == "codex_implement":
                    res = handle_implement(arguments)
                else:
                    send({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown tool: {name}"}})
                    continue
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
