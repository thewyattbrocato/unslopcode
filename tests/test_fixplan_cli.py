"""The command line of fixplan.py: the ledger gate, refusals, exit codes, and what the text and the JSON say."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import unittest
from pathlib import Path

from fixplan_support import FixCase, delete_lines, git, hash_tree, ruff_item
import _config

PROJECT = {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n", "src/shop/__init__.py": "",
           "src/shop/cart.py": "import os\nimport sys\n", "tests/test_cart.py": "from shop.cart import total\n"}


class Cli(FixCase):
    def setup_repo(self, extra=None, diagnostics=True):
        root = self.repo({**PROJECT, **(extra or {})})
        found = [ruff_item(root, "src/shop/cart.py", "F401", n, fix=delete_lines(n)) for n in (1, 2)] if diagnostics else []
        self.shim("ruff", found)
        return root, self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})


class LedgerGate(Cli):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_accepted_rule_is_planned_without_any_flag(self):
        root, checks = self.setup_repo(self.ledger_file("accepted"))
        code, out, err, plan = self.run_plan(root, checks=checks, recorded=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["ledger"], {"path": f"{_config.LEDGER_DIR}/rules.yaml", "status": "accepted"})
        self.assertEqual(plan["f2_blockers"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_is_not_accepted_is_refused_with_its_status(self):
        for status in ("proposed", "skipped"):
            with self.subTest(status):
                root, checks = self.setup_repo(self.ledger_file(status))
                code, out, err, plan = self.run_plan(root, checks=checks, recorded=True)
                self.assertEqual(code, 2, err)
                self.assertIn(status, err)
                self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_ledger_and_a_rule_missing_from_the_ledger_are_refused(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks, recorded=True)
        self.assertEqual(code, 2)
        self.assertIn("no ledger", err)
        root, checks = self.setup_repo(self.ledger_file("accepted", rule_id="py-other-001"))
        code, out, err, plan = self.run_plan(root, checks=checks, recorded=True)
        self.assertEqual(code, 2)
        self.assertIn("not in the ledger", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_allow_unrecorded_plans_anyway_and_records_that_the_next_step_must_refuse(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["ledger"]["status"], "no ledger")
        self.assertIn("there is no ledger, so the rule is not accepted", plan["f2_blockers"])
        self.assertIn("fixapply.py would refuse to start until", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_does_not_validate_is_refused_even_with_allow_unrecorded(self):
        root, checks = self.setup_repo({f"{_config.LEDGER_DIR}/rules.yaml": "format: nonsense\n"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 2)
        self.assertIn("ledger", err)


class CheckList(Cli):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_checks_the_plan_lists_state_the_line_cap_it_was_made_with_and_leave_no_placeholder_unfilled(self):
        root, checks = self.setup_repo(self.ledger_file("accepted"))
        code, out, err, plan = self.run_plan(root, "--max-lines", "137", checks=checks, recorded=True)
        self.assertEqual(code, 0, err)
        lines_step = next(c for c in plan["checks"] if c["name"] == "changed-lines-belong-to-reported-sites")
        self.assertIn("at most 137", lines_step["run"])  # the cap the apply step enforces, as the plan was asked to make it
        for check in plan["checks"]:
            for text in check.values():
                self.assertNotRegex(str(text), r"\{[a-z_]+\}", check["name"])  # a placeholder that was never filled in


class Refusals(Cli):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unknown_rule_id_is_refused(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, rule="rule-y-009", checks=checks)
        self.assertEqual(code, 2)
        self.assertIn("rule-y-009", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_tool_leaves_nothing_to_plan_and_says_so(self):
        root, checks = self.setup_repo()
        (self.bin / "ruff").unlink()
        code, out, err, plan = self.run_plan(root, checks=checks, exclusive=True)
        self.assertEqual(code, 3)
        self.assertIn("ruff is not installed", err)
        self.assertIsNone(plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_that_fails_leaves_nothing_to_plan(self):
        root, checks = self.setup_repo()
        self.shim("ruff", "", code=2)
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 3)
        self.assertIn("ruff failed", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_is_not_in_the_repository_is_refused(self):
        root, checks = self.setup_repo()
        for scope in ("nope", "../outside"):
            with self.subTest(scope):
                code, out, err, plan = self.run_plan(root, "--scope", scope, checks=checks)
                self.assertEqual(code, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refusal_prints_nothing_on_stdout_and_writes_no_plan(self):
        root, checks = self.setup_repo()
        Path(root, "src/shop/cart.py").write_text("import os\n")
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual((code, out, plan), (2, "", None))
        self.assertEqual([p.name for p in self.scratch.glob("plan.json*")], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_whose_method_has_no_fix_is_planned_as_manual_only(self):
        root = self.repo({**PROJECT, "src/shop/cart.py": "import os\n", "tests/test_cart.py": "x = 1\n"})
        self.shim("ruff", [])
        script = Path(self.scratch / "checkscript.py")
        script.write_text('CHECK_ID = "rule-x-001"\nimport json, sys\nprint(json.dumps({"findings": [{"file": "src/shop/cart.py", "line": 1, "message": "m"}], "unchecked": []}))\n')
        checks = self.checks_file({"id": "rule-x-001", "method": "script", "ref": "checkscript.py"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        self.assertEqual([s["why"] for s in plan["manual"]], ["a project-written check has no fix"])


class Output(Cli):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_text_says_it_is_a_plan_only_and_lists_the_checks_in_order(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertIn("This is a plan only.", out)
        steps = [line.split(".")[0].strip() for line in out.splitlines() if line.startswith("  ") and line.strip()[:2].rstrip(".").isdigit()]
        self.assertEqual(steps, [str(n) for n in range(1, 10)])
        names = [c["name"] for c in plan["checks"]]
        self.assertEqual(names, ["clean-start", "files-unchanged", "tests-before", "apply", "changed-lines-belong-to-reported-sites",
                                 "rule-check-again", "tests-after", "commit", "summary"])
        for name in names:
            self.assertIn(name, out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_names_the_test_command_the_revert_command_and_the_undo_command_for_every_batch(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(plan["tests"]["command"], "python -m pytest -q")
        (batch,) = plan["batches"]
        self.assertEqual(batch["revert_uncommitted"], "git --literal-pathspecs checkout HEAD -- src/shop/cart.py")
        self.assertEqual(batch["undo_commit"], "git revert --no-edit <commit of this batch>")
        self.assertEqual(batch["commit_message"], _config.COMMIT_TEMPLATE.format(rule_id="rule-x-001", summary="batch 1 of 1, 2 sites in 1 file"))
        self.assertEqual(batch["blobs"], {"src/shop/cart.py": plan["batches"][0]["blobs"]["src/shop/cart.py"]})
        self.assertEqual(len(batch["blobs"]["src/shop/cart.py"]), 40)
        for text in (batch["revert_uncommitted"], batch["undo_commit"], plan["tests"]["command"]):
            self.assertIn(text, out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_blob_ids_are_the_ones_git_has_for_the_planned_files(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        blob = plan["batches"][0]["blobs"]["src/shop/cart.py"]
        shown = git(root, "rev-parse", "HEAD:src/shop/cart.py").stdout.decode().strip()
        self.assertEqual(blob, shown)
        self.assertEqual(plan["base"]["head"], git(root, "rev-parse", "HEAD").stdout.decode().strip())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_runs_on_the_same_repository_give_the_same_plan(self):
        root, checks = self.setup_repo()
        first = self.run_plan(root, checks=checks)
        second = self.run_plan(root, checks=checks, plan_name="plan2.json")
        self.assertEqual(first[1], second[1].replace("plan2.json", "plan.json"))
        self.assertEqual(first[3], second[3])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_file_is_the_only_file_written_and_the_repository_is_unchanged(self):
        root, checks = self.setup_repo()
        before = hash_tree(root)
        before_scratch = sorted(p.name for p in self.scratch.iterdir())
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(hash_tree(root), before)
        self.assertEqual(sorted(p.name for p in self.scratch.iterdir()), sorted(before_scratch + ["plan.json"]))
        self.assertEqual(json.loads((self.scratch / "plan.json").read_text()), plan)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_report_with_no_site_says_there_is_no_batch(self):
        root, checks = self.setup_repo(diagnostics=False)
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        self.assertIn("No batch", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_runs_ruff_without_any_fixing_flag(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        runs = self.argv_log("ruff")
        self.assertEqual(sorted("--isolated" in argv for argv in runs), [False, True])  # once on the repository's settings, once on ruff's own
        for argv in runs:
            self.assertIn("--no-fix", argv)
            for flag in ("--fix", "--unsafe-fixes", "--fix-only", "--add-noqa"):
                self.assertNotIn(flag, argv)
            self.assertIn("--no-cache", argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_apply_command_for_ruff_is_the_safe_fix_on_the_batch_files_only(self):
        root, checks = self.setup_repo()
        code, out, err, plan = self.run_plan(root, checks=checks)
        argv = plan["batches"][0]["apply"]["argv"]
        pinned = os.path.realpath(self.bin / "ruff")
        self.assertEqual(argv, [pinned, "check", "--isolated", "--select", "F401", "--fix", "--no-unsafe-fixes", "--no-cache", "--", "src/shop/cart.py"])
        self.assertEqual(len(self.argv_log("ruff")), 2)  # the plan ran ruff twice, to look; the apply command was only recorded

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_risk_of_a_site_is_the_sum_of_its_stated_parts(self):
        files = {"src/shop/wide.py": "".join(f"import m{i}\n" for i in range(14)) + "VALUE = 1\n",
                 "tests/test_wide.py": "from shop.wide import VALUE\n"}
        root = self.repo({**PROJECT, **files})
        found = [ruff_item(root, "src/shop/wide.py", "F401", 1, fix=delete_lines(1, 13))]
        self.shim("ruff", found)
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        (site,) = plan["batches"][0]["sites"]
        self.assertEqual(site["risk_parts"], {"base": 1, "size": 30, "public_api": 0, "untested": 0})  # 13 lines, capped at 10
        self.assertEqual(site["risk"], 31)


if __name__ == "__main__":
    unittest.main()
