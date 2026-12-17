"""idle-loop-guard hook: drive it as a subprocess under a temp $HOME, the way
Claude Code runs it, so no real state file is ever touched."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "hooks" / "idle-loop-guard.py"

GATE_OUTPUT = (
    "Progress: 34/50\n"
    "## 需核准 (1): S0.6 — 標了 Requires-Approval 尚未核准，還不能開始\n"
    "(no ready / in_progress / blocked steps)\n"
)
NEXT_CMD = "python3 plan_runner.py next plans/active/x.md"
STREAK_OUTPUT = (
    "Progress: 34/50\n"
    "(no ready / in_progress / blocked steps)\n"
    "Idle streak: {n}\n"
)
IDLE_LIMIT_PLUS_ONE = 4


class IdleLoopGuardTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)

    def run_hook(self, payload: dict) -> tuple[int, dict | None]:
        payload.setdefault("session_id", "sess-1")
        env = dict(os.environ, HOME=self.home.name)
        env.pop("IDLE_LOOP_GUARD_LIMIT", None)
        proc = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload),
                              capture_output=True, text=True, env=env, timeout=30)
        out = proc.stdout.strip()
        return proc.returncode, (json.loads(out) if out else None)

    def bash(self, output: str, command: str = NEXT_CMD) -> tuple[int, dict | None]:
        return self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Bash",
                              "tool_input": {"command": command},
                              "tool_response": {"stdout": output, "stderr": ""}})

    def stop(self, active: bool = True) -> tuple[int, dict | None]:
        return self.run_hook({"hook_event_name": "Stop", "stop_hook_active": active})

    def test_stops_at_approval_gate(self):
        rc, out = self.bash(GATE_OUTPUT)
        self.assertEqual(rc, 0)
        self.assertIs(out["continue"], False)
        self.assertIn("S0.6", out["stopReason"])

    def test_gate_listed_but_other_work_ready_is_fine(self):
        rc, out = self.bash("Progress: 3/9\n## Still ready (1): S2\n"
                            "## 需核准 (1): S1 — 標了 Requires-Approval\n")
        self.assertEqual((rc, out), (0, None))

    def test_same_output_three_times_stops(self):
        self.assertIsNone(self.bash("same")[1])
        self.assertIsNone(self.bash("same")[1])
        rc, out = self.bash("same")
        self.assertIs(out["continue"], False)

    def test_edit_resets_repeat_count(self):
        self.bash("same")
        self.bash("same")
        self.run_hook({"hook_event_name": "PostToolUse", "tool_name": "Edit",
                       "tool_input": {}, "tool_response": {}})
        self.assertIsNone(self.bash("other")[1])
        self.assertIsNone(self.bash("other")[1])

    def test_idle_stops_in_a_continuation_loop(self):
        outputs = ["a", "b", "c"]
        results = []
        for out in outputs:  # different command each round, same last output pattern
            self.bash("x", command=f"echo {out}")
            self.bash("x", command="git status")
            results.append(self.stop()[1])
        # rounds 1-2 change the last command only on round 1; by round 3 it has
        # been identical for three stops in a row
        self.assertIsNone(results[0])
        self.assertIsNotNone(results[2])
        self.assertIs(results[2]["continue"], False)

    def test_human_turns_never_trip_the_stop_check(self):
        for _ in range(5):
            self.bash("x", command="git status")
            self.bash("y", command="ls")  # alternate so the PostToolUse repeat check stays quiet
            self.assertIsNone(self.stop(active=False)[1])

    def test_garbage_input_fails_open(self):
        env = dict(os.environ, HOME=self.home.name)
        for raw in ("", "not json", "[1,2]", json.dumps({"session_id": "../../etc"})):
            proc = subprocess.run([sys.executable, str(HOOK)], input=raw,
                                  capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual((proc.returncode, proc.stdout), (0, ""))

    def test_reading_plan_runner_source_is_never_counted(self):
        # Reading the script shows the same words the gate looks for; that is
        # not a run of `next`, so it must never stop the loop.
        for command in ("grep -n next scripts/plan_runner.py",
                        "sed -n '1,80p' scripts/plan_runner.py",
                        "cat scripts/plan_runner.py | grep next"):
            for _ in range(IDLE_LIMIT_PLUS_ONE):
                self.assertIsNone(self.bash(GATE_OUTPUT, command=command)[1], command)

    def test_repeated_source_reads_do_not_trip_the_repeat_check(self):
        for _ in range(IDLE_LIMIT_PLUS_ONE):
            self.assertIsNone(self.bash(GATE_OUTPUT, command="grep -n PLAN plan_runner.py")[1])

    def test_status_subcommand_is_not_counted(self):
        for _ in range(IDLE_LIMIT_PLUS_ONE):
            self.assertIsNone(
                self.bash(GATE_OUTPUT, command="python3 scripts/plan_runner.py status p.md")[1])

    def test_idle_streak_line_stops_the_loop_at_the_limit(self):
        rc, out = self.bash(STREAK_OUTPUT.format(n=3))
        self.assertEqual(rc, 0)
        self.assertIs(out["continue"], False)
        self.assertIn("3 次 next", out["stopReason"])

    def test_idle_streak_below_the_limit_passes(self):
        self.assertEqual(self.bash(STREAK_OUTPUT.format(n=2))[1], None)

    def test_idle_streak_line_from_a_non_next_command_is_ignored(self):
        self.assertIsNone(
            self.bash(STREAK_OUTPUT.format(n=3), command="grep -rn 'Idle streak' scripts/")[1])

    def test_global_format_flag_before_next_still_counts(self):
        rc, out = self.bash(STREAK_OUTPUT.format(n=3),
                            command="python3 scripts/plan_runner.py --format md next plans/x.md")
        self.assertIs(out["continue"], False)


if __name__ == "__main__":
    unittest.main()
