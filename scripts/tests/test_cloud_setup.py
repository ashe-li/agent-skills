"""scripts/cloud-setup.sh 的行為測試。

守住四件事：技能與資安規則會連到 checkout、重跑不重複也不報錯、既有的同名檔案
不被蓋掉、clone 失敗時仍以 0 結束（Setup script 非 0 會讓雲端 session 起不來）。
來源用本機的暫存 git repo，不連網路。

Run: python3 -m unittest scripts.tests.test_cloud_setup -v
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "cloud-setup.sh"


class CloudSetupTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.src = self.root / "src"
        for rel in ("alpha/SKILL.md", "beta/SKILL.md", "docs/readme.md",
                    "rules/security-guidance/claude-security-guidance.md"):
            path = self.src / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rel, encoding="utf-8")
        self.git("init", "-q", "-b", "main")
        self.commit("first")
        self.checkout = self.home / "Documents" / "agent-skills"
        self.skills = self.home / ".claude" / "skills"

    def git(self, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
             "-C", str(self.src), *args],
            check=True, capture_output=True,
        )

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_setup(self, repo: str | None = None) -> subprocess.CompletedProcess:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(self.home),
            "AGENT_SKILLS_REPO": repo or self.src.as_uri(),
            "GIT_TERMINAL_PROMPT": "0",
        }
        return subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True,
                              text=True, check=False)

    def test_links_skills_and_guidance_but_not_other_directories(self) -> None:
        proc = self.run_setup()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(p.name for p in self.skills.iterdir()), ["alpha", "beta"])
        self.assertEqual((self.skills / "alpha").resolve(), self.checkout / "alpha")
        guidance = self.home / ".claude" / "claude-security-guidance.md"
        self.assertTrue(guidance.is_symlink() and guidance.exists())

    def test_rerun_picks_up_new_commit_and_skill(self) -> None:
        self.run_setup()
        (self.src / "gamma").mkdir()
        (self.src / "gamma" / "SKILL.md").write_text("gamma", encoding="utf-8")
        self.commit("second")
        proc = self.run_setup()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("SKIP", proc.stdout)
        self.assertTrue((self.skills / "gamma" / "SKILL.md").exists())

    def test_existing_skill_is_kept(self) -> None:
        mine = self.skills / "alpha"
        mine.mkdir(parents=True)
        (mine / "SKILL.md").write_text("mine", encoding="utf-8")
        proc = self.run_setup()
        self.assertEqual(proc.returncode, 0)
        self.assertIn("SKIP", proc.stdout)
        self.assertEqual((mine / "SKILL.md").read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.skills / "beta").is_symlink())

    def test_local_changes_in_checkout_are_kept(self) -> None:
        self.run_setup()
        edited = self.checkout / "alpha" / "SKILL.md"
        edited.write_text("wip", encoding="utf-8")
        (self.src / "alpha" / "SKILL.md").write_text("upstream", encoding="utf-8")
        self.commit("second")
        proc = self.run_setup()
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(edited.read_text(encoding="utf-8"), "wip")

    def test_clone_failure_exits_zero(self) -> None:
        proc = self.run_setup(repo=(self.root / "missing").as_uri())
        self.assertEqual(proc.returncode, 0)
        self.assertIn("WARN", proc.stderr)
        self.assertFalse(self.skills.exists())


if __name__ == "__main__":
    unittest.main()
