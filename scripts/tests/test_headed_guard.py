"""headed_guard：Bash hook、node preload 與安裝腳本。

Run: python3 -m unittest scripts.tests.test_headed_guard -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD_DIR = Path(__file__).resolve().parent.parent / "headed_guard"
sys.path.insert(0, str(GUARD_DIR))

from headed_browser_guard import find_headed  # noqa: E402

CHROME = '"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"'

BLOCKED = (
    "agent-browser open https://x.test --headed",
    "cd /repo && AGENT_BROWSER_SESSION=a agent-browser --headed open https://x.test",
    "AGENT_BROWSER_HEADED=1 agent-browser open https://x.test",
    "playwright-cli -s=n open https://x.test --headed",
    "npx playwright test e2e/a.spec.ts --headed",
    "pnpm exec playwright test --headed 2>&1 | tail -20",
    "pnpm playwright test --ui",
    "npx -y playwright@1.66.1 codegen https://x.test",
    "timeout 60 npx playwright test --debug",
    'bash -c "npx playwright test --headed"',
    'OUT=$(npx playwright test --headed); echo "$OUT"',
    'open -g -n -a "Google Chrome for Testing" --args --remote-debugging-port=9444',
    'open -na "Google Chrome" --args --user-data-dir=/tmp/p',
    f"{CHROME} --remote-debugging-port=9333 --user-data-dir=/tmp/p &",
    "diff <(npx playwright test --headed) expected",
    'HEADED_OK="" agent-browser open https://x.test --headed',
    'HEADED_OK=ok true; agent-browser open https://x.test --headed',
)

ALLOWED = (
    "agent-browser open https://x.test",
    "agent-browser open https://x.test --headed=false",
    "agent-browser --cdp 9222 tab new https://x.test --headed",
    "npx playwright test",
    "npx playwright show-trace trace.zip",
    'echo "npx playwright test --headed"',
    'git commit -m "docs: playwright test --headed is blocked"',
    "grep -rn 'agent-browser open --headed' .",
    "cat <<'EOF' > note.md\nagent-browser open x --headed\nEOF",
    "# playwright test --headed\nls",
    'HEADED_OK="使用者同意看畫面" npx playwright test --headed',
    'open -g -na "Google Chrome" --args --remote-debugging-port=9222 '
    "--user-data-dir=$HOME/.agent-chrome-profile",
    f"{CHROME} --headless=new --user-data-dir=/tmp/p --screenshot https://x.test",
    f'{CHROME} "https://x.test"',
    'open -a "Google Chrome" https://x.test',
    "open report.html",
    "ls chromium/",
    "",
)


class FindHeaded(unittest.TestCase):
    def test_blocked(self):
        for command in BLOCKED:
            with self.subTest(command):
                self.assertIsNotNone(find_headed(command))

    def test_allowed(self):
        for command in ALLOWED:
            with self.subTest(command):
                self.assertIsNone(find_headed(command))


class HookProcess(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)

    def run_hook(self, stdin: str, script=GUARD_DIR / "headed_browser_guard.py"):
        env = {**os.environ, "HOME": str(self.home), "HEADED_GUARD_FORCE": "1"}
        return subprocess.run([sys.executable, str(script)], input=stdin, env=env,
                              capture_output=True, text=True, timeout=30)

    @staticmethod
    def payload(command: str) -> str:
        return json.dumps({"tool_name": "Bash", "session_id": "s1", "cwd": "/repo",
                           "tool_input": {"command": command}})

    def test_block_exits_2_with_alternatives(self):
        result = self.run_hook(self.payload("agent-browser open x --headed"))
        self.assertEqual(result.returncode, 2)
        self.assertIn("--cdp 9222", result.stderr)

    def test_allow_is_silent(self):
        result = self.run_hook(self.payload("ls"))
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_bad_input_fails_open(self):
        for stdin in ("", "not json", "[]", '{"tool_name":"Bash","tool_input":null}'):
            with self.subTest(stdin):
                self.assertEqual(self.run_hook(stdin).returncode, 0)

    def test_exception_is_logged(self):
        self.run_hook(self.payload('HEADED_OK="看動畫" agent-browser open x --headed'))
        rows = (self.home / ".claude/headed-guard/allowed.jsonl").read_text(encoding="utf-8")
        self.assertEqual(json.loads(rows)["reasons"], ["看動畫"])


class Install(unittest.TestCase):
    ORIGINAL = {
        "env": {"NODE_OPTIONS": "--max-old-space-size=8192", "FOO": "1"},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": "python3 ~/.claude/hooks/other.py"}]}],
            "Stop": [{"hooks": []}]},
        "model": "opus",
    }

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="home with space "))
        self.addCleanup(shutil.rmtree, self.home)
        self.settings = self.home / ".claude/settings.json"
        self.settings.parent.mkdir()

    def run_install(self, *args):
        return subprocess.run([sys.executable, str(GUARD_DIR / "install.py"), *args],
                              env={**os.environ, "HOME": str(self.home)},
                              capture_output=True, text=True, timeout=30)

    def read(self):
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def test_round_trip_keeps_existing_settings(self):
        self.settings.write_text(json.dumps(self.ORIGINAL))
        self.assertEqual(self.run_install().returncode, 0)
        first = self.read()
        self.assertEqual(first["hooks"]["PreToolUse"][0], self.ORIGINAL["hooks"]["PreToolUse"][0])
        self.assertTrue(first["env"]["NODE_OPTIONS"].startswith("--max-old-space-size=8192 --require "))
        self.assertEqual(self.run_install().returncode, 0)
        self.assertEqual(self.read(), first)  # idempotent
        self.assertEqual(self.run_install("--check").returncode, 0)
        self.assertEqual(self.run_install("--uninstall").returncode, 0)
        self.assertEqual(self.read(), self.ORIGINAL)
        self.assertEqual(self.run_install("--check").returncode, 1)
        self.assertTrue(list(self.settings.parent.glob("settings.json.bak.*")))

    def test_fresh_home_and_uninstall_leaves_empty_settings(self):
        self.assertEqual(self.run_install().returncode, 0)
        self.assertEqual(self.run_install("--uninstall").returncode, 0)
        self.assertEqual(self.read(), {})

    def test_invalid_settings_are_not_touched(self):
        self.settings.write_text("{ broken")
        self.assertEqual(self.run_install().returncode, 1)
        self.assertEqual(self.settings.read_text(), "{ broken")
        self.assertFalse((self.home / ".claude/headed-guard").exists())

    def test_installed_copy_works_and_missing_copy_does_not_block(self):
        self.run_install()
        command = self.read()["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        stdin = HookProcess.payload("agent-browser open x --headed")
        env = {**os.environ, "HOME": str(self.home), "HEADED_GUARD_FORCE": "1"}

        def run():
            return subprocess.run(["bash", "-c", command], input=stdin, env=env,
                                  capture_output=True, text=True, timeout=30).returncode
        self.assertEqual(run(), 2)
        (self.home / ".claude/headed-guard/headed_browser_guard.py").unlink()
        self.assertEqual(run(), 0)


FAKE_PLAYWRIGHT = """
class BrowserType {
  constructor(name) { this._name = name; this._playwright = { _defaultLaunchOptions: undefined }; }
  name() { return this._name; }
  async launch(o = {}) {
    if (process.env.OLD && o.channel === 'chromium') throw new Error('Unsupported chromium channel "chromium"');
    return o;
  }
  async launchPersistentContext(dir, o = {}) { return o; }
}
module.exports = { chromium: new BrowserType('chromium'), firefox: new BrowserType('firefox') };
"""


@unittest.skipUnless(shutil.which("node"), "node 不存在")
class NodePreload(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="with space "))
        self.addCleanup(shutil.rmtree, self.dir)
        package = self.dir / "node_modules/playwright"
        package.mkdir(parents=True)
        (package / "index.js").write_text(FAKE_PLAYWRIGHT)

    def node(self, body: str, **env):
        script = self.dir / "x.cjs"
        script.write_text("(async()=>{" + body + "})().catch(e=>console.log('ERR '+e.message))")
        base = {k: v for k, v in os.environ.items() if k not in ("HEADED_OK", "NODE_OPTIONS")}
        guard = GUARD_DIR / "pw-guard.cjs"
        result = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60,
                                env={**base, "NODE_OPTIONS": f'--require "{guard}"',
                                     "HEADED_GUARD_FORCE": "1", **env})
        return result.stdout.strip()

    LAUNCH = ("const pw=require('playwright');"
              "console.log(JSON.stringify(await pw.{0}.launch({1})))")

    def launch(self, browser="chromium", options="{headless:false}", **env):
        body = self.LAUNCH.replace("{0}", browser).replace("{1}", options)
        return json.loads(self.node(body, **env))

    def test_headed_becomes_headless(self):
        self.assertEqual(self.launch(), {"headless": True, "devtools": False, "channel": "chromium"})
        self.assertNotIn("channel", self.launch("firefox"))
        self.assertEqual(self.launch(options="{headless:false,channel:'chrome'}")["channel"], "chrome")

    def test_old_playwright_retries_without_channel(self):
        self.assertEqual(self.launch(OLD="1"), {"headless": True, "devtools": False})

    def test_runner_defaults_are_covered(self):
        out = self.node("const pw=require('playwright');"
                        "pw.chromium._playwright._defaultLaunchOptions={headless:false};"
                        "console.log(JSON.stringify(await pw.chromium.launch()))")
        self.assertTrue(json.loads(out)["headless"])

    def test_headless_and_exception_are_untouched(self):
        self.assertEqual(self.launch(options="{headless:true}"), {"headless": True})
        self.assertEqual(self.launch(HEADED_OK="看畫面"), {"headless": False})

    def test_playwright_mcp_browser_start_becomes_headless(self):
        # Playwright MCP bundles its own Playwright, so only the spawn is visible.
        chrome = self.dir / "Google Chrome"
        chrome.write_text('#!/bin/sh\necho "$@"\n')
        chrome.chmod(0o755)
        body = ("const cp=require('child_process');console.log(cp.spawnSync(" + json.dumps(str(chrome))
                + ",['--remote-debugging-pipe','--user-data-dir=/tmp/ms-playwright-mcp/p'%s]).stdout+'')")
        self.assertIn("--headless=new", self.node(body % ""))
        self.assertEqual(self.node(body % ",'--headless'").count("--headless"), 1)
        self.assertNotIn("--headless", self.node(body % "", HEADED_OK="看畫面"))

    def test_automation_chrome_spawn_is_refused_and_others_run(self):
        spawn = "const cp=require('child_process');"
        out = self.node(spawn + "cp.spawnSync('open',['-g','-n','-a','Google Chrome for Testing'])")
        self.assertIn("已擋下", out)
        out = self.node(spawn + "console.log(cp.spawnSync('echo',['ok']).stdout+'')")
        self.assertEqual(out, "ok")
        out = self.node(spawn + "const r=await require('util').promisify(cp.execFile)('echo',['ok']);"
                        "console.log(r.stdout.trim())")
        self.assertEqual(out, "ok")


if __name__ == "__main__":
    unittest.main()
