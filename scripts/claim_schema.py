#!/usr/bin/env python3
"""Claim-schema linter and extractor for evidence-gate (stdlib only).

New format: one second-level section per claim, `## <n>. <claim>`; the
evidence command lives in one bash fenced block under it; outside the block
two lines, `關鍵輸出：...` and `判定：PASS|FAIL|UNVERIFIABLE`, both required
(an UNVERIFIABLE claim writes `關鍵輸出：—`). An UNVERIFIABLE claim carries
no block.

`\\|` inside a fenced block is a SCHEMA-DEFECT when the simple command that
holds it (the line split at unquoted `|`, `;`, `&`) is an ERE/PCRE tool
(grep -E/-P, egrep, rg, awk, sed -E): there it matches a literal pipe and
silently finds nothing. Elsewhere it is only a warning
(ESCAPED-PIPE): a leftover of table escaping, or a valid BRE alternation
such as `grep 'a\\|b'`. In a legacy table cell it stays a SCHEMA-DEFECT.

`extract` wraps each claim's commands in its own `( ... )` subshell so a
`cd`, a variable or `set -e` in one claim cannot leak into the next; the
`echo "=== #n"` marker stays outside.

Appendix sections: a second-level heading that does not start with a digit
(e.g. `## 總表`, `## 檔案聯集對帳`) is NOT a claim and is not an error. It
ends the previous claim's range, and everything under it up to the next
`## <n>.` (bash blocks included) belongs to no claim: not checked by lint,
not emitted by extract. A heading that starts with a digit but is malformed
(`## 3 foo`, `## 3、foo`) is still BAD-HEADING.

`lint` and `extract` run nothing: they are plain text processing.

`run` / `render` build a ledger from a JSON file so every evidence command
executes once:

    {"claims": [{"n": 1, "pr": "1234", "category": "Features",
                 "claim": "...", "command": "git diff ...",   # null if UNVERIFIABLE
                 "verdict": "PASS", "output": ""}],           # output = cache
     "appendix": ["markdown", {"title": "檔案聯集對帳", "body": "..."}]}

`run` executes (`bash -c`, own subshell, timeout) only entries whose cache is
empty and writes stdout+stderr back atomically; `render` reads only, runs
nothing, and refuses when a non-UNVERIFIABLE entry has no cached output.

Usage:
    claim_schema.py lint <file>      issues as `<file>:<line>: <CODE>: <msg>`
    claim_schema.py extract <file>   print every block as one bash script
    claim_schema.py run <claims.json> [--only 3,7 | --all] [--timeout SEC]
    claim_schema.py render <claims.json> [-o <ledger.md>]

Exit codes: lint exits 1 when there is an error, 2 on usage error, else 0
(warnings never fail). extract exits 0, or 2 on usage error. run exits 0
(failed commands are recorded per entry), 2 on usage/IO error. render exits
1 when it refuses (missing output, or its own output fails lint), 2 on usage.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple, Optional, Sequence

VERDICTS = frozenset({"PASS", "FAIL", "UNVERIFIABLE"})
UNVERIFIABLE = "UNVERIFIABLE"
BLOCK_LANGS = frozenset({"bash", "sh"})
HEADING_RE = re.compile(r"^##\s+(?P<n>\d+)\.\s+(?P<title>.+?)\s*$")
H2_RE = re.compile(r"^##(?!#)")
DIGIT_H2_RE = re.compile(r"^##\s*\d")
VERDICT_RE = re.compile(r"^判定[：:]\s*(?P<v>.*?)\s*$")
KEY_OUTPUT_RE = re.compile(r"^關鍵輸出[：:]")
FENCE_RE = re.compile(r"^(?P<ch>`{3,}|~{3,})\s*(?P<info>[^`]*)$")
LEGACY_MARK = "證據指令"
ESCAPED_PIPE = "\\|"
EC_ERROR = "error"
EC_WARNING = "warning"
EXIT_OK, EXIT_ERRORS, EXIT_USAGE = 0, 1, 2
ECHO_FMT = 'echo "=== #{n}"'
SUBSHELL_OPEN, SUBSHELL_CLOSE = "(", ")"
ERE_TOOL_RE = re.compile(
    r"\b(?:egrep|rg|awk|gawk|mawk)\b"
    r"|\bgrep\b.*?\s(?:-[A-Za-z]*[EP][A-Za-z]*|--extended-regexp|--perl-regexp)\b"
    r"|\bsed\b.*?\s(?:-[A-Za-z]*[Er][A-Za-z]*|--regexp-extended)\b")
COMMAND_SEPARATORS = "|;&"
ERE_PIPE_MSG = ("block 內在 ERE／PCRE 指令（grep -E／-P、egrep、rg、awk、sed -E）裡寫了 `\\|`："
                "這些語法的 `\\|` 比對字面的直線，會靜默回 0 筆；交替請寫 `|`")
ESCAPED_PIPE_MSG = ("block 內出現反斜線加直線：若是表格跳脫的殘留，請拿掉反斜線；"
                    "若是 BRE 的交替（grep 'a\\|b'），可忽略或改用 grep -E 'a|b'")


class Issue(NamedTuple):
    line: int
    code: str
    message: str
    severity: str = EC_ERROR


class Block(NamedTuple):
    lang: str
    start: int
    lines: tuple[str, ...]


class Claim(NamedTuple):
    number: int
    line: int
    blocks: tuple[Block, ...]
    verdict: Optional[str]
    verdict_line: int
    has_key_output: bool = True


class Parsed(NamedTuple):
    claims: tuple[Claim, ...]
    issues: tuple[Issue, ...]
    legacy_rows: int
    legacy_line: int


class LintResult(NamedTuple):
    issues: tuple[Issue, ...]
    claims: int
    errors: int
    warnings: int


def _fence_close(line: str, opener: str) -> bool:
    s = line.strip()
    return bool(s) and set(s) == {opener[0]} and len(s) >= len(opener)


def _split_cells(row: str) -> list[str]:
    body = row.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith(ESCAPED_PIPE) else body
    return re.split(r"(?<!\\)\|", body)


def _legacy_issues(rows: Sequence[tuple[int, str]]) -> tuple[Issue, ...]:
    """rows[0] is the header; the rest are data rows (separator skipped)."""
    width = len(_split_cells(rows[0][1]))
    found: list[Issue] = []
    for ln, row in rows[1:]:
        if ESCAPED_PIPE in row:
            found.append(Issue(ln, "SCHEMA-DEFECT", "舊表格儲存格含已跳脫的直線字元，指令照字面重跑會失真"))
        elif len(_split_cells(row)) > width:
            found.append(Issue(ln, "SCHEMA-DEFECT", "舊表格儲存格含未跳脫的直線字元，欄位被切多了"))
    return tuple(found)


def _scan_fences(lines: Sequence[str]) -> tuple[list[Block], set[int]]:
    """Return all fenced blocks and the set of line numbers inside/at fences."""
    blocks: list[Block] = []
    covered: set[int] = set()
    opener, lang, start, body = "", "", 0, []
    for i, raw in enumerate(lines, start=1):
        if opener:
            covered.add(i)
            if _fence_close(raw, opener):
                blocks.append(Block(lang, start, tuple(body)))
                opener, body = "", []
            else:
                body.append(raw)
            continue
        m = FENCE_RE.match(raw.lstrip())
        if m:
            opener, start, body = m.group("ch"), i, []
            lang = (m.group("info").split() or [""])[0].lower()
            covered.add(i)
    return blocks, covered


def _scan_legacy(lines: Sequence[str], covered: set[int]) -> tuple[int, int, tuple[Issue, ...]]:
    """Find the first legacy table; return (first line, data rows, defects)."""
    for i, raw in enumerate(lines, start=1):
        if i in covered or not raw.lstrip().startswith("|") or LEGACY_MARK not in raw:
            continue
        rows = [(i, raw)]
        for j in range(i + 1, len(lines) + 1):
            row = lines[j - 1]
            if j in covered or not row.lstrip().startswith("|"):
                break
            if not re.fullmatch(r"[\s|:\-]+", row):
                rows.append((j, row))
        return i, len(rows) - 1, _legacy_issues(rows)
    return 0, 0, ()


def _build_claims(lines: Sequence[str], blocks: Sequence[Block], covered: set[int]):
    heads: list[tuple[int, int]] = []
    bounds: list[int] = []  # every heading line that ends a claim's range
    issues: list[Issue] = []
    for i, raw in enumerate(lines, start=1):
        if i in covered or not H2_RE.match(raw):
            continue
        m = HEADING_RE.match(raw)
        if m:
            heads.append((i, int(m.group("n"))))
            bounds.append(i)
        elif DIGIT_H2_RE.match(raw):
            issues.append(Issue(i, "BAD-HEADING", "二級標題不是 `## <n>. <宣稱>` 格式"))
        else:
            bounds.append(i)  # appendix heading: boundary only
    claims = []
    for ln, n in heads:
        end = next((b for b in bounds if b > ln), len(lines) + 1)
        claims.append(_claim_from_range(lines, blocks, covered, ln, n, end))
    return claims, issues


def _claim_from_range(lines, blocks, covered, ln: int, n: int, end: int) -> Claim:
    mine = tuple(b for b in blocks if ln < b.start < end and b.lang in BLOCK_LANGS)
    verdict, vline, key_output = None, 0, False
    for i in range(ln + 1, end):
        if i in covered:
            continue
        key_output = key_output or bool(KEY_OUTPUT_RE.match(lines[i - 1]))
        m = VERDICT_RE.match(lines[i - 1])
        if m and verdict is None:
            verdict, vline = m.group("v"), i
    return Claim(n, ln, mine, verdict, vline, key_output)


def parse(text: str) -> Parsed:
    lines = text.splitlines()
    blocks, covered = _scan_fences(lines)
    claims, issues = _build_claims(lines, blocks, covered)
    legacy_line, legacy_rows, defects = _scan_legacy(lines, covered)
    return Parsed(tuple(claims), tuple(issues) + defects, legacy_rows, legacy_line)


def _claim_issues(claim: Claim, expected: int) -> list[Issue]:
    out: list[Issue] = []
    if claim.number != expected:
        out.append(Issue(claim.line, "NUMBERING", f"編號應為 {expected}，實際為 {claim.number}"))
    if claim.verdict is None:
        out.append(Issue(claim.line, "NO-VERDICT", "缺少「判定：」行"))
    elif claim.verdict not in VERDICTS:
        out.append(Issue(claim.verdict_line, "BAD-VERDICT", f"判定值 {claim.verdict!r} 不是 PASS／FAIL／UNVERIFIABLE"))
    if not claim.has_key_output:
        out.append(Issue(claim.line, "NO-KEY-OUTPUT", "缺少「關鍵輸出：」行（UNVERIFIABLE 寫「關鍵輸出：—」）"))
    out.extend(_block_issues(claim))
    return out


def _block_issues(claim: Claim) -> list[Issue]:
    out: list[Issue] = []
    if claim.verdict == UNVERIFIABLE:
        if claim.blocks:
            out.append(Issue(claim.blocks[0].start, "UNEXPECTED-BLOCK", "判定為 UNVERIFIABLE 的宣稱不得有 bash block"))
        return out
    if not claim.blocks:
        out.append(Issue(claim.line, "NO-BLOCK", "缺少 bash fenced block"))
    elif len(claim.blocks) > 1:
        out.append(Issue(claim.blocks[1].start, "MULTI-BLOCK", "一條宣稱只能有一個 bash block"))
    for block in claim.blocks:
        for off, text in enumerate(block.lines, start=1):
            if _ere_command_has_escaped_pipe(text):
                out.append(Issue(block.start + off, "SCHEMA-DEFECT", ERE_PIPE_MSG))
            elif ESCAPED_PIPE in text:
                out.append(Issue(block.start + off, "ESCAPED-PIPE", ESCAPED_PIPE_MSG, EC_WARNING))
    return out


def simple_commands(line: str) -> list[str]:
    """Split one shell line at unquoted `|`, `;`, `&` (so `&&`, `||` too).

    Quotes are honored (a `|` inside '...' or "..." does not split) and a
    backslash outside single quotes escapes the next character.
    """
    parts, current, quote, index = [], [], "", 0
    while index < len(line):
        char = line[index]
        if char == "\\" and quote != "'" and index + 1 < len(line):
            current += [char, line[index + 1]]
            index += 2
            continue
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char in COMMAND_SEPARATORS:
            parts.append("".join(current))
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    return parts + ["".join(current)]


def _ere_command_has_escaped_pipe(line: str) -> bool:
    """True when a simple command holding `\\|` runs an ERE/PCRE tool (wrappers such as `git grep -E`, `sudo`, `xargs` included)."""
    return any(ESCAPED_PIPE in cmd and ERE_TOOL_RE.search(cmd) for cmd in simple_commands(line))


def lint_text(text: str, name: str) -> LintResult:
    """`name` is accepted for symmetry with the CLI; issues carry line numbers only."""
    parsed = parse(text)
    issues = list(parsed.issues)
    for idx, claim in enumerate(parsed.claims, start=1):
        issues.extend(_claim_issues(claim, idx))
    count = len(parsed.claims)
    if parsed.legacy_line:
        issues.append(Issue(parsed.legacy_line, "LEGACY-TABLE", "舊表格格式（相容到下一個 MAJOR），請改成每條宣稱一個小節", EC_WARNING))
        count += parsed.legacy_rows
    elif not parsed.claims:
        issues.append(Issue(1, "NO-CLAIMS", "沒有任何宣稱小節", EC_WARNING))
    issues.sort(key=lambda i: i.line)
    errors = sum(1 for i in issues if i.severity == EC_ERROR)
    return LintResult(tuple(issues), count, errors, len(issues) - errors)


def extract_text(text: str) -> str:
    parts: list[str] = []
    for claim in parse(text).claims:
        if claim.verdict == UNVERIFIABLE or not claim.blocks:
            continue
        parts.append(ECHO_FMT.format(n=claim.number))
        parts.append(SUBSHELL_OPEN)
        for block in claim.blocks:
            parts.extend(block.lines)
        parts.append(SUBSHELL_CLOSE)
    return "\n".join(parts) + "\n" if parts else ""


# --- run / render: build a ledger from a JSON file, each command runs once ---

DEFAULT_TIMEOUT = 120
MAX_OUTPUT_LINES = 40
MAX_OUTPUT_CHARS = 4000
SUMMARY_TITLE = "總表"
VERDICT_LABEL = {"PASS": "正確", UNVERIFIABLE: "無法佐證", "FAIL": "錯誤"}
CLAIM_FIELDS = ("pr", "category", "claim", "command", "verdict", "output")


class LedgerError(Exception):
    """Bad ledger JSON or an unusable request (reported, exit 2)."""


def load_ledger(path: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"無法讀取 {path}: {exc}") from exc
    claims = data.get("claims") if isinstance(data, dict) else None
    if not isinstance(claims, list) or not claims:
        raise LedgerError("JSON 頂層需有非空的 claims 陣列")
    for idx, c in enumerate(claims, start=1):
        _check_entry(c, idx)
    return data


def _check_entry(c: object, idx: int) -> None:
    if not isinstance(c, dict):
        raise LedgerError(f"claims[{idx}] 不是物件")
    if c.get("n") != idx:
        raise LedgerError(f"claims[{idx}] 的 n 應為 {idx}，實際為 {c.get('n')!r}")
    if c.get("verdict") not in VERDICTS:
        raise LedgerError(f"#{idx} verdict {c.get('verdict')!r} 不是 PASS／FAIL／UNVERIFIABLE")
    if not str(c.get("claim") or "").strip():
        raise LedgerError(f"#{idx} claim 為空")
    if c["verdict"] != UNVERIFIABLE and not str(c.get("command") or "").strip():
        raise LedgerError(f"#{idx} 非 UNVERIFIABLE 必須有 command")


def save_ledger(path: str, data: dict) -> None:
    """Atomic write: temp file in the same directory, then rename."""
    target = Path(path)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _has_run(c: dict) -> bool:
    return bool(str(c.get("output") or "").strip()) or c.get("ran") is True


def execute(command: str, timeout: int) -> dict:
    """Run one command in its own bash subshell; never raises on failure."""
    start = time.monotonic()
    proc = subprocess.Popen(
        ["bash", "-c", command], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, start_new_session=True)
    timed_out = False
    try:
        raw, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(proc.pid, signal.SIGKILL)
        raw, _ = proc.communicate()
    text = raw.decode("utf-8", errors="replace").rstrip()
    if timed_out:
        text = (text + "\n" if text else "") + f"[timeout after {timeout}s]"
    return {"output": text, "ran": True, "exit_code": None if timed_out else proc.returncode,
            "timed_out": timed_out, "seconds": round(time.monotonic() - start, 1)}


def run_ledger(path: str, only: Optional[set[int]], force_all: bool, timeout: int, out=sys.stdout) -> int:
    data = load_ledger(path)
    known = {c["n"] for c in data["claims"]}
    if only and not only <= known:
        raise LedgerError(f"--only 指到不存在的條目：{sorted(only - known)}")
    for c in data["claims"]:
        n = c["n"]
        if c["verdict"] == UNVERIFIABLE:
            continue
        if not (force_all or (only and n in only)) and _has_run(c):
            print(f"#{n}: 快取命中，略過", file=out)
            continue
        c.update(execute(c["command"], timeout))
        save_ledger(path, data)  # persist per entry so an interrupted run keeps its cache
        state = "timeout" if c["timed_out"] else f"exit={c['exit_code']}"
        print(f"#{n}: 已執行 {state} ({c['seconds']}s)", file=out)
    return EXIT_OK


def _one_line(text: object) -> str:
    return " ".join(str(text).split())


def _fence_for(lines: Sequence[str]) -> str:
    longest = max((len(m) for ln in lines for m in re.findall(r"`+", ln)), default=0)
    return "`" * max(3, longest + 1)


def _fenced(lang: str, lines: Sequence[str]) -> list[str]:
    fence = _fence_for(lines)
    return [fence + lang, *lines, fence]


def _excerpt(output: str) -> tuple[list[str], str]:
    """Return (lines, note). Lines are what lint will see (splitlines-normalised)."""
    lines = output.splitlines()
    kept, chars, cut = [], 0, len(lines) > MAX_OUTPUT_LINES
    for ln in lines[:MAX_OUTPUT_LINES]:
        room = MAX_OUTPUT_CHARS - chars
        if len(ln) > room:
            kept.append(ln[:max(room, 0)])
            cut = True
            break
        kept.append(ln)
        chars += len(ln) + 1
    note = ""
    if cut:
        note = f"（輸出過長，已截斷；原輸出 {len(lines)} 行、{len(output)} 字元，完整內容見 JSON 的 output）"
    return kept, note


def _cell(text: object) -> str:
    return _one_line(text).replace("|", "\\|").replace(LEGACY_MARK, "證據 指令")


def _claim_section(c: dict) -> list[str]:
    out = [f"## {c['n']}. {_one_line(c['claim'])}", ""]
    if c["verdict"] != UNVERIFIABLE:
        out += _fenced("bash", str(c["command"]).strip("\n").splitlines()) + [""]
    if c["verdict"] == UNVERIFIABLE and not str(c.get("output") or "").strip():
        return out + ["關鍵輸出：—", f"判定：{c['verdict']}", ""]
    kept, note = _excerpt(str(c.get("output") or ""))
    out.append("關鍵輸出：" + (note or "見下方輸出"))
    out += _fenced("text", kept) if kept else ["（無輸出）"]
    return out + [f"判定：{c['verdict']}", ""]


def _appendix_sections(items: Sequence[object]) -> list[str]:
    out: list[str] = []
    for i, item in enumerate(items, start=1):
        if isinstance(item, dict):
            title, body = _one_line(item.get("title") or "附錄"), str(item.get("body") or "")
        else:
            title, body = ("附錄" if len(items) == 1 else f"附錄 {i}"), str(item)
        if title[:1].isdigit():
            title = "附錄：" + title
        out += [f"## {title}", "", body.strip("\n"), ""]
    return out


def render_text(data: dict) -> str:
    """Pure function of the JSON: runs nothing. Raises LedgerError when output is missing."""
    claims = data["claims"]
    missing = [c["n"] for c in claims if c["verdict"] != UNVERIFIABLE and not _has_run(c)]
    if missing:
        raise LedgerError(f"以下條目 output 為空，請先 run：{', '.join(f'#{n}' for n in missing)}")
    out = [f"## {SUMMARY_TITLE}", "", "| # | PR# | 分類 | 說法（一行） | 判定 |", "|---|---|---|---|---|"]
    for c in claims:
        out.append(f"| {c['n']} | {_cell(c.get('pr', ''))} | {_cell(c.get('category', ''))} "
                   f"| {_cell(c['claim'])} | {VERDICT_LABEL[c['verdict']]} |")
    out.append("")
    for c in claims:
        out += _claim_section(c)
    out += _appendix_sections(data.get("appendix") or [])
    return "\n".join(out).rstrip("\n") + "\n"


def render_ledger(path: str, dest: Optional[str]) -> int:
    text = render_text(load_ledger(path))
    errors = [i for i in lint_text(text, "ledger").issues if i.severity == EC_ERROR]
    if errors:  # guarantee: never hand out a ledger that lint rejects
        for i in errors:
            print(f"render: 產出未通過 lint（第 {i.line} 行 {i.code}）：{i.message}", file=sys.stderr)
        return EXIT_ERRORS
    if dest:
        Path(dest).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return EXIT_OK


def _parse_only(raw: str) -> set[int]:
    try:
        return {int(x) for x in raw.split(",") if x.strip()}
    except ValueError as exc:
        raise LedgerError(f"--only 需為逗號分隔的整數：{raw!r}") from exc


def _cmd_ledger(argv: Sequence[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="claim_schema.py", add_help=False)
    sub = ap.add_subparsers(dest="cmd", required=True)
    rp = sub.add_parser("run", add_help=False)
    rp.add_argument("file")
    grp = rp.add_mutually_exclusive_group()
    grp.add_argument("--only")
    grp.add_argument("--all", action="store_true")
    rp.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    dp = sub.add_parser("render", add_help=False)
    dp.add_argument("file")
    dp.add_argument("-o", dest="out")
    try:
        args = ap.parse_args(list(argv))
    except SystemExit:
        print(__doc__, file=sys.stderr)
        return EXIT_USAGE
    try:
        if args.cmd == "run":
            only = _parse_only(args.only) if args.only else None
            return run_ledger(args.file, only, args.all, args.timeout)
        return render_ledger(args.file, args.out)
    except LedgerError as exc:
        print(f"claim_schema: {exc}", file=sys.stderr)
        return EXIT_ERRORS if args.cmd == "render" and "output 為空" in str(exc) else EXIT_USAGE


def _read(path: str) -> Optional[str]:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"claim_schema: 無法讀取 {path}: {exc}", file=sys.stderr)
        return None


def _cmd_lint(path: str) -> int:
    text = _read(path)
    if text is None:
        return EXIT_USAGE
    result = lint_text(text, path)
    for i in result.issues:
        print(f"{path}:{i.line}: {i.code}: {i.message}")
    print(f"摘要：{result.claims} 條宣稱，{result.errors} 個錯誤，{result.warnings} 個警告")
    return EXIT_ERRORS if result.errors else EXIT_OK


def _cmd_extract(path: str) -> int:
    text = _read(path)
    if text is None:
        return EXIT_USAGE
    parsed = parse(text)
    if parsed.legacy_line and not parsed.claims:
        print("LEGACY-TABLE: 舊表格格式沒有可抽取的 block，請改成新格式或逐條手跑", file=sys.stderr)
    sys.stdout.write(extract_text(text))
    return EXIT_OK


def main(argv: Sequence[str]) -> int:
    if argv and argv[0] in ("run", "render"):
        return _cmd_ledger(argv)
    commands = {"lint": _cmd_lint, "extract": _cmd_extract}
    if len(argv) != 2 or argv[0] not in commands:
        print(__doc__, file=sys.stderr)
        return EXIT_USAGE
    return commands[argv[0]](argv[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
