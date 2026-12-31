"""Integration tests for scripts/worktree-cleanup.sh 的盤點覆蓋與 detached HEAD 判定。

背景：2026-10-28 live 對帳發現舊版漏掃 19 個 worktree（detached HEAD 被 continue 掉、
ROOT 外的 /private/tmp、第三層巢狀 <repo>-wt/<name>），而且沒有任何提示。
KB: wiki/learned/worktree-cleanup-script-silently-skips-detached-head-tmp-and-nested-worktrees.md

每個 test class 在 tempfile 目錄裡建一組假 git repo + bare remote，gh 用 PATH 前置的
stub 取代（只回 fixture，不會打真 GitHub）。bare remote 放在 .../github.com/fake/<name>.git，
讓腳本的 remote URL 解析得到 nwo，走得到 PR 查詢分支。

Run: cd <worktree> && python3 -m unittest scripts.tests.test_worktree_cleanup -v
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "worktree-cleanup.sh"
# macOS 上明確用系統 bash 3.2，守住腳本的相容性宣告；Linux CI 沒有差別。
BASH = "/bin/bash" if Path("/bin/bash").exists() else "bash"

GH_STUB = """#!/bin/sh
# 假 gh：只回應 `gh pr list --repo <nwo> ...`，其他呼叫一律失敗，避免測試打到真 GitHub。
echo "$*" >> "$GH_STUB_DIR/calls.log"
[ "$1" = "pr" ] && [ "$2" = "list" ] || exit 99
repo=""
while [ $# -gt 0 ]; do [ "$1" = "--repo" ] && repo="$2"; shift; done
f="$GH_STUB_DIR/$(echo "$repo" | tr '/' '_').tsv"
[ -f "$f" ] && cat "$f"
exit 0
"""


def git(*args: str, cwd: Path | None = None, env: dict | None = None) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True
    )
    return out.stdout.strip()


class World:
    """一組固定場景：ROOT 內外的主 repo、各種 worktree、gh fixture。"""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.root = base / "root"
        self.root.mkdir()
        self.env = self._make_env()
        self.repo = self.root / "repo"            # 主 repo 在 ROOT 內
        self.repo2 = base / "elsewhere" / "repo2"  # 主 repo 在 ROOT 外
        self._make_repo(self.repo, "repo")
        self._make_repo(self.repo2, "repo2")
        self.paths: dict[str, Path] = {}
        self._make_worktrees()

    def _make_env(self) -> dict:
        stub_dir = self.base / "stub"
        stub_dir.mkdir()
        gh = stub_dir / "gh"
        gh.write_text(GH_STUB)
        gh.chmod(0o755)
        gitconfig = self.base / "gitconfig"
        gitconfig.write_text(
            "[user]\n\tname = t\n\temail = t@example.com\n[init]\n\tdefaultBranch = main\n"
        )
        env = dict(os.environ)
        env.update(
            PATH=f"{stub_dir}{os.pathsep}{env.get('PATH', '')}",
            GH_STUB_DIR=str(stub_dir),
            GIT_CONFIG_GLOBAL=str(gitconfig),
            GIT_CONFIG_NOSYSTEM="1",
        )
        return env

    def _make_repo(self, path: Path, name: str) -> None:
        bare = self.base / "remotes" / "github.com" / "fake" / f"{name}.git"
        bare.parent.mkdir(parents=True, exist_ok=True)
        git("init", "--bare", "-q", "-b", "main", str(bare), env=self.env)
        path.parent.mkdir(parents=True, exist_ok=True)
        git("clone", "-q", str(bare), str(path), env=self.env)
        (path / "README").write_text("init\n")
        git("add", "README", cwd=path, env=self.env)
        git("commit", "-q", "-m", "init", cwd=path, env=self.env)
        git("push", "-q", "origin", "main", cwd=path, env=self.env)

    def _wt(self, key: str, repo: Path, path: Path, *add_args: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "-q", *add_args, str(path), "main", cwd=repo, env=self.env)
        self.paths[key] = Path(os.path.realpath(path))
        return path

    def _commit(self, wt: Path, msg: str) -> str:
        (wt / f"{msg}.txt").write_text(msg)
        git("add", ".", cwd=wt, env=self.env)
        git("commit", "-q", "-m", msg, cwd=wt, env=self.env)
        return git("rev-parse", "HEAD", cwd=wt, env=self.env)

    def _make_worktrees(self) -> None:
        r = self.root
        # (a) detached，HEAD 已在 origin/main
        self._wt("det_pushed", self.repo, r / "repo-det-pushed", "--detach")
        # (b) detached，HEAD 是本機 commit
        self._commit(self._wt("det_local", self.repo, r / "repo-det-local", "--detach"), "local")
        # (e) detached、HEAD 在 remote，但工作區 dirty
        dirty = self._wt("det_dirty", self.repo, r / "repo-det-dirty", "--detach")
        (dirty / "untracked.txt").write_text("wip")
        # (c) worktree 在 ROOT 外
        self._wt("outside", self.repo, self.base / "outside" / "wt-out", "-b", "feat/outside")
        # (d) 第三層巢狀，且主 repo 在 ROOT 外 → 只能靠 worktree 側反查找到
        self._wt("nested", self.repo2, r / "repo2-wt" / "nested", "-b", "feat/nested")
        # 有 branch、PR MERGED（squash：headRefOid == HEAD，但 rev-list > 0）
        merged = self._wt("merged", self.repo, r / "repo-merged", "-b", "feat/merged")
        merged_oid = self._commit(merged, "merged")
        git("push", "-q", "origin", "feat/merged", cwd=merged, env=self.env)
        # (f) orphan：PR 也標 MERGED 且 oid 相符，確認目錄不在時仍不會被判 remove
        orphan = self._wt("orphan", self.repo, r / "repo-orphan", "-b", "feat/orphan")
        orphan_oid = git("rev-parse", "HEAD", cwd=orphan, env=self.env)
        shutil.rmtree(orphan)
        stub = Path(self.env["GH_STUB_DIR"])
        (stub / "fake_repo.tsv").write_text(
            f"feat/merged\t11\tMERGED\t{merged_oid}\n"
            f"feat/orphan\t12\tMERGED\t{orphan_oid}\n"
            f"feat/outside\t13\tOPEN\t0000000\n"
        )
        (stub / "fake_repo2.tsv").write_text("feat/nested\t21\tOPEN\t0000000\n")

    def run(self, *flags: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [BASH, str(SCRIPT), "--root", str(self.root), *flags],
            cwd=self.base, env=self.env, capture_output=True, text=True, timeout=120,
        )

    def worktree_paths(self, repo: Path) -> list[str]:
        out = git("worktree", "list", "--porcelain", cwd=repo, env=self.env)
        return [ln[len("worktree "):] for ln in out.splitlines() if ln.startswith("worktree ")]


def row_for(output: str, path: Path) -> list[str] | None:
    for line in output.splitlines():
        tokens = line.split()
        if len(tokens) >= 3 and tokens[2] == str(path):
            return tokens
    return None


class DryRunClassificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.world = World(Path(os.path.realpath(cls._tmp.name)))
        cls.result = cls.world.run()
        cls.out = cls.result.stdout

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def action(self, key: str) -> str:
        row = row_for(self.out, self.world.paths[key])
        self.assertIsNotNone(row, f"{key} 沒出現在輸出\n{self.out}\n{self.result.stderr}")
        return row[0]

    def test_exit_ok(self) -> None:
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_a_detached_on_remote_is_remove(self) -> None:
        self.assertEqual(self.action("det_pushed"), "remove")
        row = row_for(self.out, self.world.paths["det_pushed"])
        self.assertEqual(row[1], "detached")

    def test_b_detached_not_on_remote_is_keep(self) -> None:
        self.assertEqual(self.action("det_local"), "keep")
        self.assertIn("branch -r --contains = 0", self.out)

    def test_c_worktree_outside_root_is_listed(self) -> None:
        self.assertEqual(self.action("outside"), "keep")

    def test_d_nested_third_level_is_listed(self) -> None:
        self.assertEqual(self.action("nested"), "keep")

    def test_e_detached_dirty_is_not_remove(self) -> None:
        self.assertEqual(self.action("det_dirty"), "skip-dirty")

    def test_f_orphan_is_not_remove(self) -> None:
        self.assertEqual(self.action("orphan"), "orphan")
        self.assertIn("worktree prune", self.out)
        self.assertNotIn(str(self.world.paths["orphan"]), self._removable())

    def test_merged_branch_squash_is_remove(self) -> None:
        self.assertEqual(self.action("merged"), "remove")
        self.assertIn("squash-fp", " ".join(row_for(self.out, self.world.paths["merged"])))

    def test_main_worktrees_excluded_and_total(self) -> None:
        self.assertIsNone(row_for(self.out, Path(os.path.realpath(self.world.repo))))
        self.assertIn("共 7 個（含 detached 3、orphan 1），判定可移除 2、保留 4", self.out)

    def test_gh_stub_only_pr_list(self) -> None:
        calls = (Path(self.world.env["GH_STUB_DIR"]) / "calls.log").read_text().splitlines()
        self.assertTrue(calls)
        self.assertTrue(all(c.startswith("pr list --repo fake/") for c in calls), calls)

    def _removable(self) -> list[str]:
        return [r[2] for r in (ln.split() for ln in self.out.splitlines()) if r[:1] == ["remove"]]


@unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root 讀得到 chmod 000 目錄")
class UnreadableDirTest(unittest.TestCase):
    """ROOT 下有讀不到的目錄時 find 回 1；pipefail + set -e 曾讓腳本 rc=1 且零輸出。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(Path(os.path.realpath(self._tmp.name)))
        self.locked = self.world.root / "no-perm" / "inner"
        self.locked.mkdir(parents=True)
        self.locked.chmod(0o000)

    def tearDown(self) -> None:
        self.locked.chmod(0o755)
        self._tmp.cleanup()

    def test_unreadable_dir_does_not_abort_scan(self) -> None:
        result = self.world.run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for key in ("det_pushed", "outside", "nested", "merged"):
            self.assertIsNotNone(row_for(result.stdout, self.world.paths[key]), key)
        self.assertIn("共 7 個", result.stdout)


class ApplyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(Path(os.path.realpath(self._tmp.name)))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_apply_removes_only_remove_rows_and_keeps_branch(self) -> None:
        w = self.world
        result = w.run("--fetch", "--apply")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        listed = w.worktree_paths(w.repo)
        for key in ("det_pushed", "merged"):
            self.assertFalse(w.paths[key].exists(), key)
            self.assertNotIn(str(w.paths[key]), listed, key)
        for key in ("det_local", "det_dirty", "outside", "nested"):
            self.assertTrue(w.paths[key].exists(), key)
        # 硬規則 1：branch 永遠不刪
        git("rev-parse", "--verify", "refs/heads/feat/merged", cwd=w.repo, env=w.env)
        # orphan 只提示 prune，不代跑：metadata 仍在
        self.assertIn(str(w.paths["orphan"]), listed)

    def test_apply_without_fetch_refused(self) -> None:
        result = self.world.run("--apply")
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.world.paths["det_pushed"].exists())

    def test_only_limits_apply_to_approved_paths(self) -> None:
        w = self.world
        # 核准清單只含 det_pushed；merged 也判定為 remove，但沒被核准，必須留下
        result = w.run("--fetch", "--apply", "--only", str(w.paths["det_pushed"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(w.paths["det_pushed"].exists())
        self.assertTrue(w.paths["merged"].exists())
        self.assertIn("不在 --only 核准清單內", result.stdout)
        self.assertIn(str(w.paths["merged"]), result.stdout)

    def test_only_with_non_removable_path_warns_and_keeps(self) -> None:
        w = self.world
        result = w.run("--fetch", "--apply", "--only", str(w.paths["det_dirty"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(w.paths["det_dirty"].exists())
        self.assertIn("這次不是 remove", result.stderr)
        self.assertTrue(w.paths["det_pushed"].exists())
        self.assertTrue(w.paths["merged"].exists())


class SingleRepoTest(unittest.TestCase):
    """--repo：`/worktree cleanup --here` 用的模式，只處理一個 repo，保護與全機相同。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(Path(os.path.realpath(self._tmp.name)))
        w = self.world
        # repo2 也放一個可清的，用來證明 --repo 不會動到其他 repo
        w._wt("other", w.repo2, w.root / "repo2-det", "--detach")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_only_that_repo_is_listed_fetched_and_removed(self) -> None:
        w = self.world
        git("remote", "set-url", "origin", str(w.base / "gone.git"), cwd=w.repo2, env=w.env)
        result = w.run("--repo", str(w.repo), "--fetch", "--apply")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for key in ("det_pushed", "merged"):
            self.assertFalse(w.paths[key].exists(), key)
        for key in ("other", "nested"):
            self.assertTrue(w.paths[key].exists(), key)
            self.assertIsNone(row_for(result.stdout, w.paths[key]), key)
        self.assertNotIn("fetch 失敗", result.stderr)

    def test_accepts_linked_worktree_and_repo_outside_root(self) -> None:
        w = self.world
        empty = w.base / "empty"
        empty.mkdir()
        result = w.run("--root", str(empty), "--repo", str(w.paths["nested"]))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(row_for(result.stdout, w.paths["other"])[0], "remove", result.stdout)
        self.assertIsNone(row_for(result.stdout, w.paths["merged"]))

    def test_ignored_user_file_is_kept(self) -> None:
        w = self.world
        (w.repo / ".git" / "info" / "exclude").write_text(".env.local\n")
        (w.paths["merged"] / ".env.local").write_text("mine")
        result = w.run("--repo", str(w.repo), "--fetch", "--apply")
        self.assertEqual(row_for(result.stdout, w.paths["merged"])[0], "skip-ignored", result.stdout)
        self.assertTrue((w.paths["merged"] / ".env.local").exists())
        self.assertFalse(w.paths["det_pushed"].exists())

    def test_evidence_dir_inside_another_repos_worktree_is_refused(self) -> None:
        w = self.world
        result = w.run("--repo", str(w.repo), "--fetch", "--apply",
                       "--evidence-dir", str(w.paths["other"] / "ev"))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("在某個 worktree 內", result.stderr)
        self.assertTrue(w.paths["merged"].exists())

    def test_new_branch_without_pr_is_kept(self) -> None:
        w = self.world
        w._wt("fresh", w.repo, w.root / "repo-fresh", "-b", "feat/fresh")
        result = w.run("--repo", str(w.repo), "--fetch", "--apply")
        self.assertEqual(row_for(result.stdout, w.paths["fresh"])[:2], ["keep", "no-pr"], result.stdout)
        self.assertTrue(w.paths["fresh"].exists())

    def test_inherited_git_dir_does_not_redirect_to_another_repo(self) -> None:
        w = self.world
        w.env["GIT_DIR"] = str(w.repo2 / ".git")
        try:
            rejected = w.run("--repo", str(w.base))
            result = w.run("--repo", str(w.repo), "--fetch", "--apply")
        finally:
            del w.env["GIT_DIR"]
        self.assertEqual(rejected.returncode, 1, rejected.stdout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(w.paths["other"].exists(), result.stdout)
        self.assertFalse(w.paths["det_pushed"].exists(), result.stdout)

    def test_not_a_repo_or_missing_value_is_rejected(self) -> None:
        w = self.world
        for flags in (("--repo", str(w.base)), ("--repo", str(w.base / "nope")), ("--repo",)):
            result = w.run("--fetch", "--apply", *flags)
            self.assertEqual(result.returncode, 1, flags)
            self.assertIn("--repo 需要", result.stderr)
        self.assertTrue(w.paths["merged"].exists())


class EvidenceTest(unittest.TestCase):
    """.verification/ 被 gitignore，status 看不到，但 git worktree remove 會一起刪掉。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(Path(os.path.realpath(self._tmp.name)))
        (self.world.repo / ".git" / "info" / "exclude").write_text(".verification/\n")
        self.wt = self.world.paths["merged"]
        self.proof = self.wt / ".verification" / "2026-12-27" / "證據 1.txt"
        self.proof.parent.mkdir(parents=True)
        self.proof.write_text("proof")
        self.dest = self.world.base / "evidence"
        self.copied = self.dest / self.wt.name / "2026-12-27" / "證據 1.txt"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def apply(self, *flags: str) -> subprocess.CompletedProcess:
        result = self.world.run("--fetch", "--apply", *flags)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_dry_run_marks_skip_evidence_and_lists_file(self) -> None:
        out = self.world.run().stdout
        row = row_for(out, self.wt)
        self.assertEqual(row[0], "skip-evidence")
        self.assertIn("evidence=1", row)
        self.assertIn("證據 1.txt", out)

    def test_apply_without_evidence_dir_keeps_only_that_worktree(self) -> None:
        self.apply()
        self.assertEqual(self.proof.read_text(), "proof")
        self.assertFalse(self.world.paths["det_pushed"].exists())

    def test_dry_run_with_evidence_dir_does_not_copy(self) -> None:
        out = self.world.run("--evidence-dir", str(self.dest)).stdout
        self.assertEqual(row_for(out, self.wt)[0], "remove")
        self.assertFalse(self.dest.exists())

    def test_apply_with_evidence_dir_backs_up_then_removes(self) -> None:
        self.apply("--evidence-dir", str(self.dest))
        self.assertFalse(self.wt.exists())
        self.assertEqual(self.copied.read_text(), "proof")

    def test_existing_different_backup_is_not_overwritten(self) -> None:
        self.copied.parent.mkdir(parents=True)
        self.copied.write_text("older")
        result = self.apply("--evidence-dir", str(self.dest))
        self.assertIn("沒有備份成功", result.stderr)
        self.assertEqual(self.proof.read_text(), "proof")
        self.assertEqual(self.copied.read_text(), "older")

    def test_symlinked_evidence_dir_is_kept(self) -> None:
        # .verification 本身是連結、內容在 worktree 別處的 ignored 目錄：移除會一起消失。
        (self.world.repo / ".git" / "info" / "exclude").write_text(".verification\ntmp/\n")
        target = self.wt / "tmp" / "ev"
        target.parent.mkdir()
        shutil.move(str(self.wt / ".verification"), str(target))
        (self.wt / ".verification").symlink_to("tmp/ev")
        result = self.apply("--evidence-dir", str(self.dest))
        self.assertEqual(row_for(result.stdout, self.wt)[0], "skip-evidence")
        self.assertEqual(self.proof.read_text(), "proof")

    def test_existing_backup_made_of_symlinks_is_refused(self) -> None:
        self.copied.parent.mkdir(parents=True)
        self.copied.symlink_to(self.proof)
        self.assertIn("備份裡有 symlink", self.apply("--evidence-dir", str(self.dest)).stderr)
        self.assertEqual(self.proof.read_text(), "proof")

    def test_relative_or_dotdot_evidence_dir_is_rejected(self) -> None:
        for bad in ("rel/path", f"{self.dest}/../x", f"{self.dest}/.."):
            self.assertEqual(self.world.run("--evidence-dir", bad).returncode, 1, bad)

    def assert_refused(self, dest: object) -> None:
        """整個中止：不移除任何 worktree，也不建立目的地。"""
        result = self.world.run("--fetch", "--apply", "--evidence-dir", str(dest))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("在某個 worktree 內（或無法判斷）", result.stderr)
        self.assertEqual(self.proof.read_text(), "proof")
        self.assertTrue(self.world.paths["det_pushed"].exists())

    def test_destination_in_any_worktree_is_refused(self) -> None:
        alias = self.world.base / "alias"
        alias.symlink_to(self.wt)
        for dest in (
            self.wt / ".verification" / "backup",
            f"{self.wt.parent}/./{self.wt.name}/bk",
            alias / "bk",
            self.world.paths["det_pushed"] / "bk",  # 別的 worktree 稍後也會被移除
        ):
            with self.subTest(dest=dest):
                self.assert_refused(dest)

    def test_crashed_location_check_is_not_treated_as_safe(self) -> None:
        # python 崩潰的 exit code 是 1，不能被當成「不在 worktree 內」。只讓 `python3 -` 失敗。
        stub = Path(self.world.env["GH_STUB_DIR"]) / "python3"
        stub.write_text(f'#!/bin/sh\n[ "$1" = "-" ] && exit 1\nexec "{sys.executable}" "$@"\n')
        stub.chmod(0o755)
        self.assert_refused(self.dest)

    def test_destination_symlink_back_to_source_is_refused(self) -> None:
        self.dest.mkdir()
        (self.dest / self.wt.name).symlink_to(self.wt / ".verification")
        self.assertIn("是 symlink", self.apply("--evidence-dir", str(self.dest)).stderr)
        self.assertEqual(self.proof.read_text(), "proof")

    def test_evidence_with_symlink_is_refused(self) -> None:
        # 證據只是連結，實際內容在 .verification 外面的 ignored 目錄；相對與絕對路徑都要擋。
        # 用 dist/（可重建名單）才走得到 symlink 這一關，其他目錄會先被 skip-ignored 擋下。
        (self.world.repo / ".git" / "info" / "exclude").write_text(".verification/\ndist/\n")
        raw = self.wt / "dist" / "raw.txt"
        raw.parent.mkdir()
        raw.write_text("raw")
        link = self.proof.parent / "link.txt"
        for target in (Path("../../dist/raw.txt"), raw):
            with self.subTest(target=target):
                link.unlink(missing_ok=True)
                link.symlink_to(target)
                self.assertEqual(link.read_text(), "raw")
                self.assertIn("有 symlink", self.apply("--evidence-dir", str(self.dest)).stderr)
                self.assertEqual(raw.read_text(), "raw")

    def test_nested_evidence_is_kept_even_with_evidence_dir(self) -> None:
        nested = self.wt / "apps" / "web" / ".verification" / "a.txt"
        nested.parent.mkdir(parents=True)
        nested.write_text("nested")
        result = self.apply("--evidence-dir", str(self.dest))
        self.assertEqual(row_for(result.stdout, self.wt)[0], "skip-evidence")
        self.assertIn("apps/web/.verification", result.stdout)
        self.assertEqual(nested.read_text(), "nested")


LSOF_FAILS = "#!/bin/sh\nexit 1\n"
# 只吐出別人的 cwd、沒有腳本自己：輸出不完整，不能當成掃描成功。
LSOF_PARTIAL = "#!/bin/sh\nprintf 'p1\\nfcwd\\nn/\\n'\n"
# 輸出看起來完整但 exit code 非 0。$PPID 是呼叫它的腳本。
LSOF_NONZERO = "#!/bin/sh\nprintf 'p%s\\nfcwd\\nn/\\n' \"$PPID\"\nexit 1\n"


class FailClosedTest(unittest.TestCase):
    """檢查失敗或看不到的東西一律保留。2026-12-29 逐項重現過誤刪。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.world = World(Path(os.path.realpath(self._tmp.name)))
        self.wt = self.world.paths["merged"]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return git(*args, cwd=cwd or self.wt, env=self.world.env)

    def exclude(self, *patterns: str) -> None:
        text = "".join(f"{p}\n" for p in patterns)
        (self.world.repo / ".git" / "info" / "exclude").write_text(text)

    def put(self, rel: str, text: str = "mine", base: Path | None = None) -> Path:
        path = (base or self.wt) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def apply(self) -> subprocess.CompletedProcess:
        result = self.world.run("--fetch", "--apply")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def assert_kept(self, action: str, reason: str) -> None:
        """merged 要保留並印出原因；同一批沒問題的 det_pushed 照常移除。"""
        result = self.apply()
        self.assertTrue(self.wt.exists(), result.stdout)
        self.assertEqual(row_for(result.stdout, self.wt)[0], action, result.stdout)
        self.assertIn(reason, result.stdout)
        self.assertFalse(self.world.paths["det_pushed"].exists(), result.stdout)

    def test_fetch_failure_keeps_that_repo_only(self) -> None:
        w = self.world
        other = w._wt("other", w.repo2, w.root / "repo2-det", "--detach")
        shutil.rmtree(w.base / "remotes" / "github.com" / "fake" / "repo.git")
        result = self.apply()
        for key in ("det_pushed", "merged"):
            self.assertTrue(w.paths[key].exists(), key)
            self.assertEqual(row_for(result.stdout, w.paths[key])[0], "skip-fetch")
        self.assertIn("fetch 失敗", result.stdout)
        self.assertFalse(other.exists(), result.stdout)

    def assert_lsof_blocks(self, body: str) -> None:
        w = self.world
        stub = Path(w.env["GH_STUB_DIR"]) / "lsof"
        stub.write_text(body)
        stub.chmod(0o755)
        result = w.run("--fetch", "--apply", "--kill-blockers")
        self.assertEqual(result.returncode, 0, result.stderr)
        for key in ("det_pushed", "merged"):
            self.assertTrue(w.paths[key].exists(), key)
            self.assertEqual(row_for(result.stdout, w.paths[key])[0], "skip-lsof")

    def test_lsof_failure_keeps_everything(self) -> None:
        self.assert_lsof_blocks(LSOF_FAILS)

    def test_lsof_partial_output_keeps_everything(self) -> None:
        self.assert_lsof_blocks(LSOF_PARTIAL)

    def test_lsof_nonzero_exit_keeps_everything(self) -> None:
        self.assert_lsof_blocks(LSOF_NONZERO)

    def test_ignored_user_file_is_kept(self) -> None:
        self.exclude(".env*", "notes/")
        for rel in (".env.local", "notes/我的 筆記.txt"):
            with self.subTest(rel):
                self.exclude(".env*", "notes/")
                path = self.put(rel)
                out = self.world.run().stdout
                self.assertEqual(row_for(out, self.wt)[0], "skip-ignored", out)
                self.assertIn(rel.split("/")[0], out)
                path.unlink()
        self.put(".env.local")
        self.assert_kept("skip-ignored", ".env.local")

    def test_ignored_file_differing_from_main_checkout_is_kept(self) -> None:
        self.exclude(".env.local")
        self.put(".env.local", "main", base=self.world.repo)
        self.put(".env.local", "changed")
        self.assert_kept("skip-ignored", ".env.local")

    def test_main_checkout_symlink_back_into_worktree_is_not_a_copy(self) -> None:
        self.exclude(".env.local")
        (self.world.repo / ".env.local").symlink_to(self.put(".env.local"))
        self.assert_kept("skip-ignored", ".env.local")

    def test_user_file_inside_tracked_build_dir_is_kept(self) -> None:
        self.exclude(".env.local")
        self.put("build/.env.local")
        self.put("build/keep.txt")
        self.git("add", "build/keep.txt")
        self.git("commit", "-q", "-m", "build")
        self.git("push", "-q", "origin", "HEAD:main", "--force")
        self.assert_kept("skip-ignored", "build/.env.local")

    def test_rebuildable_and_duplicated_ignored_files_do_not_block(self) -> None:
        self.exclude("node_modules", ".next/", "dist/", "*.tsbuildinfo", "__pycache__/", ".env.local")
        for rel in (
            "node_modules/a/index.js", "apps/web/node_modules/b.js", ".next/BUILD_ID",
            "dist/a.js", "tsconfig.tsbuildinfo", "x/__pycache__/a.pyc", ".husky/_/h",
        ):
            self.put(rel)
        self.put(".husky/_/.gitignore", "*")  # husky 與 venv 用自帶的 .gitignore 忽略自己
        self.put(".env.local", "same", base=self.world.repo)
        self.put(".env.local", "same")
        result = self.apply()
        self.assertFalse(self.wt.exists(), result.stdout + result.stderr)

    def test_worktree_containing_another_worktree_is_kept(self) -> None:
        # 放在可重建名單的目錄裡，確認擋下來的是巢狀檢查而不是忽略檔檢查。
        self.exclude("dist/")
        inner = self.world._wt("inner", self.world.repo, self.wt / "dist" / "in", "-b", "feat/in")
        wip = self.put("wip.txt", base=inner)
        self.assert_kept("skip-nested", str(inner))
        self.assertEqual(wip.read_text(), "mine")

    def test_untracked_file_hidden_by_config_is_dirty(self) -> None:
        self.git("config", "status.showUntrackedFiles", "no")
        path = self.put("new.txt")
        result = self.apply()
        self.assertEqual(row_for(result.stdout, self.wt)[0], "skip-dirty")
        self.assertEqual(path.read_text(), "mine")

    def test_modification_hidden_by_index_flag_is_kept(self) -> None:
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag):
                self.git("update-index", f"--{flag}", "README")
                self.put("README", "edited")
                out = self.world.run().stdout
                self.assertEqual(row_for(out, self.wt)[0], "skip-hidden", out)
                self.git("update-index", f"--no-{flag}", "README")
        self.git("update-index", "--assume-unchanged", "README")
        self.assert_kept("skip-hidden", "README")

    def test_sparse_checkout_absent_files_do_not_block(self) -> None:
        self.git("update-index", "--skip-worktree", "README")
        (self.wt / "README").unlink()
        self.apply()
        self.assertFalse(self.wt.exists())

    def test_file_appearing_after_inventory_is_kept(self) -> None:
        # 盤點之後才寫入：借 `cp`（--only 收斂清單時才呼叫）當作兩個階段之間的時間點。
        self.exclude(".env.local")
        target = self.wt / ".env.local"
        stub = Path(self.world.env["GH_STUB_DIR"]) / "cp"
        stub.write_text(f'#!/bin/sh\necho late > "{target}"\nexec /bin/cp "$@"\n')
        stub.chmod(0o755)
        result = self.world.run("--fetch", "--apply", "--only", str(self.wt))
        self.assertEqual(row_for(result.stdout, self.wt)[0], "remove", result.stdout)
        self.assertTrue(target.exists(), result.stdout)
        self.assertIn(".env.local", result.stderr)

    def test_main_checkout_reached_through_symlinked_dir_is_not_a_copy(self) -> None:
        self.exclude("*.local")
        self.put("secrets/.env.local")
        (self.world.repo / "secrets").symlink_to(self.wt / "secrets")
        self.assert_kept("skip-ignored", ".env.local")

    def test_ignored_symlink_does_not_block(self) -> None:
        # 移除只會少一個連結，內容在別處。
        self.exclude(".env.local")
        (self.wt / ".env.local").symlink_to(self.put(".env.local", base=self.world.repo))
        self.apply()
        self.assertFalse(self.wt.exists())
        self.assertTrue((self.world.repo / ".env.local").exists())

    def test_filenames_with_newlines_are_not_missed(self) -> None:
        self.exclude("*")
        self.put("\n")
        self.assertEqual(row_for(self.world.run().stdout, self.wt)[0], "skip-ignored")
        (self.wt / "\n").unlink()
        self.put("a\nb.txt", "v1")
        self.git("add", "-f", "a\nb.txt")
        self.git("commit", "-q", "-m", "newline")
        self.git("push", "-q", "origin", "HEAD:main", "--force")
        self.git("update-index", "--assume-unchanged", "a\nb.txt")
        self.put("a\nb.txt", "edited")
        self.assert_kept("skip-hidden", "b.txt")

    def test_standalone_repo_inside_build_dir_is_kept(self) -> None:
        self.exclude("dist/")
        inner = self.wt / "dist" / "deep" / "clone"
        self.git("init", "-q", str(inner))
        self.assert_kept("skip-nested", str(inner))

    def test_worktree_added_after_inventory_is_kept(self) -> None:
        self.exclude("dist/")
        inner = self.wt / "dist" / "late"
        stub = Path(self.world.env["GH_STUB_DIR"]) / "cp"
        stub.write_text(
            f'#!/bin/sh\ngit -C "{self.world.repo}" worktree add -q --detach "{inner}" main\n'
            'exec /bin/cp "$@"\n'
        )
        stub.chmod(0o755)
        result = self.world.run("--fetch", "--apply", "--only", str(self.wt))
        self.assertTrue(inner.exists(), result.stdout + result.stderr)
        self.assertIn(str(inner), result.stderr)

    def test_user_file_names_inside_ignored_build_dirs_are_kept(self) -> None:
        self.exclude("dist/", "build/", "coverage/", "node_modules/", ".venv/")
        for rel in (
            "build/.env.production", "dist/deep/er/server.KEY", "coverage/release.keystore",
            "dist/config.local.json", "node_modules/.env", ".venv/.env",
            "pages/[slug]/node_modules/.env",
            "build/.envrc", "build/.env-production", "dist/.env_local",
            "dist/node_modules/.env", "dist/x/.venv/a.key", "build/.turbo/.env",
            "build/prod.local/token", "dist/a/.env.d/deep/token",
        ):
            with self.subTest(rel):
                path = self.put(rel)
                out = self.world.run().stdout
                self.assertEqual(row_for(out, self.wt)[0], "skip-ignored", out)
                self.assertIn(f"./{rel}", out)
                path.unlink()
        self.put("build/.env.production")
        self.assert_kept("skip-ignored", "build/.env.production")

    def test_templates_and_dependency_samples_do_not_block(self) -> None:
        self.exclude("dist/", "node_modules/", ".next/", ".venv/", "next-env.d.ts", ".eslintcache")
        for rel in (
            "dist/.env.example", "dist/.env.local.sample", "dist/node_modules/p/test.pem",
            "node_modules/pkg/.env", "node_modules/pkg/key.pem", ".next/standalone/.env",
            ".venv/lib/site-packages/certifi/cacert.pem", "node_modules/pkg/.git/HEAD",
            "next-env.d.ts", ".eslintcache", "dist/.envrc.example", "dist/.env.d.example/a.txt",
            "dist/.venv/lib/x.local/a.py",
        ):
            self.put(rel)
        (self.wt / "dist" / "empty.local").mkdir()  # 空目錄沒有東西會遺失
        self.put("dist/.env", "same")
        self.put("dist/.env", "same", base=self.world.repo)
        result = self.apply()
        self.assertFalse(self.wt.exists(), result.stdout + result.stderr)

    def test_main_checkout_link_to_another_dir_in_worktree_is_not_a_copy(self) -> None:
        self.exclude("*.local", "dist/")
        self.put("secrets/.env.local")
        self.put("dist/s/.env.local")
        (self.world.repo / "secrets").symlink_to(self.wt / "dist" / "s")
        self.assert_kept("skip-ignored", "secrets/.env.local")

    def test_bare_repo_inside_build_dir_is_kept(self) -> None:
        self.exclude("dist/")
        bare = self.wt / "dist" / "mine.git"
        self.git("clone", "-q", "--bare", str(self.world.repo), str(bare))
        self.assert_kept("skip-nested", str(bare))

    def test_bare_repo_under_path_with_newline_is_kept(self) -> None:
        # 逐行讀 find 輸出時，這條路徑會被拆成兩個看似無關的 HEAD。
        self.exclude("dist/")
        bare = self.wt / "dist" / "HEAD\nx" / "mine.git"
        bare.parent.mkdir(parents=True)
        self.git("clone", "-q", "--bare", str(self.world.repo), str(bare))
        self.assert_kept("skip-nested", "x/mine.git")

    def test_commit_after_inventory_is_kept(self) -> None:
        for key in ("det_pushed", "merged"):
            with self.subTest(key):
                wt = self.world.paths[key]
                stub = Path(self.world.env["GH_STUB_DIR"]) / "cp"
                stub.write_text(
                    f'#!/bin/sh\ngit -C "{wt}" commit -q --allow-empty -m late\nexec /bin/cp "$@"\n'
                )
                stub.chmod(0o755)
                result = self.world.run("--fetch", "--apply", "--only", str(wt))
                self.assertEqual(row_for(result.stdout, wt)[0], "remove", result.stdout)
                self.assertTrue(wt.exists(), result.stdout)
                self.assertIn("HEAD", result.stderr)

    def test_files_written_during_evidence_backup_are_kept(self) -> None:
        # 只在備份證據那一次 cp 之後寫入。
        self.exclude(".verification/", ".env*")
        self.put(".verification/a.txt")
        dest = self.world.base / "evidence"
        stub = Path(self.world.env["GH_STUB_DIR"]) / "cp"
        for rel in (".env.local", ".verification/late.txt"):
            with self.subTest(rel):
                late = self.wt / rel
                stub.write_text(
                    '#!/bin/sh\n/bin/cp "$@" || exit 1\n'
                    f'case "$*" in *.verification*) (sleep 0.2; echo x > "{late}") & wait;; esac\n'
                )
                stub.chmod(0o755)
                result = self.world.run("--fetch", "--apply", "--evidence-dir", str(dest))
                self.assertTrue(late.exists(), result.stdout + result.stderr)
                late.unlink()
                shutil.rmtree(dest)

    def test_ignored_file_written_during_final_evidence_compare_is_kept(self) -> None:
        # 第一次 diff 是備份當下的比對，第二次是移除前的重查；在第二次進行中寫入。
        self.exclude(".verification/", ".env*")
        self.put(".verification/a.txt")
        late, flag = self.wt / ".env.local", self.world.base / "first-diff"
        stub = Path(self.world.env["GH_STUB_DIR"]) / "diff"
        stub.write_text(
            f'#!/bin/sh\n[ -e "{flag}" ] && echo x > "{late}"\n: > "{flag}"\n'
            'exec /usr/bin/diff "$@"\n'
        )
        stub.chmod(0o755)
        result = self.world.run(
            "--fetch", "--apply", "--evidence-dir", str(self.world.base / "evidence")
        )
        self.assertTrue(late.exists(), result.stdout + result.stderr)
        self.assertIn(".env.local", result.stderr)


if __name__ == "__main__":
    unittest.main()
