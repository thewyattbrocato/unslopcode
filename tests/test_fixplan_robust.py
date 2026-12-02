"""fixplan.py at its edges: an unwritable plan file, what the text claims, the ast-grep command in the plan, wording and counts.

Every test runs `fixplan.py` as a command against a throwaway repository with a shim for the tool, and reads the text, the exit
code, the JSON and the folders from outside. Nothing here reads the script's source.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import shlex
import unittest
from pathlib import Path

from fixplan_support import FixCase, delete_lines, ruff_item
from test_fixplan_cli import PROJECT


class Setup(FixCase):
    def ready(self, extra=None, sites=(1, 2)):
        root = self.repo({**PROJECT, **(extra or {})})
        self.shim("ruff", [ruff_item(root, "src/shop/cart.py", "F401", n, fix=delete_lines(n)) for n in sites])
        return root, self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})


class UnwritablePlanFile(Setup):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(os.geteuid() == 0, "a superuser can write to a read-only folder")
    def test_a_plan_file_that_cannot_be_written_is_a_refusal_with_one_message_and_nothing_left_behind(self):
        root, checks = self.ready()
        folder = self.scratch / "locked"
        folder.mkdir()
        folder.chmod(0o555)
        self.addCleanup(folder.chmod, 0o755)
        code, out, err, plan = self.run_plan(root, checks=checks, plan_name="locked/plan.json")
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIn("plan.json", err)
        self.assertEqual(out, "")  # no text that says a plan was written
        self.assertEqual(os.listdir(folder), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_write_that_fails_after_the_temporary_file_exists_removes_it(self):
        import fixplan
        folder = self.scratch / "out"
        folder.mkdir()
        real_replace = os.replace

        def failing(source, target):
            raise OSError(28, "No space left on device")

        os.replace = failing
        try:
            with self.assertRaises(fixplan.Refusal) as caught:
                fixplan.write_plan(str(folder / "plan.json"), {"a": 1})
        finally:
            os.replace = real_replace
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(os.listdir(folder), [])  # neither the plan nor its temporary file


class WhatTheTextSays(Setup):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_text_states_what_the_command_writes_and_does_not_claim_to_have_measured_that_nothing_changed(self):
        root, checks = self.ready()
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertNotIn("changed nothing", out)
        self.assertIn("This is a plan only. This command writes only the plan file, outside the repository", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tree_with_an_untracked_file_is_reported_clean_only_for_tracked_files(self):
        root, checks = self.ready()
        Path(root, "scratch.txt").write_text("untracked\n")
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        (line,) = [line for line in out.splitlines() if line.startswith("Working tree")]
        self.assertIn("tracked", line)
        self.assertIn("clean", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_site_in_one_file_is_not_printed_as_1_sites(self):
        root, checks = self.ready(sites=(1,))
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"][0]["counts"]["sites"], 1)
        self.assertIn("Batch 1 of 1: 1 site in 1 file", out)
        self.assertNotIn("1 sites", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_ledger_is_named_as_a_missing_ledger_not_as_a_status(self):
        root, checks = self.ready()
        code, out, err, plan = self.run_plan(root, checks=checks, recorded=True)
        self.assertEqual(code, 2)
        self.assertNotIn("rule-x-001 is no ledger", err)
        self.assertIn("there is no ledger", err)
        code, out, err, plan = self.run_plan(root, checks=checks)  # planned anyway: the blocker and the text say it too
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["ledger"]["status"], "no ledger")
        self.assertIn("there is no ledger, so the rule is not accepted", plan["f2_blockers"])
        self.assertNotIn("rule-x-001 is no ledger", out)
        self.assertNotIn("the rule is no ledger", out)


class AstGrepApplyCommand(FixCase):
    RULE = "id: no-print\nlanguage: Python\nrule:\n  pattern: print($A)\nfix: logging.info($A)\n"
    FILES = {"pyproject.toml": "[project]\nname = 'x'\nversion = '1'\n", "conftest.py": "import pytest\n", "src/a.py": "print(1)\nprint(2)\n",
             "tests/test_a.py": "from src.a import x\n"}

    def match(self, line, start, end):
        return {"text": "print(1)", "range": {"byteOffset": {"start": start, "end": end}, "start": {"line": line - 1, "column": 0},
                                              "end": {"line": line - 1, "column": 8}},
                "file": "src/a.py", "lines": "print(1)", "language": "Python", "ruleId": "no-print", "severity": "hint",
                "replacement": "logging.info(1)", "replacementOffsets": {"start": start, "end": end}}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_apply_command_in_the_plan_has_no_placeholder_that_looks_like_a_value_and_says_what_to_put_there(self):
        root = self.repo(self.FILES)
        self.shim("ast-grep", [self.match(1, 0, 8), self.match(2, 9, 17)], version="ast-grep 0.51.0")
        checks = self.checks_file({"id": "rule-x-001", "method": "ast-grep", "ref": "rule.yml", "fix": "safe"})
        Path(checks).with_name("rule.yml").write_text(self.RULE)
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        argv = plan["batches"][0]["apply"]["argv"]
        value = argv[argv.index("--config") + 1]
        self.assertNotEqual(value, "<empty config>")
        self.assertTrue(value.startswith("<") and value.endswith(">") and "sgconfig.yml" in value, value)  # a placeholder, and it says it is one
        self.assertEqual(shlex.split(plan["batches"][0]["apply"]["shell"]), argv)


if __name__ == "__main__":
    unittest.main()
