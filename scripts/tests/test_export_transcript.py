"""ask-advisor 逐字稿匯出：誰說的話要分清楚、憑證要遮、短版不丟使用者訊息且編號與完整版一致。

Run: python3 -m unittest scripts.tests.test_export_transcript -v
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "ask-advisor/scripts/export_transcript.py"
spec = importlib.util.spec_from_file_location("export_transcript", SCRIPT)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)

SESSION = "0000aaaa-1111-2222-3333-444455556666"


def user(content, **extra):
    return {"type": "user", "message": {"content": content}, **extra}


def assistant(*blocks):
    return {"type": "assistant", "message": {"content": list(blocks)}}


def parse(*rows):
    return mod.parse(json.dumps(r) for r in rows)


class Attribution(unittest.TestCase):
    def kinds(self, *rows):
        return [e.kind for e in parse(*rows)]

    def test_human_and_legacy_rows_are_user(self):
        self.assertEqual(self.kinds(user("a", origin={"kind": "human"}), user("b")), ["user"] * 2)

    def test_automated_messages_are_not_user(self):
        rows = (
            user("hook", isMeta=True, hookFeedback=True),
            user("done", origin={"kind": "task-notification"}),
            {"type": "attachment", "attachment": {
                "type": "queued_command", "prompt": "<task-notification>x</task-notification>"}},
        )
        self.assertEqual(self.kinds(*rows), ["auto"] * 3)

    def test_mid_turn_message_is_user(self):
        row = {"type": "attachment", "attachment": {"type": "queued_command", "prompt": "KB"}}
        self.assertEqual(self.kinds(row), ["user"])

    def test_shell_output_is_not_user_but_the_command_is(self):
        rows = (user("<bash-input>ls</bash-input>"), user("<bash-stdout>x</bash-stdout><bash-stderr></bash-stderr>"),
                user("<local-command-stdout>x</local-command-stdout>"))
        self.assertEqual(self.kinds(*rows), ["user", "auto", "auto"])

    def test_compact_summary(self):
        self.assertEqual(self.kinds(user("s", isCompactSummary=True)), ["summary"])

    def test_skips_noise(self):
        rows = (
            user("skill body", isMeta=True),
            user("inner", isSidechain=True),
            assistant({"type": "thinking", "thinking": "hidden"}),
            user("<system-reminder>r</system-reminder>"),
            {"type": "attachment", "attachment": {"type": "date"}},
            {"type": "mode"},
        )
        self.assertEqual(self.kinds(*rows), [])

    def test_tool_blocks(self):
        entries = parse(
            assistant({"type": "text", "text": "hi"},
                      {"type": "tool_use", "name": "Read", "input": {"p": "檔"}}),
            user([{"type": "tool_result", "is_error": True,
                   "content": [{"type": "text", "text": "boom"}]}]),
        )
        self.assertEqual([e.kind for e in entries], ["assistant", "tool_use", "tool_result"])
        self.assertIn("檔", entries[1].text)
        self.assertEqual(entries[2].text, "（失敗）boom")

    def test_duplicate_uuid_and_broken_line(self):
        row = json.dumps(user("once", uuid="u1"))
        self.assertEqual(len(mod.parse([row, row, '{"type": "us', "[]"])), 1)


class Redaction(unittest.TestCase):
    def test_secret_shapes(self):
        body = "a1B2" * 8
        samples = {
            "sk": "sk-" + "ant-" + body,
            "github": "gh" + "p_" + body,
            "aws": "AK" + "IA" + "ABCD1234EFGH5678",
            "jwt": "ey" + "J" + body + "." + body + "." + body,
            "bearer": "Authorization: Bearer " + body,
            "kv": 'DB_PASSWORD="' + body + '"',
            "url": "postgres://user:" + body + "@host/db",
            "pem": "-----BEGIN " + "PRIVATE KEY-----\n" + body,
        }
        for name, sample in samples.items():
            with self.subTest(name):
                out = mod.redact(sample)
                self.assertIn(mod.REDACTED, out)
                self.assertNotIn(body, out)
                self.assertNotIn("ABCD1234EFGH5678", out)

    def test_plain_text_untouched(self):
        text = "input_tokens 1234, see https://example.com/a?b=c"
        self.assertEqual(mod.redact(text), text)

    def test_redacts_inside_tool_arguments(self):
        value = "Zq8vN3kLw2Pt"
        token = "ghp_" + "a1B2" * 8
        inputs = (
            {"command": f'DB_PASSWORD="{value}" psql'},
            {"command": 'curl -d \'{"api_key": "' + value + '"}\''},
            {"content": f"x\n{token}"},
            {"command": "use sk_" + "live_" + "a1B2" * 6},
            {"password": value},
            {"password": f'ab"{value}'},
            {"edits": [{"new_string": f"SECRET='{value}'"}]},
        )
        for data in inputs:
            with self.subTest(data=data):
                block = {"type": "tool_use", "name": "Bash", "input": data}
                text = [e for e in mod.assistant_entries([block]) if e][0].text
                self.assertIn(mod.REDACTED, text)
                self.assertNotIn(value, text)
                self.assertNotIn("a1B2a1B2", text)

    def test_redacts_escaped_json_in_results(self):
        self.assertNotIn("Zq8vN3kLw2Pt", mod.redact(r'{\"password\": \"Zq8vN3kLw2Pt\"}'))

    def test_redacts_common_command_and_config_forms(self):
        v = "Zq8vN3kLw2Pt"
        samples = (
            f"psql --password {v}", f"cli --token '{v}'", f'["--token", "{v}"]', f"curl -u admin:{v} https://h",
            f"redis://:{v}@h", f"Authorization: token {v}", f"Cookie: session={v}; a=b",
            f'Cookie: session="{v}"; a=b', f'Cookie: a=b; s="{v}"', f"curl -H 'Cookie: s=\"{v}\"' https://h",
            json.dumps({"password": f'ab"{v}'}), json.dumps(json.dumps({"password": f'ab"{v}'})),
            json.dumps(["--token", f'ab"{v}']), json.dumps({"name": "DB_PASSWORD", "value": f'ab"{v}'}),
            f'cli --token "ab\\"{v}"', f'curl -u "admin:ab\\"{v}" https://h', f'"password": "ab\\"{v}',
            json.dumps({"name": "DB_PASSWORD", "value": v}), json.dumps(json.dumps({"name": "DB_PASSWORD", "value": v})),
            f"PASSPHRASE={v}", f"private_key={v}", f"DB_PWD={v}", "PASS" + f'WORD="Abcdefgh1;{v}"', "PASS" + f'WORD="Ab1,{v}"',
            "glsa" + f"_{v}{v}", "npm" + f"_{v}{v}", "hf" + f"_{v}{v}", "GOC" + f"SPX-{v}{v}",
            "-----BEGIN PGP " + f"PRIVATE KEY BLOCK-----\n{v}\n-----END PGP PRIVATE KEY BLOCK-----",
        )
        for sample in samples:
            with self.subTest(sample):
                self.assertNotIn(v, mod.redact(sample))

    def test_ordinary_commands_untouched(self):
        for text in ("PWD=/Users/someone/project", "git push -u origin feat/x", "--max-tokens 4096",
                     "docker run --user 1000 image", "這個 token 的用量", "cookie: 中文說明不是憑證", 'password=""'):
            with self.subTest(text):
                self.assertEqual(mod.redact(text), text)

    def test_long_word_does_not_stall(self):
        for unit in ("a-", "eyJ-", "token", 'token="', 'cookie="', "\\", '"', " ", " -u "):
            with self.subTest(unit):
                started = time.monotonic()
                mod.redact(unit * (40_000 // len(unit)))
                self.assertLess(time.monotonic() - started, 3)

    def test_redacts_before_clipping(self):
        secret = "sk-" + "Z9" * 40
        limit = mod.LIMITS["tool_result"]
        raw = "x" * (limit * 7 // 10 - 6) + " " + secret + "y " * limit
        entry = mod.make_entry("tool_result", raw)
        self.assertNotIn("Z9Z9", entry.text)


class Brief(unittest.TestCase):
    ENTRIES = (
        mod.Entry("user", "u" * 50), mod.Entry("summary", "s" * 50),
        mod.Entry("assistant", "a" * 50), mod.Entry("summary", "S" * 50),
        mod.Entry("tool_result", "1" * 50), mod.Entry("user", "v" * 50),
        mod.Entry("assistant", "b" * 50),
    )

    def test_keeps_users_last_summary_and_recent_run(self):
        self.assertEqual(mod.select_recent(self.ENTRIES, 200), (0, 3, 5, 6))
        self.assertEqual(mod.select_recent(self.ENTRIES, 250), (0, 3, 4, 5, 6))

    def test_recent_run_survives_when_users_fill_the_budget(self):
        self.assertIn(6, mod.select_recent(self.ENTRIES, 150))

    def test_recent_run_is_contiguous(self):
        entries = (
            mod.Entry("assistant", "small"), mod.Entry("tool_result", "x" * 500),
            mod.Entry("assistant", "last"),
        )
        self.assertEqual(mod.select_recent(entries, 60), (2,))

    def test_numbering_matches_full_and_gap_is_named(self):
        brief = mod.render_brief(self.ENTRIES, (0, 3, 5, 6), Path("/t/x.full.md"))
        full = mod.render_full(self.ENTRIES)
        self.assertIn("/t/x.full.md", brief)
        self.assertIn("（第 2 到 3 則未收錄", brief)
        for heading in ("## [1] 使用者", "## [4] compact 摘要", "## [7] 主模型"):
            self.assertIn(heading, brief)
            self.assertIn(heading, full)

    def test_brief_clips_tool_output_but_not_user(self):
        long = "x" * 1_400
        result, spoken = mod.tighten((mod.Entry("tool_result", long), mod.Entry("user", long)))
        self.assertLess(len(result.text), 700)
        self.assertEqual(spoken.text, long)

    def test_many_user_messages_stay_near_the_limit(self):
        entries = tuple(mod.Entry("user", f"{i:03d}" + "u" * 5_997) for i in range(40))
        short = mod.tighten(entries, 30_000)
        self.assertEqual(short[0], entries[0])
        self.assertEqual(short[-2:], entries[-2:])
        self.assertTrue(all(s.text.startswith(e.text[:3]) for s, e in zip(short, entries)))
        self.assertLess(sum(len(e.text) for e in short), 30_000)

    def test_clip_keeps_head_and_tail(self):
        out = mod.clip("H" + "x" * 100 + "T", 20)
        self.assertTrue(out.startswith("H") and out.endswith("T"))
        self.assertIn("省略 82 字", out)


class Cli(unittest.TestCase):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_export_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "p"
            project.mkdir()
            (project / f"{SESSION}.jsonl").write_text(json.dumps(user("要求")), encoding="utf-8")
            out = Path(tmp) / "t.md"
            argv = ("--session", SESSION, "--projects-dir", tmp, "--out", str(out))
            code, stdout, _ = self.run_main(*argv)
            self.assertEqual(code, 0)
            full = Path(tmp) / "t.full.md"
            self.assertEqual(stdout.splitlines()[:2], [str(out), str(full)])
            for path in (out, full):
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertIn("## [1] 使用者\n\n要求", path.read_text(encoding="utf-8"))
            self.assertEqual(self.run_main(*argv)[0], 2)

    def test_failed_brief_leaves_no_full_copy_and_bad_unicode_is_written(self):
        entries = (mod.Entry("user", "bad \ud83d end"),)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "t.md"
            mod.write_pair(entries, out, 100)
            self.assertIn("bad ? end", out.read_text(encoding="utf-8"))
            (Path(tmp) / "t.full.md").unlink()
            with self.assertRaises(FileExistsError):
                mod.write_pair(entries, out, 100)
            self.assertFalse((Path(tmp) / "t.full.md").exists())

    def test_unknown_or_unsafe_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            for session in (SESSION, "../../etc/passwd", "*" * 10):
                with self.subTest(session):
                    code, _, err = self.run_main("--session", session, "--projects-dir", tmp)
                    self.assertEqual(code, 2)
                    self.assertIn("找不到", err)


if __name__ == "__main__":
    unittest.main()
