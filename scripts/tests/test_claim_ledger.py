"""claim_schema.py 的附錄段落規則與 run／render 子指令測試。

守住：附錄標題不報 BAD-HEADING 且其 block 不算進宣稱、`## 3 foo` 仍報錯、
extract 不抽附錄；run 只對無快取的條目執行（用計數檔驗）、--only／--all、
失敗與 timeout 不中斷其他條；render 不執行指令、缺 output 拒絕、產出必過 lint。
fixture 內容一律虛構。

Run: python3 -m unittest scripts.tests.test_claim_ledger -v
"""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import claim_schema as cs  # noqa: E402

CLI = SCRIPTS_DIR / "claim_schema.py"
LEDGER5 = Path(__file__).resolve().parent / "fixtures" / "claims" / "ledger-5.json"
BT = "`" * 3


def section(n: int, cmd: str = "echo ok") -> str:
    return f"## {n}. 宣稱 {n}\n\n{BT}bash\n{cmd}\n{BT}\n\n關鍵輸出：ok\n判定：PASS\n"


def codes(text: str) -> list[str]:
    return [i.code for i in cs.lint_text(text, "f.md").issues]


def cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True)


def entry(n: int, command: str | None, verdict: str = "PASS", output: str = "") -> dict:
    return {"n": n, "pr": "1", "category": "Features", "claim": f"說法 {n}",
            "command": command, "verdict": verdict, "output": output}


class AppendixLint(unittest.TestCase):
    def test_appendix_heading_is_not_an_error(self) -> None:
        self.assertEqual(codes(section(1) + "\n## 總表\n\n內容\n"), [])

    def test_appendix_block_not_counted_into_last_claim(self) -> None:
        text = section(1) + f"\n## 檔案聯集對帳\n\n{BT}bash\necho a\n{BT}\n\n{BT}bash\necho b\n{BT}\n"
        self.assertEqual(codes(text), [])
        self.assertEqual(cs.lint_text(text, "f").claims, 1)

    def test_appendix_before_first_claim(self) -> None:
        text = f"## 總表\n\n{BT}bash\necho x\n{BT}\n\n" + section(1)
        self.assertEqual(codes(text), [])

    def test_appendix_verdict_line_not_taken_by_claim(self) -> None:
        text = "## 1. 宣稱\n\n" + f"{BT}bash\necho a\n{BT}\n\n關鍵輸出：a\n\n## 附錄\n\n判定：PASS\n"
        self.assertIn("NO-VERDICT", codes(text))

    def test_digit_leading_malformed_headings_still_error(self) -> None:
        self.assertIn("BAD-HEADING", codes(section(1) + "\n## 3 foo\n"))
        self.assertIn("BAD-HEADING", codes(section(1) + "\n## 3、foo\n"))

    def test_extract_skips_appendix_blocks(self) -> None:
        text = section(1) + f"\n## 附錄\n\n{BT}bash\necho SHOULD-NOT-APPEAR\n{BT}\n"
        out = cs.extract_text(text)
        self.assertIn("echo ok", out)
        self.assertNotIn("SHOULD-NOT-APPEAR", out)
        self.assertEqual(out.count("=== #"), 1)


