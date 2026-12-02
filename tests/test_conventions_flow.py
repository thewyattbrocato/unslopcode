"""conventions.py in the proposal flow: the rule file, the ledger, export, related tool hits and added practices.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import json
import subprocess
import sys
import unittest

from convrepo import ConventionCase, module, run_conventions
from helpers import SCRIPTS, SKILL
import toolskip
import _config

FN = "py-conv-function-case-001"
EXC = "py-conv-exception-name-001"
LEDGER = f"{_config.LEDGER_DIR}/rules.yaml"


def script(name, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / name), *args], capture_output=True, text=True)


class RuleFlow(ConventionCase):
    def proposed_repo(self):
        return self.two_author_repo(older=(3, 1), newer=(6, 0))

    def test_the_emitted_rule_goes_through_the_ledger_and_into_the_export(self):
        repo = self.proposed_repo()
        scratch = self.tmp()
        emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN, "--today", "2026-11-18")
        self.assertEqual(emitted.returncode, 0, emitted.stderr)
        rule = scratch / "rule.yaml"
        rule.write_text(emitted.stdout)
        ledger = repo.dir / LEDGER
        done = script("ledger.py", "--file", str(ledger), "set", FN, "accepted", "--rule", str(rule), "--note", "yes, keep it",
                      "--date", "2026-11-18")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(script("ledger.py", "--file", str(ledger), "validate").returncode, 0)
        text = ledger.read_text()
        self.assertIn("kind: repo-convention", text)
        self.assertIn("tier: instructed", text)
        self.assertIn("evidence_grade: RC", text)
        self.assertIn("corroboration: strong", text)
        self.assertIn("not that it is good", text)
        export = script("export.py", "--repo", str(repo.dir), "--file", str(ledger))
        self.assertEqual(export.returncode, 0, export.stderr)
        self.assertIn("Write Python function names in snake_case.", export.stdout)

    def test_the_rule_says_the_counts_planted_in_the_fixture(self):
        repo = self.proposed_repo()
        # five older commits add 3 snake and 1 camel def, five newer ones add 6 snake: 45 snake and 5 camel in 10 files
        emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN)
        self.assertEqual(emitted.returncode, 0, emitted.stderr)
        self.assertIn("45 of 50 sites in this repository do this (90%), in 10 files", emitted.stdout)
        self.assertIn("added by 2 authors (of 2 who added any) in 10 of the last 10 commits", emitted.stdout)
        self.assertIn("baseline: 5", emitted.stdout)
        self.assertIn("last_count: 5", emitted.stdout)

    def test_a_practice_that_is_not_proposed_has_no_rule_file(self):
        repo = self.two_author_repo(older=(6, 0), newer=(3, 1))  # falling
        emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN)
        self.assertEqual(emitted.returncode, 1)
        self.assertEqual(emitted.stdout, "")
        self.assertIn("is not proposed", emitted.stderr)
        self.assertIn("fell from", emitted.stderr)
        unknown = script("conventions.py", str(repo.dir), "--emit-rule", "zz-conv-nothing-001")
        self.assertEqual(unknown.returncode, 1)
        self.assertIn("not a known practice", unknown.stderr)

    def decided_ledger(self, repo, status, *extra):
        scratch = self.tmp()
        rule = scratch / "rule.yaml"
        rule.write_text(script("conventions.py", str(repo.dir), "--emit-rule", FN).stdout)
        ledger = scratch / "rules.yaml"
        done = script("ledger.py", "--file", str(ledger), "set", FN, status, "--rule", str(rule), "--date", "2026-11-18", *extra)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return ledger

    def test_an_id_the_ledger_holds_is_not_proposed_again(self):
        repo = self.proposed_repo()
        for status, extra in (("accepted", []), ("skipped", ["--deviation", "we keep camel case here"])):
            ledger = self.decided_ledger(repo, status, *extra)
            data = self.conv(repo.dir, "--ledger", str(ledger))
            result = self.practice(data, FN)
            self.assertFalse(result["proposed"])
            self.assertEqual(result["reason"], f"already in the ledger as {status}")
            self.assertEqual(data["proposals"], [])

    def test_a_deferred_id_comes_back_when_its_date_has_passed(self):
        repo = self.proposed_repo()
        ledger = self.decided_ledger(repo, "deferred", "--revisit-after", "2026-12-01")
        before = self.practice(self.conv(repo.dir, "--ledger", str(ledger), "--today", "2026-11-20"), FN)
        after = self.practice(self.conv(repo.dir, "--ledger", str(ledger), "--today", "2026-12-02"), FN)
        self.assertFalse(before["proposed"])
        self.assertTrue(after["proposed"])

    def test_a_ledger_that_does_not_validate_is_refused_with_its_message(self):
        repo = self.proposed_repo()
        bad = self.tmp() / "rules.yaml"
        bad.write_text("format: nonsense\n")
        code, _, error = run_conventions(repo.dir, "--ledger", str(bad))
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", error)
        self.assertTrue(error.strip())


class ToolHits(ConventionCase):
    def exception_repo(self, bare=0):
        repo = self.repo()
        body = "try:\n    run()\nexcept ValueError as exc:\n    log(exc)\n"
        for index in range(12):
            extra = "try:\n    run()\nexcept:\n    pass\n" if index < bare else ""
            repo.commit("alder" if index % 2 else "birch", {f"m{index}.py": body + extra + module(1, 0, f"m{index}")})
        return repo

    def test_related_check_hits_come_from_the_detect_result_given(self):
        repo = self.exception_repo()
        detect = self.tmp() / "detect.json"
        detect.write_text(json.dumps({
            "checks": [{"id": "py-err-001", "tool": "ruff", "hits": 3}, {"id": "py-err-003", "tool": "ruff", "hits": 5},
                       {"id": "py-sql-001", "tool": "ruff", "hits": 9}],
            "skipped": [{"id": "py-err-002", "tool": "ruff", "reason": "ruff is not installed"}],
        }))
        result = self.practice(self.conv(repo.dir, "--detect", str(detect)), EXC)
        self.assertEqual(result["tool_hits"], [
            {"check": "py-err-001", "tool": "ruff", "hits": 3},
            {"check": "py-err-002", "skipped": "ruff is not installed"},
            {"check": "py-err-003", "tool": "ruff", "hits": 5},
            {"check": "py-err-004", "not_run": True},
        ])

    def test_without_a_detect_result_the_hits_are_unknown_not_zero(self):
        repo = self.exception_repo()
        data = self.conv(repo.dir)
        self.assertIsNone(self.practice(data, EXC)["tool_hits"])
        self.assertEqual(self.practice(data, FN)["tool_hits"], [])

    @toolskip.skip_unless_on_path("ruff")
    def test_hits_match_what_detect_reports_with_the_real_ruff(self):
        repo = self.exception_repo(bare=4)
        detected = script("detect.py", str(repo.dir), "--checks", str(SKILL / "assets" / "catalog" / "python.yaml"),
                          "--skip-tool", "eslint", "--skip-tool", "ast-grep")
        self.assertEqual(detected.returncode, 2, detected.stderr)  # eslint and ast-grep skipped at the request: inconclusive
        detect = self.tmp() / "detect.json"
        detect.write_text(detected.stdout)
        hits = {h["check"]: h for h in self.practice(self.conv(repo.dir, "--detect", str(detect)), EXC)["tool_hits"]}
        self.assertEqual(hits["py-err-001"]["hits"], 4)  # the four bare `except:` the fixture plants


class AddedPractices(ConventionCase):
    EXTRA = """practices:
  - id: py-conv-quote-style-001
    title: "Python strings use one quote"
    languages:
      - python
    over: lines
    by: variants
    variants:
      - name: "double quotes"
        match: "= \\"[a-z]+\\"$"
      - name: "single quotes"
        match: "= '[a-z]+'$"
    instruction: "Write Python strings in {variant}."
