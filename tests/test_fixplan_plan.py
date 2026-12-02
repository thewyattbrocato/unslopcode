"""The batch plan for one rule: which sites a batch holds, in what order, and what is left out.

Each case plants a repository whose facts are known by construction (which module tests import, how long each fix is)
and compares the plan fixplan.py prints with the oracle in fixplan_support.py. The tool is a shim that prints the JSON
the pinned ruff prints, so the cases run without any tool; test_fixplan_ruff.py runs the same kind of plan on the real one.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

from fixplan_support import (FixCase, delete_lines, insert_text, oracle_plan, plan_batches, ruff_item)

PROJECT = {"pyproject.toml": "[project]\nname = 'shop'\nversion = '1'\n"}


def module(*imports):
    return "".join(f"import {name}\n" for name in imports) + "VALUE = 1\n"


class PlanCase(FixCase):
    def plan_for(self, files, diagnostics, *args, **kwargs):
        root = self.repo({**PROJECT, **files})
        self.shim("ruff", [ruff_item(root, *d[:3], **d[3]) if len(d) > 3 else ruff_item(root, *d) for d in diagnostics])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, *args, checks=checks, **kwargs)
        return root, code, out, err, plan


class Batches(PlanCase):
    FILES = {
        "src/shop/__init__.py": "",
        "src/shop/cart.py": module("os", "sys", "json"),
        "src/shop/prices.py": '__all__ = ["tax"]\n' + module("math"),
        "src/shop/audit.py": module("os", "re"),
        "src/shop/ledger.py": module("os"),
        "tests/test_cart.py": "from shop.cart import VALUE\n",
        "tests/test_checkout.py": "from shop import prices\n\ndef test_a():\n    assert prices\n",
        "tests/test_ledger.py": "def test_named_only():\n    pass\n",
    }
    DIAGNOSTICS = [
        ("src/shop/cart.py", "F401", 1, {"fix": delete_lines(1)}), ("src/shop/cart.py", "F401", 2, {"fix": delete_lines(2)}),
        ("src/shop/cart.py", "F401", 3, {"fix": delete_lines(3)}),
        ("src/shop/prices.py", "F401", 2, {"fix": delete_lines(2)}),
        ("src/shop/audit.py", "F401", 1, {"fix": delete_lines(1)}), ("src/shop/audit.py", "F401", 2, {"fix": delete_lines(2)}),
        ("src/shop/ledger.py", "F401", 1, {"fix": delete_lines(1)}),
    ]
    FACTS = [
        # file, line, safe, tested, public, lines changed
        ("src/shop/cart.py", 1, True, True, False, 1), ("src/shop/cart.py", 2, True, True, False, 1),
        ("src/shop/cart.py", 3, True, True, False, 1),
        ("src/shop/prices.py", 2, True, True, True, 1),
        ("src/shop/audit.py", 1, True, False, False, 1), ("src/shop/audit.py", 2, True, False, False, 1),
        ("src/shop/ledger.py", 1, True, True, False, 1),
    ]

    def facts(self, *changes):
        sites = [dict(zip(("file", "line", "safe", "tested", "public", "lines"), f)) for f in self.FACTS]
        return sites

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_matches_the_oracle_batch_for_batch(self):
        root, code, out, err, plan = self.plan_for(self.FILES, self.DIAGNOSTICS)
        self.assertEqual(code, 0, err)
        expected = oracle_plan(self.facts())
        self.assertEqual(plan_batches(plan), expected["batches"])
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["one_at_a_time"]), expected["one_at_a_time"])
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["manual"]), expected["manual"])
        for site in [s for batch in plan["batches"] for s in batch["sites"]] + plan["one_at_a_time"]:
            self.assertEqual(site["risk"], expected["risk"][(site["file"], site["line"])], site)
        self.assertEqual([s["risk"] for s in plan["one_at_a_time"]], sorted((s["risk"] for s in plan["one_at_a_time"]), reverse=True))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_first_batch_holds_the_riskiest_site_and_risk_never_rises_after_it(self):
        root, code, out, err, plan = self.plan_for(self.FILES, self.DIAGNOSTICS, "--max-sites", "3")
        self.assertEqual(code, 0, err)
        peaks = [max(s["risk"] for s in batch["sites"]) for batch in plan["batches"]]
        self.assertGreater(len(peaks), 1)
        self.assertEqual(peaks, sorted(peaks, reverse=True))
        every = [s["risk"] for batch in plan["batches"] for s in batch["sites"]]
        self.assertEqual(peaks[0], max(every))
        self.assertEqual(plan["batches"][0]["sites"][0]["file"], "src/shop/prices.py")  # the public module comes first

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_in_a_module_no_test_names_or_imports_is_never_batched(self):
        root, code, out, err, plan = self.plan_for(self.FILES, self.DIAGNOSTICS)
        batched = {s["file"] for batch in plan["batches"] for s in batch["sites"]}
        self.assertNotIn("src/shop/audit.py", batched)
        single = [s for s in plan["one_at_a_time"] if s["file"] == "src/shop/audit.py"]
        self.assertEqual(len(single), 2)
        self.assertIn("no test", single[0]["why"])
        self.assertFalse(single[0]["tested"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_test_that_only_names_the_module_counts_as_testing_it(self):
        root, code, out, err, plan = self.plan_for(self.FILES, self.DIAGNOSTICS)
        ledger_sites = [s for batch in plan["batches"] for s in batch["sites"] if s["file"] == "src/shop/ledger.py"]
        self.assertEqual(len(ledger_sites), 1)
        self.assertEqual(ledger_sites[0]["tested_by"], "named by tests/test_ledger.py")


class Caps(PlanCase):
    def many(self, count, name="src/shop/big.py"):
        files = {name: module(*[f"m{i}" for i in range(count)]), "tests/test_big.py": "from shop.big import VALUE\n"}
        diagnostics = [(name, "F401", i + 1, {"fix": delete_lines(i + 1)}) for i in range(count)]
        return files, diagnostics

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_default_cap_is_twenty_sites_and_a_file_over_it_is_one_at_a_time(self):
        files, diagnostics = self.many(21)
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual(plan["caps"], {"max_sites": 20, "max_lines": 200})
        self.assertEqual(plan["batches"], [])
        self.assertEqual(len(plan["one_at_a_time"]), 21)
        self.assertIn("cap", plan["one_at_a_time"][0]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_twenty_sites_fit_one_batch_at_the_default_cap(self):
        files, diagnostics = self.many(20)
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual([len(b["sites"]) for b in plan["batches"]], [20])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_batch_ever_passes_either_cap_and_batches_are_the_oracles(self):
        files = {"tests/test_f.py": "".join(f"from shop.f{i} import VALUE\n" for i in range(12))}
        diagnostics, facts = [], []
        for i in range(12):
            files[f"src/shop/f{i}.py"] = module("a", "b", "c", "d")
            for n in (1, 2, 3, 4):
                diagnostics.append((f"src/shop/f{i}.py", "F401", n, {"fix": delete_lines(n)}))
                facts.append({"file": f"src/shop/f{i}.py", "line": n, "safe": True, "tested": True, "public": False, "lines": 1})
        for flags, caps in ((("--max-sites", "7"), {"max_sites": 7}), (("--max-lines", "7"), {"max_lines": 7}),
                            (("--max-sites", "9", "--max-lines", "100"), {"max_sites": 9}), (("--max-sites", "4"), {"max_sites": 4})):
            with self.subTest(flags):
                root, code, out, err, plan = self.plan_for(files, diagnostics, *flags)
                self.assertEqual(code, 0, err)
                self.assertGreater(len(plan["batches"]), 1)
                self.assertEqual(plan_batches(plan), oracle_plan([dict(f) for f in facts], **caps)["batches"])
                for batch in plan["batches"]:
                    self.assertLessEqual(batch["counts"]["sites"], plan["caps"]["max_sites"])
                    self.assertLessEqual(batch["counts"]["changed_lines"], plan["caps"]["max_lines"])
                    self.assertEqual(batch["counts"]["sites"], len(batch["sites"]))
                self.assertEqual(sum(len(b["sites"]) for b in plan["batches"]), 48)
                files_in = [{s["file"] for s in b["sites"]} for b in plan["batches"]]
                self.assertTrue(all(not (a & b) for i, a in enumerate(files_in) for b in files_in[i + 1:]), "a file was split")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_line_cap_counts_changed_lines_not_sites(self):
        files = {"src/shop/wide.py": "import (\n" + "".join(f"    a{i},\n" for i in range(30)) + ")\n",
                 "tests/test_wide.py": "from shop.wide import X\n"}
        diagnostics = [("src/shop/wide.py", "F401", 2, {"fix": delete_lines(1, 32)})]
        root, code, out, err, plan = self.plan_for(files, diagnostics, "--max-lines", "20")
        self.assertEqual(plan["batches"], [])
        self.assertEqual(len(plan["one_at_a_time"]), 1)
        root, code, out, err, plan = self.plan_for(files, diagnostics, "--max-lines", "40")
        self.assertEqual(len(plan["batches"]), 1)
        self.assertEqual(plan["batches"][0]["counts"]["changed_lines"], 32)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_cap_that_is_zero_negative_or_absurd_is_refused(self):
        files, diagnostics = self.many(2)
        for flags in (("--max-sites", "0"), ("--max-sites", "-1"), ("--max-lines", "0"), ("--max-sites", "101"),
                      ("--max-lines", "1001"), ("--max-sites", "many")):
            with self.subTest(flags):
                root, code, out, err, plan = self.plan_for(files, diagnostics, *flags)
                self.assertEqual(code, 2, err)
                self.assertIsNone(plan)


class WhatIsNotBatched(PlanCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_the_tool_marks_unsafe_or_does_not_offer_is_manual_never_batched(self):
        files = {"src/shop/a.py": module("os", "sys", "re", "io"), "tests/test_a.py": "from shop.a import VALUE\n"}
        diagnostics = [
            ("src/shop/a.py", "F401", 1, {"fix": delete_lines(1)}),
            ("src/shop/a.py", "F401", 2, {"fix": delete_lines(2, applicability="unsafe")}),
            ("src/shop/a.py", "F401", 3, {"fix": None}),
            ("src/shop/a.py", "F401", 4, {"fix": delete_lines(4, applicability="display_only")}),
        ]
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual(plan_batches(plan), [[("src/shop/a.py", 1)]])
        manual = {s["line"]: s["why"] for s in plan["manual"]}
        self.assertEqual(sorted(manual), [2, 3, 4])
        self.assertIn("unsafe", manual[2])
        self.assertIn("no fix", manual[3])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_marked_safe_that_only_inserts_text_is_manual_with_every_other_site_of_its_file(self):
        """Oracle: the reference's rule that a hunk with no old line is refused at apply time, so such a fix must never be advertised as safe,
        and the tool, run on its file, would apply it along with the file's other fixes, so those are left to the user too."""
        files = {"src/shop/a.py": module("os", "sys"), "src/shop/b.py": module("os", "sys"), "src/shop/c.py": module("os"),
                 "tests/test_a.py": "from shop.a import VALUE\n"}
        replace = {"applicability": "safe", "message": "Replace",
                   "edits": [{"content": "import os, sys", "location": {"row": 2, "column": 1}, "end_location": {"row": 2, "column": 10}}]}
        both = delete_lines(1)
        both["edits"] += insert_text(1, 1, "\n")["edits"]  # one edit deletes a line and another inserts one: the second is a hunk with no old line
        diagnostics = [
            ("src/shop/a.py", "F401", 1, {"fix": delete_lines(1)}),
            ("src/shop/a.py", "F401", 2, {"fix": replace}),
            ("src/shop/b.py", "F401", 1, {"fix": insert_text(1, 11, "\n")}),
            ("src/shop/b.py", "F401", 2, {"fix": delete_lines(2)}),
            ("src/shop/c.py", "F401", 1, {"fix": both}),
        ]
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual([sorted(batch) for batch in plan_batches(plan)], [[("src/shop/a.py", 1), ("src/shop/a.py", 2)]])
        manual = {(s["file"], s["line"]): s["why"] for s in plan["manual"]}
        self.assertEqual(sorted(manual), [("src/shop/b.py", 1), ("src/shop/b.py", 2), ("src/shop/c.py", 1)])
        self.assertIn("only inserts text", manual[("src/shop/b.py", 1)])
        self.assertIn("also apply", manual[("src/shop/b.py", 2)])
        self.assertIn("only inserts text", manual[("src/shop/c.py", 1)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_safety_label_this_script_does_not_know_is_treated_as_unsafe(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        for label in ("SAFE", "probably-safe", "", None, 1):
            with self.subTest(label):
                fix = delete_lines(1)
                fix["applicability"] = label
                root, code, out, err, plan = self.plan_for(files, [("src/shop/a.py", "F401", 1, {"fix": fix})])
                self.assertEqual(plan["batches"], [])
                self.assertEqual(len(plan["manual"]), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fix_marked_safe_that_carries_no_edit_cannot_be_sized_or_checked_so_it_is_manual(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        fix = {"applicability": "safe", "message": "Remove", "edits": []}
        root, code, out, err, plan = self.plan_for(files, [("src/shop/a.py", "F401", 1, {"fix": fix})])
        self.assertEqual(plan["batches"], [])
        self.assertIn("no edit", plan["manual"][0]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_with_one_safe_and_one_unsafe_diagnostic_is_not_safe(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        diagnostics = [("src/shop/a.py", "F401", 1, {"fix": delete_lines(1)}),
                       ("src/shop/a.py", "F401", 1, {"fix": delete_lines(1, applicability="unsafe")})]
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual(plan["batches"], [])
        self.assertEqual(len(plan["manual"]), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_generated_vendored_fixture_and_test_files_are_left_out_and_counted(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\nimport os\n",
                 "vendor/lib.py": module("os"), "src/shop/gen_pb2.py": module("os"), "fixtures/f.py": module("os")}
        diagnostics = [(p, "F401", 1, {"fix": delete_lines(1)}) for p in
                       ("src/shop/a.py", "vendor/lib.py", "src/shop/gen_pb2.py", "fixtures/f.py", "tests/test_a.py")]
        root, code, out, err, plan = self.plan_for(files, diagnostics)
        self.assertEqual(plan_batches(plan), [[("src/shop/a.py", 1)]])
        self.assertEqual(plan["counts"]["excluded"], {"fixture": 1, "generated": 1, "test": 1, "vendored": 1})
        listed = {s["file"] for key in ("one_at_a_time", "manual") for s in plan[key]}
        self.assertEqual(listed, set())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_targets_tests_is_planned_as_manual_only(self):
        files = {"tests/test_a.py": "import time\n", "src/shop/a.py": module("os")}
        root = self.repo({**PROJECT, **files})
        self.shim("ruff", [ruff_item(root, "tests/test_a.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401", "scope": {"paths": ["**/test_*.py"]}})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        self.assertEqual([s["why"] for s in plan["manual"]], ["the skill never edits test files"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_a_test_command_nothing_is_batched(self):
        files = {"src/shop/a.py": module("os")}
        root = self.repo(files)  # no manifest and no test file, so inventory finds no test command
        self.shim("ruff", [ruff_item(root, "src/shop/a.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(code, 0, err)
        self.assertEqual(plan["batches"], [])
        self.assertIsNone(plan["tests"]["command"])
        self.assertIn("no test command", plan["one_at_a_time"][0]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_diagnostic_in_a_notebook_cell_is_manual_because_its_lines_are_not_the_files(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        root = self.repo({**PROJECT, **files})
        item = ruff_item(root, "src/shop/a.py", "F401", 1, fix=delete_lines(1))
        item["cell"] = 2
        self.shim("ruff", [item])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(plan["batches"], [])
        self.assertIn("notebook", plan["manual"][0]["why"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_two_test_commands_in_the_repository_nothing_is_batched(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n",
                 "package.json": '{"name": "x", "scripts": {"test": "jest"}}\n'}
        root, code, out, err, plan = self.plan_for(files, [("src/shop/a.py", "F401", 1, {"fix": delete_lines(1)})])
        self.assertEqual(code, 0, err)
        self.assertIsNone(plan["tests"]["command"])
        self.assertIn("2 test commands", plan["tests"]["note"])
        self.assertEqual(plan["batches"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_outside_the_rules_scope_is_counted_and_left_out(self):
        files = {"src/shop/a.py": module("os"), "lib/b.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        root = self.repo({**PROJECT, **files})
        self.shim("ruff", [ruff_item(root, "src/shop/a.py", "F401", 1, fix=delete_lines(1)),
                           ruff_item(root, "lib/b.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401", "scope": {"paths": ["src/**"]}})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(plan_batches(plan), [[("src/shop/a.py", 1)]])
        self.assertEqual(plan["counts"]["out_of_scope"], 1)
        self.assertEqual(plan["counts"]["excluded"], {})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_whose_file_is_not_tracked_is_left_out(self):
        files = {"src/shop/a.py": module("os"), "tests/test_a.py": "from shop.a import VALUE\n"}
        root = self.repo({**PROJECT, **files})
        (__import__("pathlib").Path(root) / "src/shop/new.py").write_text("import os\n")
        self.shim("ruff", [ruff_item(root, "src/shop/new.py", "F401", 1, fix=delete_lines(1))])
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": "F401"})
        code, out, err, plan = self.run_plan(root, checks=checks)
        self.assertEqual(plan["counts"]["excluded"], {"untracked": 1})
        self.assertEqual(plan["batches"], [])


if __name__ == "__main__":
    unittest.main()
