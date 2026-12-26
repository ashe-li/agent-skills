#!/usr/bin/env python3
"""Install, check or remove the headed browser guard.

    python3 scripts/headed_guard/install.py            # install or update
    python3 scripts/headed_guard/install.py --check
    python3 scripts/headed_guard/install.py --uninstall

Files are copied to ~/.claude/headed-guard/ instead of being used from the
checkout: NODE_OPTIONS points at one of them, and node refuses to start when
that file is missing, for example after a branch switch. settings.json is
backed up, then edited additively and replaced atomically.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = (HERE / "headed_browser_guard.py", HERE / "pw-guard.cjs",
           HERE.parent / "verify_gate_cmd.py", HERE.parent / "verify_gate_refs.py")


def _paths() -> tuple:
    claude = Path.home() / ".claude"
    return claude / "headed-guard", claude / "settings.json"


def _hook_command(target: Path) -> str:
    # python3 exits 2 on a missing file, which PreToolUse reads as "block".
    script = target / "headed_browser_guard.py"
    return f'[ -f "{script}" ] || exit 0; python3 "{script}"'


def _node_flag(target: Path) -> str:
    return f'--require "{target / "pw-guard.cjs"}"'


def _load(settings: Path) -> dict:
    if not settings.exists():
        return {}
    data = json.loads(settings.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("settings.json 不是 JSON object")
    return data


def _save(settings: Path, data: dict) -> None:
    real = settings.resolve()  # settings.json may be a symlink into a dotfiles repo
    real.parent.mkdir(parents=True, exist_ok=True)
    if real.exists():
        shutil.copy2(real, real.with_name(f"{real.name}.bak.{time.strftime('%Y%m%d%H%M%S')}"))
    fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=".settings-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    if real.exists():
        shutil.copymode(real, tmp)
    os.replace(tmp, real)


def _strip(data: dict, target: Path) -> dict:
    """`data` without this guard's entries; everything else is untouched."""
    data = json.loads(json.dumps(data))
    groups = data.get("hooks", {}).get("PreToolUse")
    if groups is not None:
        kept = []
        for group in groups:
            hooks = group.get("hooks", [])
            rest = [h for h in hooks if "headed_browser_guard.py" not in h.get("command", "")]
            if rest or not hooks:
                kept.append({**group, "hooks": rest} if len(rest) != len(hooks) else group)
        if kept:
            data["hooks"]["PreToolUse"] = kept
        else:
            del data["hooks"]["PreToolUse"]
            if not data["hooks"]:
                del data["hooks"]
    env = data.get("env", {})
    if _node_flag(target) in env.get("NODE_OPTIONS", ""):
        value = " ".join(env["NODE_OPTIONS"].replace(_node_flag(target), "").split())
        if value:
            env["NODE_OPTIONS"] = value
        else:
            del env["NODE_OPTIONS"]
            if not env:
                del data["env"]
    return data


def _with_guard(data: dict, target: Path) -> dict:
    data = _strip(data, target)
    data.setdefault("hooks", {}).setdefault("PreToolUse", []).append(
        {"matcher": "Bash",
         "hooks": [{"type": "command", "command": _hook_command(target), "timeout": 10}]})
    env = data.setdefault("env", {})
    env["NODE_OPTIONS"] = " ".join(filter(None, [env.get("NODE_OPTIONS"), _node_flag(target)]))
    return data


def install() -> int:
    target, settings = _paths()
    current = _load(settings)  # parse before touching anything
    target.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        tmp = target / f".{source.name}.tmp"
        shutil.copyfile(source, tmp)
        os.replace(tmp, target / source.name)
    wanted = _with_guard(current, target)
    if wanted != current:
        _save(settings, wanted)
    print("已安裝。已開著的 Claude Code session 也會套用，不必重開；"
          "安裝前就在執行的 node 程式（例如 Playwright MCP）要重新啟動才會套用。")
    return check()


def check() -> int:
    target, settings = _paths()
    data = _load(settings)
    commands = [h.get("command", "") for g in data.get("hooks", {}).get("PreToolUse", [])
                for h in g.get("hooks", [])]
    results = [(f"檔案 {s.name} 與 repo 相同", (target / s.name).is_file()
                and (target / s.name).read_bytes() == s.read_bytes()) for s in SOURCES]
    results.append(("settings.json 有 PreToolUse hook", _hook_command(target) in commands))
    results.append(("settings.json 的 NODE_OPTIONS 有 pw-guard",
                    _node_flag(target) in data.get("env", {}).get("NODE_OPTIONS", "")))
    for label, ok in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {label}")
    return 0 if all(ok for _, ok in results) else 1


def uninstall() -> int:
    target, settings = _paths()
    current = _load(settings)
    wanted = _strip(current, target)
    if wanted != current:
        _save(settings, wanted)
    print(f"已從 settings.json 移除。{target} 的檔案保留，因為開著的 session 可能還在用；"
          "全部重開後可自行刪除。")
    return 0


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--uninstall", action="store_true")
    args = parser.parse_args(argv)
    try:
        return check() if args.check else uninstall() if args.uninstall else install()
    except (OSError, ValueError) as error:
        print(f"失敗，settings.json 未變更：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
