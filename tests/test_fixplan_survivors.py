"""Plans at the places where a weakened planner used to pass every test: the tree a plan is based on, hidden changes under --allow-dirty,
other rules' reports, two reports of one line, the lines an eslint fix covers, and where the plan file may go.

Each test runs `fixplan.py` as a command with a shim for the tool and reads the JSON; the oracle is plain git, or numbers worked out
here from the text the test planted.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import unittest

from fixplan_support import FixCase, delete_lines, git, ruff_item
from test_fixplan_cli import PROJECT
from test_fixplan_tools import ESLINT_CONFIG, MANIFEST, eslint_report, message


class RuffPlans(FixCase):
    def plan_with(self, items, ref="F401", extra=None, flags=()):
        root = self.repo({**PROJECT, **(extra or {})})
        self.shim("ruff", [ruff_item(root, *item[:3], **item[3]) for item in items])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": ref})
        return (root, *self.run_plan(root, *flags, checks=checks))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_is_based_on_the_commit_and_the_tree_of_head(self):
        root, code, out, err, plan = self.plan_with([("src/shop/cart.py", "F401", 1, {"fix": delete_lines(1)})])
        self.assertEqual(code, 0, err)
        head = git(root, "rev-parse", "HEAD").stdout.decode().strip()
        tree = git(root, "rev-parse", "HEAD^{tree}").stdout.decode().strip()
        self.assertNotEqual(head, tree)
        self.assertEqual(plan["base"], {"head": head, "tree": tree})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_hidden_from_git_status_is_not_planned_even_when_a_dirty_tree_is_allowed(self):
        root = self.repo(PROJECT)
        git(root, "update-index", "--assume-unchanged", "src/shop/cart.py")
        self.shim("ruff", [ruff_item(root, "src/shop/cart.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, "--allow-dirty", checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        (site,) = plan["manual"]
        self.assertEqual((site["file"], site["why"]), ("src/shop/cart.py", "the file has uncommitted changes"))
        self.assertIn("the working tree is not clean", plan["f2_blockers"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_file_may_not_go_anywhere_in_the_repository_even_when_the_root_is_a_folder_below_its_top(self):
        root, code, out, err, plan = self.plan_with([("src/shop/cart.py", "F401", 1, {"fix": delete_lines(1)})])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        below = os.path.join(root, "src")
        code, out, err, plan = self.run_plan(below, checks=checks, plan_name="repo1/plan.json")  # the repository's top, not the root given
        self.assertEqual(code, 2, out + err)
        self.assertIn("inside the repository", err)
        self.assertFalse(os.path.exists(os.path.join(root, "plan.json")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_diagnostic_of_another_rule_is_not_a_site_of_this_one(self):
        root, code, out, err, plan = self.plan_with([("src/shop/cart.py", "F401", 1, {"fix": delete_lines(1)}),
                                                    ("src/shop/cart.py", "E501", 2, {"fix": delete_lines(2)})])
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["counts"]["sites"], 1)
        self.assertEqual([(s["line"], s["rule"]) for b in plan["batches"] for s in b["sites"]], [(1, "F401")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_rules_reporting_one_line_with_the_same_fix_make_one_edit_of_one_line(self):
        root, code, out, err, plan = self.plan_with([("src/shop/cart.py", "F401", 1, {"fix": delete_lines(1)}),
                                                    ("src/shop/cart.py", "F402", 1, {"fix": delete_lines(1)})], ref="F40")
        self.assertEqual(code, 0, err)
        (site,) = [s for b in plan["batches"] for s in b["sites"]]
        self.assertEqual(site["rule"], "F401,F402")
        self.assertEqual(site["edits"], [[1, 1, 0]])
        self.assertEqual(site["changed_lines"], 1)


class EslintPlans(FixCase):
    FILES = {"eslint.config.js": ESLINT_CONFIG, "package.json": MANIFEST, "src/a.js": "var a = 1;\nvar b = 2;\nvar c = 3;\n",
             "tests/a.test.js": "const a = require('../src/a');\n"}

    def plan_with(self, messages, files=None):
        root = self.repo(files or self.FILES)
        self.shim("eslint", eslint_report(root, "src/a.js", *messages))
        checks = self.checks_file({"id": "rule-x-001", "method": "eslint", "ref": "no-var"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks)
        self.assertEqual(code, 0, err)
        return plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_message_of_another_rule_or_of_no_rule_is_not_a_site(self):
        plan = self.plan_with([message("no-var", 1, {"range": [0, 3], "text": "let"}), message("no-unused-vars", 2),
                               message(None, 3)])
        self.assertEqual(plan["counts"]["sites"], 1)
        self.assertEqual([(s["line"], s["rule"]) for b in plan["batches"] for s in b["sites"]], [(1, "no-var")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_that_starts_at_a_line_break_after_an_astral_character_covers_the_line_before(self):
        first = "a = '\U0001F600';\n"  # eslint counts the astral character as two units
        start = len(first.encode("utf-16-le")) // 2  # the offset of the second line
        files = dict(self.FILES, **{"src/a.js": first + "var b = 2;\n"})
        fix = {"range": [start - 1, start + 3], "text": "\nlet"}  # from the line break to the end of `var`
        plan = self.plan_with([message("no-var", 2, fix)], files)
        (site,) = plan["batches"][0]["sites"]
        self.assertEqual(site["edits"], [[1, 2, 2]])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_span_of_a_site_covers_the_lines_the_message_reports_as_well_as_the_lines_of_its_fix(self):
        report = message("no-var", 1, {"range": [11, 14], "text": "let"})  # the fix is on line 2
        report["endLine"] = 3  # the message spans lines 1 to 3
        plan = self.plan_with([report])
        (site,) = plan["batches"][0]["sites"]
        self.assertEqual(site["edits"], [[1, 3, 1]])


if __name__ == "__main__":
    unittest.main()
