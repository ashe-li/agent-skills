"""plan_runner `next` idle streak: a run that finds no progress advances
state["idle_streak"] and leaves updated_at alone; a real move resets it.

Runs plan_runner.py as a subprocess under a temp $HOME, the way the /goal
loop runs it, so no real pointer or state file is ever touched.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parent.parent / "plan_runner.py"

GATED_PLAN = """# Idle Streak Plan

### Phase 1: Gate

- [ ] S1 Approval-gated step
  - Requires-Approval: true
  - Files: `a.py`
  - Action: do A

- [ ] S2 Follow-up step
  - Dependencies: S1
  - Files: `b.py`
  - Action: do B
"""

# Sleep long enough that a rewritten updated_at would show a different
# ISO timestamp (now_iso has one-second resolution).
TICK_SECONDS = 1.1


class IdleStreakTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.home = Path(self._tmp.name).resolve()
        (self.home / ".claude").mkdir()
        self.workdir = self.home / "work"
        self.workdir.mkdir()
        self.plan = self.home / "idle-streak-plan.md"
        self.plan.write_text(GATED_PLAN, encoding="utf-8")
        self.state_path = self.home / ".plan-state" / "idle-streak-plan.state.json"
        self.env = {**os.environ, "HOME": str(self.home)}
        init = self.run_runner("init", str(self.plan), "--no-attach")
        self.assertEqual(init.returncode, 0, msg=init.stderr)

    def run_runner(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(RUNNER), *args],
            cwd=self.workdir, env=self.env, capture_output=True, text=True, timeout=60,
        )

    def next_json(self) -> dict:
        r = self.run_runner("next", str(self.plan), "--format", "json")
        self.assertEqual(r.returncode, 0, msg=r.stderr)
        return json.loads(r.stdout)

    def stored(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def test_idle_runs_count_up_and_leave_updated_at_alone(self) -> None:
        first = self.next_json()
        self.assertEqual(first["idle_streak"], 1)
        self.assertEqual(first["awaiting_approval_steps"], ["S1"])
        stamp = self.stored()["updated_at"]

        time.sleep(TICK_SECONDS)
        self.assertEqual(self.next_json()["idle_streak"], 2)
        self.assertEqual(self.stored()["updated_at"], stamp)

        time.sleep(TICK_SECONDS)
        third = self.next_json()
        self.assertEqual(third["idle_streak"], 3)
        self.assertEqual(self.stored()["idle_streak"], 3)
        self.assertEqual(self.stored()["updated_at"], stamp)

    def test_md_output_prints_the_streak_line(self) -> None:
        self.run_runner("next", str(self.plan))
        r = self.run_runner("next", str(self.plan))
        self.assertEqual(r.returncode, 0, msg=r.stderr)
        self.assertIn("\nIdle streak: 2\n", "\n" + r.stdout)

    def test_real_progress_resets_the_streak(self) -> None:
        self.next_json()
        self.next_json()
        self.assertEqual(self.stored()["idle_streak"], 2)

        approve = self.run_runner("approve", str(self.plan), "S1")
        self.assertEqual(approve.returncode, 0, msg=approve.stderr)
        after = self.next_json()
        self.assertEqual(after["idle_streak"], 1)
        self.assertEqual(after["ready_steps_new"][0]["id"], "S1")

    def test_progress_run_does_refresh_updated_at(self) -> None:
        self.next_json()
        stamp = self.stored()["updated_at"]
        time.sleep(TICK_SECONDS)
        approve = self.run_runner("approve", str(self.plan), "S1")
        self.assertEqual(approve.returncode, 0, msg=approve.stderr)
        self.next_json()
        self.assertNotEqual(self.stored()["updated_at"], stamp)


if __name__ == "__main__":
    unittest.main()