class Workdir(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.json = self.tmp / "claims.json"

    def write(self, claims: list[dict], appendix=None) -> None:
        data = {"claims": claims}
        if appendix is not None:
            data["appendix"] = appendix
        self.json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def read(self) -> dict:
        return json.loads(self.json.read_text(encoding="utf-8"))

    def counter(self, name: str) -> str:
        return f"echo x >> {self.tmp / name}; echo ran-{name}"

    def count(self, name: str) -> int:
        f = self.tmp / name
        return len(f.read_text().splitlines()) if f.exists() else 0

    def run_py(self, only=None, all_=False, timeout=cs.DEFAULT_TIMEOUT) -> str:
        buf = io.StringIO()
        cs.run_ledger(str(self.json), only, all_, timeout, out=buf)
        return buf.getvalue()


class RunCommand(Workdir):
    def test_cache_hit_does_not_rerun(self) -> None:
        self.write([entry(1, self.counter("a")), entry(2, self.counter("b"))])
        self.run_py()
        self.run_py()
        self.assertEqual((self.count("a"), self.count("b")), (1, 1))
        self.assertIn("快取命中", self.run_py())

    def test_only_reruns_selected_entries(self) -> None:
        self.write([entry(1, self.counter("a")), entry(2, self.counter("b"))])
        self.run_py()
        self.run_py(only={2})
        self.assertEqual((self.count("a"), self.count("b")), (1, 2))

    def test_all_reruns_everything(self) -> None:
        self.write([entry(1, self.counter("a")), entry(2, self.counter("b"))])
        self.run_py()
        self.run_py(all_=True)
        self.assertEqual((self.count("a"), self.count("b")), (2, 2))

    def test_failing_command_does_not_stop_others(self) -> None:
        self.write([entry(1, "echo bad >&2; exit 3"), entry(2, "echo fine")])
        self.run_py()
        data = self.read()["claims"]
        self.assertEqual(data[0]["exit_code"], 3)
        self.assertIn("bad", data[0]["output"])
        self.assertEqual(data[1]["output"], "fine")

    def test_timeout_is_recorded_and_others_continue(self) -> None:
        self.write([entry(1, "sleep 30"), entry(2, "echo after")])
        self.run_py(timeout=1)
        data = self.read()["claims"]
        self.assertTrue(data[0]["timed_out"])
        self.assertIn("timeout", data[0]["output"])
        self.assertEqual(data[1]["output"], "after")

    def test_unverifiable_is_never_executed(self) -> None:
        self.write([entry(1, self.counter("a"), verdict="UNVERIFIABLE")])
        self.run_py(all_=True)
        self.assertEqual(self.count("a"), 0)

    def test_empty_output_command_is_cached_after_first_run(self) -> None:
        self.write([entry(1, f"echo x >> {self.tmp / 'c'}")])
        self.run_py()
        self.run_py()
        self.assertEqual(self.count("c"), 1)

    def test_each_command_has_its_own_subshell(self) -> None:
        self.write([entry(1, "FOO=1; cd /; echo $FOO"), entry(2, "echo [$FOO] $(pwd | wc -c)")])
        self.run_py()
        self.assertTrue(self.read()["claims"][1]["output"].startswith("[]"))

    def test_no_temp_files_left_behind(self) -> None:
        self.write([entry(1, "echo a")])
        self.run_py()
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["claims.json"])

    def test_cli_only_option_and_bad_arguments(self) -> None:
        self.write([entry(1, self.counter("a"))])
        self.assertEqual(cli("run", str(self.json)).returncode, 0)
        self.assertEqual(cli("run", str(self.json), "--only", "1").returncode, 0)
        self.assertEqual(self.count("a"), 2)
        self.assertEqual(cli("run", str(self.json), "--only", "9").returncode, 2)
        self.assertEqual(cli("run", str(self.json), "--only", "x").returncode, 2)
        self.assertEqual(cli("run", str(self.json), "--only", "1", "--all").returncode, 2)
        self.assertEqual(cli("run", str(self.tmp / "none.json")).returncode, 2)
        self.assertEqual(cli("run").returncode, 2)

    def test_invalid_ledger_json_is_rejected(self) -> None:
        for bad in ([], [entry(2, "echo")], [entry(1, None)], [dict(entry(1, "echo"), verdict="MAYBE")],
                    [dict(entry(1, "echo"), claim="  ")], ["x"]):
            self.write(bad)
            self.assertEqual(cli("run", str(self.json)).returncode, 2, bad)
        self.json.write_text("{not json")
        self.assertEqual(cli("render", str(self.json)).returncode, 2)