"""

    def test_a_practice_added_by_data_is_measured(self):
        repo = self.repo()
        for index in range(12):
            repo.commit("alder" if index % 2 else "birch", {f"m{index}.py": 'a = "one"\nb = "two"\n' + ("c = 'x'\n" if index == 0 else "")})
        extra = self.tmp() / "extra.yaml"
        extra.write_text(self.EXTRA)
        result = self.practice(self.conv(repo.dir, "--practices", str(extra)), "py-conv-quote-style-001")
        self.assertEqual((result["practice"], result["sites"]["follow"], result["sites"]["break"]), ("double quotes", 24, 1))
        self.assertTrue(result["proposed"])

    def test_a_file_with_windows_line_endings_counts_like_one_with_unix_endings(self):
        repo = self.repo()
        for index in range(6):
            body = 'a = "one"\r\nb = "two"\r\n' if index % 2 else 'a = "one"\nb = "two"\n'
            repo.commit("alder" if index % 2 else "birch", {f"m{index}.py": body})
        extra = self.tmp() / "extra.yaml"
        extra.write_text(self.EXTRA)
        result = self.practice(self.conv(repo.dir, "--practices", str(extra)), "py-conv-quote-style-001")
        self.assertEqual(result["sites"]["total"], 12)
        self.assertEqual(result["trend"]["older"]["sites"] + result["trend"]["newer"]["sites"], 12)

    def test_bad_practice_data_is_refused_with_the_file_and_the_problem(self):
        repo = self.repo()
        repo.commit("alder", {"a.py": "x = 1\n"})
        base = self.EXTRA
        cases = {
            "not a regex": base.replace('"= \\"[a-z]+\\"$"', '"(["'),
            "no slot": base.replace("{variant}", "the way"),
            "duplicate id": base.replace("py-conv-quote-style-001", FN),
            "unknown field": base.replace("over: lines", "over: lines\n    colour: blue"),
            "one variant": base.split("      - name: \"single quotes\"")[0] + "    instruction: \"Use {variant}.\"\n",
            "two capture groups": base.split("    by: variants")[0] + "    by: value\n    match: \"(a)(b)\"\n    instruction: \"Use {variant}.\"\n",
            "not yaml": "practices:\n\t- x",
        }
        for label, text in cases.items():
            extra = self.tmp() / "extra.yaml"
            extra.write_text(text)
            code, _, error = run_conventions(repo.dir, "--practices", str(extra))
            self.assertEqual(code, 2, f"{label}: {error}")
            self.assertNotIn("Traceback", error, label)
            self.assertIn("extra.yaml", error, label)


if __name__ == "__main__":
    unittest.main()
