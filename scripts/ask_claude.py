#!/usr/bin/env python3
"""Minimalist helper to dispatch a task to Antigravity's built-in Claude via local ConversationService."""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional


def normalize_model(model: str, effort: Optional[str]) -> str:
    eff = effort if effort in ("low", "medium", "high") else "high"
    aliases = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
    clean = aliases.get(model.strip(), model.strip())
    for sfx in ("-low", "-medium", "-high"):
        if clean.endswith(sfx):
            return (clean[: -len(sfx)] + f"-{eff}") if effort else clean
    return f"{clean}-{eff}" if clean in ("claude-opus-5-5", "claude-sonnet-5-5") else clean


def ls_post(addr: str, token: str, method: str, body: Dict[str, Any]) -> Dict[str, Any]:
    req = urllib.request.Request(
        f"http://{addr}/product.v1.ConversationService/{method}",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": token,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} from {method}: {exc.read().decode('utf-8', 'replace')}") from exc


def read_reply(conv_id: str, app_dir: Path) -> Optional[str]:
    logs = app_dir / "brain" / conv_id / ".system_generated" / "logs"
    for name in ("transcript_full.jsonl", "transcript.jsonl"):
        p = logs / name
        if not p.is_file():
            continue
        last: Optional[str] = None
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                step = json.loads(line)
            except json.JSONDecodeError:
                continue
            if step.get("source") == "MODEL" and step.get("type") == "PLANNER_RESPONSE" and step.get("content"):
                last = str(step["content"]).strip()
        if last:
            return last
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="Ask Antigravity's local Claude model.")
    ap.add_argument("--model", default="claude-sonnet-5-5-high", help="sonnet | opus | claude-sonnet-5-5-high | claude-opus-5-5-high")
    ap.add_argument("--effort", choices=["low", "medium", "high"], default=None)
    ap.add_argument("--title", default="[Dispatch] Claude")
    ap.add_argument("--prompt", default=None)
    ap.add_argument("--prompt-file", default=None)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--keep-visible", action="store_true")
    args = ap.parse_args()

    prompt = Path(args.prompt_file).read_text(encoding="utf-8").strip() if args.prompt_file else (args.prompt or sys.stdin.read()).strip()
    addr, token = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip(), os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not prompt or not addr or not token:
        print(json.dumps({"ok": False, "error": "Missing prompt or ANTIGRAVITY_LS_ADDRESS/CSRF_TOKEN."}, ensure_ascii=False))
        sys.exit(1)

    target_model = normalize_model(args.model, args.effort)
    body: Dict[str, Any] = {"title": args.title, "model": target_model, "tags": ["agy-dispatch"], "prompt": [{"text": prompt}]}
    proj = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()
    if proj and proj != "outside-of-project":
        body["projectId"] = proj

    created = ls_post(addr, token, "CreateConversation", body)
    conv_id = ((created.get("conversation") or {}).get("id")) or ""
    app_dir = Path(os.environ.get("ANTIGRAVITY_APP_DATA_DIR", str(Path.home() / ".gemini" / "antigravity")))

    deadline, saw_running, reply = time.time() + args.timeout, False, None
    while time.time() < deadline:
        time.sleep(1.5)
        st = ls_post(addr, token, "GetConversation", {"conversationId": conv_id})
        conv = st.get("conversation") if isinstance(st.get("conversation"), dict) else st
        rstate = ((conv or {}).get("state") or {}).get("runState", "")
        if rstate == "RUN_STATE_RUNNING":
            saw_running = True
        elif rstate == "RUN_STATE_IDLE":
            reply = read_reply(conv_id, app_dir)
            if reply or saw_running:
                break

    reply = reply or read_reply(conv_id, app_dir)
    if not args.keep_visible:
        try:
            ls_post(addr, token, "UpdateConversation", {"conversationId": conv_id, "annotations": {"archived": True}})
        except Exception:  # noqa: BLE001
            pass

    out = {"ok": bool(reply), "model": target_model, "conversation_link": f"conversation://{conv_id}", "response": reply or ""}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
