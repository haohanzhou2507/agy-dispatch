---
name: multi-model-dispatch
description: Operational SOP for delegating work from Antigravity Gemini to local OpenAI Codex (`codex_review` / `codex_implement`) and Claude (`ask_claude.py`), including scoped handoff contracts, anti-anchoring audits, scope-violation recovery, and tie-breaking.
---

# Multi-Model Dispatch SOP

Load this skill when orchestrating non-trivial multi-model coding, debugging, refactoring, or dual-expert review workflows.

## 1. Granularity Sweet Spot

- **Too fine (avoid)**: 2-line edits, renaming a variable, simple config changes → Gemini does it directly.
- **Too coarse (avoid)**: "Build the entire auth system" → causes context drift and messy diffs.
- **Optimal**: Bounded, single-objective subtasks that require multi-step reasoning internally but produce a clean, verifiable diff or structured verdict (e.g. implement one module + tests, diagnose a specific failure chain, audit a PR diff).

## 2. Writing High-Signal Codex Handoffs

Codex is a reasoning engine — **never** write "think step by step" or paste entire chat histories. Let Codex read repo files directly via `cwd`.

### For `codex_implement`
Always fill all four contract fields crisply:
- `objective`: Exact behavior/API to implement or refactor.
- `cwd`: Absolute project root.
- `scope_files`: Tightest allowlist of repo-relative files/directories (e.g. `["src/billing/calc.py", "tests/test_calc.py"]`).
- `acceptance_criteria`: Exact command or observable outcome (e.g. `pytest tests/test_calc.py passes with zero warnings`).
- `invariants` (optional): Public signatures, backward-compatibility rules, or patterns to follow.

### For `codex_review`
- **Mode A (Divergent Exploration / Root Cause)**: Give symptoms, reproduction steps, and `target_paths` *without* stating your own hypothesis.
- **Mode B (Adversarial Diff / Plan Audit)**: Point to changed files or paste the compact diff, ask to attack assumptions with `file:line` evidence and `P0/P1/P2` tags, and allow `"No P0/P1 found"`.

## 3. Post-Execution Verification & Scope-Violation Recovery

After `codex_implement` returns:
1. **Check `scope_violations`**: If Codex modified files outside `scope_files`, inspect `git diff` on those files immediately. Either revert out-of-scope edits (`git checkout -- <file>`) or explicitly accept them if truly required by the contract.
2. **Run Deterministic Checks**: Execute the project's test suite, linter, or typechecker locally yourself.
3. **Iterate or Escalate**: If tests fail, pass the exact failure trace back via `session_id` (max 2 rounds). If still stuck, inspect directly or switch to `codex_review` for root-cause analysis.

## 4. Delegating to Claude (`ask_claude.py`)

`ask_claude.py` runs in an isolated session without repo visibility, so paste filtered, secret-redacted excerpts into a prompt file structured with XML tags (`<context>`, `<artifact>`, `<task>`, `<constraints>`, `<output_format>`):

```bash
/usr/bin/python3 "$HOME/Projects/agy-dispatch/scripts/ask_claude.py" \
  --model claude-sonnet-5-5-high \
  --prompt-file /tmp/claude_brief.md
```

Use `claude-opus-5-5-high` for flagship architecture, strategy, or high-stakes prose.

## 5. Adjudication & Tie-Breaking

1. Prefer empirical verification (tests, repros, docs) over model opinions.
2. If Codex and Claude disagree on a non-testable value trade-off, or a `P0` stays unresolved after 2 rounds, present the user a concise 2-option decision showing the exact underlying assumption split and your recommendation.