class RenderCommand(Workdir):
    def render(self) -> str:
        return cs.render_text(cs.load_ledger(str(self.json)))

    def assert_lints_clean(self, text: str) -> None:
        result = cs.lint_text(text, "l.md")
        self.assertEqual(result.errors, 0, [i for i in result.issues])

    def test_refuses_when_output_missing_and_lists_entries(self) -> None:
        self.write([entry(1, "echo a", output="a"), entry(2, "echo b"), entry(3, "echo c")])
        proc = cli("render", str(self.json))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("#2", proc.stderr)
        self.assertIn("#3", proc.stderr)
        self.assertNotIn("#1", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def test_render_executes_nothing(self) -> None:
        self.write([entry(1, self.counter("a"), output="cached")])
        cli("render", str(self.json))
        self.assertEqual(self.count("a"), 0)

    def test_summary_table_and_labels(self) -> None:
        self.write([entry(1, "e", "PASS", "o"), entry(2, None, "UNVERIFIABLE"), entry(3, "e", "FAIL", "o")])
        text = self.render()
        self.assertTrue(text.startswith("## 總表"))
        self.assertIn("| 1 | 1 | Features | 說法 1 | 正確 |", text)
        self.assertIn("| 2 | 1 | Features | 說法 2 | 無法佐證 |", text)
        self.assertIn("| 3 | 1 | Features | 說法 3 | 錯誤 |", text)
        self.assert_lints_clean(text)

    def test_hostile_content_still_lints_clean(self) -> None:
        hostile = [
            f"a\n{BT}\nb\n{'`' * 5}\nc",
            "x|y | z\n| 證據指令 | b |",
            "a\\|b and a\\\\|b",
            "## 1. fake\n## 總表\n判定：PASS\n關鍵輸出：fake",
            "tail\x0c```````\n ## 9. x",
            "~~~\nstill text\n~~~",
            "",
        ]
        claims = [entry(i, f"echo '{i}' | cat\ncat <<'X'\n{BT}\nX", output=out) for i, out in enumerate(hostile, 1)]
        claims[0]["claim"] = "含 | 與 \\| 與 `code` 與 證據指令 的說法"
        claims[1]["claim"] = "多行\n說法 第二行"
        claims[2]["command"] = "printf 'a\\|b\\n' | grep 'a\\|b'"  # BRE alternation: warning only
        claims[-1]["output"], claims[-1]["ran"] = "", True
        self.write(claims, appendix=["純文字", {"title": "3 數字開頭標題", "body": f"{BT}bash\necho z\n{BT}"}])
        text = self.render()
        self.assert_lints_clean(text)
        self.assertEqual(cs.lint_text(text, "l").claims, len(hostile))
        self.assertEqual(cs.extract_text(text).count("=== #"), len(hostile))

    def test_long_output_is_truncated_with_note(self) -> None:
        big = "\n".join(f"line {i} " + "y" * 50 for i in range(500))
        self.write([entry(1, "echo a", output=big)])
        text = self.render()
        self.assertIn("已截斷", text)
        self.assertIn("500 行", text)
        self.assertLess(len(text), cs.MAX_OUTPUT_CHARS + 2000)
        self.assert_lints_clean(text)

    def test_single_huge_line_is_truncated(self) -> None:
        self.write([entry(1, "echo a", output="z" * 100000)])
        text = self.render()
        self.assertLess(len(text), 8000)
        self.assert_lints_clean(text)

    def test_appendix_is_last_and_not_counted(self) -> None:
        self.write([entry(1, "echo a", output="a")],
                   appendix=[{"title": "檔案聯集對帳", "body": f"{BT}bash\necho one\n{BT}\n\n{BT}bash\necho two\n{BT}"}])
        text = self.render()
        self.assertGreater(text.index("## 檔案聯集對帳"), text.index("## 1. "))
        self.assert_lints_clean(text)
        self.assertNotIn("echo one", cs.extract_text(text))

    def test_appendix_that_breaks_lint_is_refused_not_emitted(self) -> None:
        self.write([entry(1, "echo a", output="a")], appendix=["## 7、壞的\n\n文字"])
        out = self.tmp / "ledger.md"
        proc = cli("render", str(self.json), "-o", str(out))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("BAD-HEADING", proc.stderr)
        self.assertFalse(out.exists())

    def test_ere_escaped_pipe_command_is_refused(self) -> None:
        self.write([entry(1, "grep -E 'a\\|b' f", output="x")])
        self.assertEqual(cli("render", str(self.json)).returncode, 1)

    def test_output_flag_writes_file(self) -> None:
        self.write([entry(1, "echo a", output="a")])
        out = self.tmp / "ledger.md"
        proc = cli("render", str(self.json), "-o", str(out))
        self.assertEqual((proc.returncode, proc.stdout), (0, ""))
        self.assertEqual(cli("lint", str(out)).returncode, 0)


class Sample5Fixture(Workdir):
    def test_run_twice_then_render_and_lint(self) -> None:
        shutil.copy(LEDGER5, self.json)
        self.run_py()
        first = self.read()
        again = self.run_py()
        self.assertEqual(again.count("快取命中"), 4)  # 4 runnable entries; the UNVERIFIABLE one is silent
        self.assertEqual(self.read(), first)
        self.assertEqual(first["claims"][4]["exit_code"], 3)
        self.assertIn("```", first["claims"][1]["output"])
        out = self.tmp / "ledger.md"
        self.assertEqual(cli("render", str(self.json), "-o", str(out)).returncode, 0)
        proc = cli("lint", str(out))
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("5 條宣稱，0 個錯誤", proc.stdout)
        self.assertNotIn("echo appendix-block", cs.extract_text(out.read_text(encoding="utf-8")))


if __name__ == "__main__":
    unittest.main()
