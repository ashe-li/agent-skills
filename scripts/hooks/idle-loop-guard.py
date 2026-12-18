#!/usr/bin/env python3
"""idle-loop-guard — stop an auto-continue loop (/goal, Stop hooks) that is
only re-running the same read-only check.

Incident (2026-12-15): a /goal on a plan stalled at a Requires-Approval step.
The goal evaluator judged "still achievable once the user approves", so the
session re-ran the same `plan_runner next` 4,740 times over ~10.5 hours, each
turn re-reading ~200K tokens of context. Nothing in the loop could approve
the step, and the goal forbade asking the user.

This hook runs on two events and answers with `"continue": false` (which
Claude Code ranks above any other hook's `decision: "block"`) when it sees
an idle loop:

* PostToolUse (Bash), only for a run of `plan_runner.py next` (reading the
  script with grep / sed / cat never counts): plan_runner reports
  `Idle streak: N` with N >= IDLE_LIMIT (no progress across N runs), or the
  output shows a plan that only waits on a human approval (`## 需核准` with
  `(no ready / in_progress / blocked steps)`, the fallback), or the same
  `next` output has come back IDLE_LIMIT times in a row.
* Stop: IDLE_LIMIT turns in a row ended with no file change and the same
  last Bash fingerprint as the turn before.

Any Edit / Write / NotebookEdit resets the counters. State lives in
~/.claude/idle-loop-guard/<session_id>.json.

Fail-open: every error path exits 0 with no output, so a bug here can never
block a session. It never exits 2.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import sys
import time
from pathlib import Path

IDLE_LIMIT = int(os.environ.get("IDLE_LOOP_GUARD_LIMIT", "3") or 3)
STATE_DIR = Path(os.path.expanduser("~/.claude/idle-loop-guard"))
STATE_TTL_SECONDS = 7 * 24 * 3600
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
APPROVAL_GATE = "## 需核准"
NOTHING_READY = "(no ready / in_progress / blocked steps)"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
PLAN_RUNNER_SCRIPT = "plan_runner.py"
PLAN_RUNNER_SUBCOMMANDS = frozenset((
    "init", "next", "start", "complete", "fail", "skip", "status", "report", "index",
    "reset", "set-parent", "dag", "attach", "detach", "pause", "resume", "pointer",
    "doctor", "approve", "normalize", "preflight", "log-out-of-scope",
))
SHELL_SEPARATORS = re.compile(r"&&|\|\||;|\||\n")
SHELL_NOISE_RE = re.compile(r"\$\(|[()`{}]")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Text form ("Idle streak: N", md) and JSON form ("idle_streak": N) of the counter.
IDLE_STREAK_RE = re.compile(r'^Idle streak: (\d+)\s*$|"idle_streak":\s*(\d+)', re.MULTILINE)


def _state_path(session_id: str) -> Path | None:
    if not SESSION_ID_RE.match(session_id or ""):
        return None
    return STATE_DIR / f"{session_id}.json"


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(path: Path, state: dict) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(path)
        _prune()
    except Exception:
        pass


def _prune() -> None:
    cutoff = time.time() - STATE_TTL_SECONDS
    for old in STATE_DIR.glob("*.json"):
        try:
            if old.stat().st_mtime < cutoff:
                old.unlink()
        except Exception:
            pass


def _tool_output(response) -> str:
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        parts = [response.get(k) for k in ("stdout", "stderr", "output", "content")]
        return "\n".join(p for p in parts if isinstance(p, str))
    return ""


def _fingerprint(command: str, output: str) -> str:
    return hashlib.sha256(f"{command}\0{output}".encode()).hexdigest()[:16]


def _stop(reason: str) -> None:
    print(json.dumps({"continue": False, "stopReason": reason}, ensure_ascii=False))


def _approval_ids(output: str) -> str:
    match = re.search(r"## 需核准 \(\d+\): ([^—\n]+)", output)
    return match.group(1).strip() if match else "?"


def _is_interpreter(token: str) -> bool:
    return os.path.basename(token).startswith("python")


def _is_plan_runner_next(command: str) -> bool:
    """True only when a shell segment runs `plan_runner.py ... next` itself.

    Reading the script (grep / sed / cat on plan_runner.py) is not a run, even
    when the text read contains the same words, so it must never count.
    """
    for segment in SHELL_SEPARATORS.split(command):
        try:
            tokens = shlex.split(SHELL_NOISE_RE.sub(" ", segment))
        except ValueError:
            continue
        while tokens and ENV_ASSIGN_RE.match(tokens[0]):
            tokens = tokens[1:]
        for i, token in enumerate(tokens[:3]):
            if not token.endswith(PLAN_RUNNER_SCRIPT):
                continue
            runs_script = i == 0 or (i <= 2 and _is_interpreter(tokens[0]))
            subcommand = next((t for t in tokens[i + 1:] if t in PLAN_RUNNER_SUBCOMMANDS), None)
            if runs_script and subcommand == "next":
                return True
    return False


def _idle_streak(output: str) -> int | None:
    match = IDLE_STREAK_RE.search(output)
    if match is None:
        return None
    return int(match.group(1) or match.group(2))


def _without_streak(output: str) -> str:
    """The counter changes on every idle run; it must not make an idle output look new."""
    return IDLE_STREAK_RE.sub("", output)


def on_post_tool_use(payload: dict, state: dict) -> str | None:
    tool = payload.get("tool_name") or ""
    if tool in EDIT_TOOLS:
        state.update(same_tool_count=0, idle_stops=0, edited_this_turn=True,
                     edited_since_next=True)
        return None
    if tool != "Bash":
        return None
    command = str((payload.get("tool_input") or {}).get("command") or "")
    output = _tool_output(payload.get("tool_response"))
    state["last_fp"] = _fingerprint(command, _without_streak(output))
    if not _is_plan_runner_next(command):
        state["same_tool_count"] = 0
        return None

    # A run of `next` after an edit may be real work between two steps, so the
    # counter alone does not stop it; only a run with no edit since the last one does.
    edited = bool(state.get("edited_since_next"))
    state["edited_since_next"] = False
    streak = _idle_streak(output)
    if streak is not None and streak >= IDLE_LIMIT and not edited:
        return (f"idle-loop-guard：plan_runner 回報連續 {streak} 次 next 沒有進度，"
                "且期間沒有改任何檔案，判定為空轉，已停止自動推進。")

    fp = state["last_fp"]
    if fp == state.get("last_next_fp"):
        state["same_tool_count"] = int(state.get("same_tool_count", 1)) + 1
    else:
        state["same_tool_count"] = 1
    state["last_next_fp"] = fp

    if APPROVAL_GATE in output and NOTHING_READY in output:
        return (f"idle-loop-guard：plan 只剩需人核准的 step（{_approval_ids(output)}），"
                "沒有能做的事，已停止自動推進。核准或決定 skip 之後再重新開始。")
    if state["same_tool_count"] >= IDLE_LIMIT:
        return (f"idle-loop-guard：同一個指令連續 {state['same_tool_count']} 次得到相同輸出，"
                "判定為空轉，已停止自動推進。")
    return None


def on_stop(payload: dict, state: dict) -> str | None:
    edited = bool(state.get("edited_this_turn"))
    fp = state.get("last_fp")
    if edited or fp is None or fp != state.get("last_stop_fp"):
        state["idle_stops"] = 0
    else:
        state["idle_stops"] = int(state.get("idle_stops", 0)) + 1
    state["last_stop_fp"] = fp
    state["edited_this_turn"] = False
    # Only a continuation (some hook or /goal pushed another round) is a loop;
    # a human typing the next prompt is not.
    if payload.get("stop_hook_active") and state["idle_stops"] >= IDLE_LIMIT - 1:
        return (f"idle-loop-guard：連續 {state['idle_stops'] + 1} 輪沒有改任何檔案，"
                "最後的指令輸出也沒變，判定為空轉，已停止自動推進。")
    return None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            return 0
        path = _state_path(str(payload.get("session_id") or ""))
        if path is None:
            return 0
        state = _load(path)
        event = payload.get("hook_event_name")
        if event == "PostToolUse":
            reason = on_post_tool_use(payload, state)
        elif event == "Stop":
            reason = on_stop(payload, state)
        else:
            return 0
        if reason:
            state.update(same_tool_count=0, idle_stops=0)
        _save(path, state)
        if reason:
            _stop(reason)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
