#!/usr/bin/env python3
"""headed-browser-guard: PreToolUse (Bash) hook that blocks commands opening an
automation browser window on macOS, where every new window can take the
keyboard focus away from the person using the machine.

Blocked, in command position only (quoted text, comments and heredoc bodies do
not count):

* `agent-browser` / `playwright-cli` with `--headed`, unless `--cdp` attaches to
  a browser that already runs;
* `playwright ... --headed | --ui | --debug`, `playwright open | codegen`;
* starting Chrome / Chromium with automation flags (`--remote-debugging-*`,
  `--user-data-dir`) without `--headless`, directly or through `open`; and
  `open` on Chrome for Testing or Chromium.

Allowed: `HEADED_OK="<reason>" <command>` (one command, the reason is logged to
~/.claude/headed-guard/allowed.jsonl), and the shared agent Chrome on port 9222
with the profile ~/.agent-chrome-profile. Handing a plain URL to the person's own
Chrome is not automation and is allowed too.

A browser started inside a script (`node x.mjs`) is invisible here;
pw-guard.cjs covers that. An internal error allows the command: this hook runs
on every Bash call, so a bug must not lock the session out.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parent.parent))  # repo checkout: scripts/

from verify_gate_cmd import _HEREDOC_BODY, parse_segments, unwrap  # noqa: E402

BROWSER_CLIS = frozenset({"agent-browser", "playwright-cli"})
RUNNERS = frozenset({"npx", "bunx", "pnpx"})
PACKAGE_MANAGERS = frozenset({"pnpm", "yarn", "npm", "bun"})
SHELLS = frozenset({"bash", "sh", "zsh"})
PLAYWRIGHT_WINDOW_FLAGS = frozenset({"--headed", "--ui", "--debug"})
PLAYWRIGHT_WINDOW_COMMANDS = frozenset({"open", "codegen"})
AUTOMATION_FLAGS = ("--remote-debugging-port", "--remote-debugging-pipe", "--user-data-dir")
CHROME = re.compile(r"google chrome|chromium|chrome for testing", re.I)
TEST_CHROME = re.compile(r"chrome for testing|chromium", re.I)
OK_ASSIGNMENT = re.compile(r"^HEADED_OK=(.+)$", re.S)
HEADED_ENV = re.compile(r"^AGENT_BROWSER_HEADED=(1|true)$", re.I)
# Only for commands the scanner cannot parse (case, process substitution ...).
FALLBACK = re.compile(
    r"(?:^|[\s;&|(])(?:agent-browser|playwright(?:-cli)?)\s[^\n;|&'\"]*--headed(?![\w=-])")

MESSAGE = """[headed-browser-guard] 已擋下：{what}
在 Mac 上開自動化瀏覽器視窗會搶走使用者的鍵盤焦點。改用下面其中一種：
1. 無畫面模式：拿掉 --headed（Playwright 用 headless: true）。截圖與 DOM 量測都能做。
2. 需要已登入的 Chrome：接 9222，指令帶 --cdp 9222，只開背景分頁。
3. PR preview 的驗收：在雲端工作階段跑。
只有使用者明確同意開視窗，才在指令前加 HEADED_OK="<理由>"，只對這一則指令有效，會留下紀錄。
不要用包成腳本等方式繞過。"""


def _flag(args: list, name: str) -> bool:
    return any(a == name or (a.startswith(name + "=")
                             and a.split("=", 1)[1].lower() not in ("false", "0")) for a in args)


def _is_shared_agent_chrome(args: list) -> bool:
    return (any(a.startswith("--user-data-dir=") and a.rstrip("/").endswith("/.agent-chrome-profile")
                for a in args) and "--remote-debugging-port=9222" in args)


def _drop_runner(texts: list) -> list:
    """`npx -y playwright test`, `pnpm exec playwright test`, `pnpm playwright` -> `playwright ...`."""
    name = os.path.basename(texts[0])
    rest = texts[1:]
    if name in PACKAGE_MANAGERS:
        if rest and rest[0] in ("exec", "dlx", "x"):
            rest = rest[1:]
    elif name not in RUNNERS:
        return texts
    while rest and rest[0].startswith("-"):
        rest = rest[1:]
    return rest or texts


def _check_browser_app(texts: list) -> str | None:
    name, args = os.path.basename(texts[0]), texts[1:]
    if name == "open":
        flags_end = args.index("--args") if "--args" in args else len(args)
        app = " ".join(args[:flags_end])
        if not CHROME.search(app):
            return None
        test_app = bool(TEST_CHROME.search(app))
    elif CHROME.search(name):
        test_app = False
    else:
        return None
    if any(a.startswith("--headless") for a in args) or _is_shared_agent_chrome(args):
        return None
    if test_app or any(a.startswith(AUTOMATION_FLAGS) for a in args):
        return "直接啟動自動化用的 Chrome"
    return None


def _check_words(words: tuple, depth: int) -> str | None:
    if any(OK_ASSIGNMENT.match(w.text) for w in words[:len(words) - len(unwrap(words))]):
        return None
    prefix = words[:len(words) - len(unwrap(words))]
    texts = [w.text for w in unwrap(words)]
    if not texts or not texts[0]:
        return None
    if os.path.basename(texts[0]) in SHELLS and depth < 3:
        for i, text in enumerate(texts[1:-1], 1):
            if re.match(r"^-[a-z]*c$", text):
                return find_headed(texts[i + 1], depth + 1)
        return None
    texts = _drop_runner(texts)
    name, args = os.path.basename(texts[0]).split("@")[0], texts[1:]
    if name in BROWSER_CLIS:
        attached = _flag(args, "--cdp")
        env = any(HEADED_ENV.match(w.text) for w in prefix)
        if (_flag(args, "--headed") or env) and not attached:
            return f"{name} --headed"
        return None
    if name == "playwright":
        for flag in sorted(PLAYWRIGHT_WINDOW_FLAGS):
            if _flag(args, flag):
                return f"playwright {flag}"
        if args and args[0] in PLAYWRIGHT_WINDOW_COMMANDS:
            return f"playwright {args[0]}"
        return None
    return _check_browser_app(texts)


def _check_segments(segments: tuple, depth: int) -> str | None:
    for seg in segments:
        for nested in seg.nested:
            found = _check_segments(nested, depth)
            if found:
                return found
        if seg.words:
            found = _check_words(seg.words, depth)
            if found:
                return found
    return None


def find_headed(command: str, depth: int = 0) -> str | None:
    """What would open a window, or None."""
    segments = parse_segments(command)
    if segments is None:
        text = _HEREDOC_BODY.sub("", command)
        found = FALLBACK.search(text)
        return found.group(0).strip()[:80] if found and "HEADED_OK=" not in text else None
    return _check_segments(segments, depth)


def allowed_reasons(command: str) -> list:
    segments = parse_segments(command) or ()
    return [m.group(1) for seg in segments for w in seg.words
            for m in [OK_ASSIGNMENT.match(w.text)] if m]


def _log(payload: dict, reasons: list) -> None:
    path = Path.home() / ".claude" / "headed-guard" / "allowed.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": payload.get("session_id"),
           "cwd": payload.get("cwd"), "reasons": reasons}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> int:
    if sys.platform != "darwin" and not os.environ.get("HEADED_GUARD_FORCE"):
        return 0
    try:
        payload = json.load(sys.stdin)
        command = (payload.get("tool_input") or {}).get("command") or ""
        what = find_headed(command) if payload.get("tool_name") == "Bash" else None
        if what:
            print(MESSAGE.format(what=what), file=sys.stderr)
            return 2
        if "HEADED_OK=" in command:
            reasons = allowed_reasons(command)
            if reasons:
                _log(payload, reasons)
    except Exception:  # fail open, see the module docstring
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
