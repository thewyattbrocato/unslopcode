"""The apply command with the real ruff on planted violations. Skipped when ruff is not on PATH.

The oracle is the lines the test planted: the import lines ruff may remove are written out here, the unsafe fix (an unused
local) must stay, and what is expected after each step is worked out from those lines, never from ruff's own output.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

import toolskip
from fixapply_support import LEDGER_FILE
from fixapply_support import ApplyCase, RULE, git, log_lines, test_module, tree_files

PYPROJECT = "[project]\nname = 'shop'\nversion = '1'\n"
CART = "import os\nimport sys\nfrom typing import List\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n"
PRICES = "import math\n__all__ = ['tax']\n\n\ndef tax(x):\n    return x * 2\n"
SHELF = 'import os\n\n\nclass Shelf:\n    """Things."""\n    count = 1\n\n\ndef total():\n    return Shelf.count\n'  # F401 on line 1; D204 on line 5 (no blank line after the docstring)
MULTI = "from typing import (\n    Dict,\n    List,\n)\nX = 1\nVALUE_0 = 0\n"
SAVER = """#!{python}
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
done = subprocess.run([{real!r}, *sys.argv[1:]])
spec = os.path.join(here, "save.json")
if "--fix" in sys.argv and os.path.exists(spec):
    saved = json.load(open(spec))
    lines = open(saved["file"], "rb").read().splitlines(keepends=True)
    lines.insert(saved["at"], saved["text"].encode())
    open(saved["file"], "wb").write(b"".join(lines))
sys.exit(done.returncode)
"""
MINE = "import evil\n"
# (what the planted file holds, what the tool's fix leaves of it, the places in the fixed text where a line saved beside the fix lands).
# Every row is built from the lines written here: F401 deletes a whole unused import line (edit adds 0) or cuts `sys, ` out of a line
# (adds 0), or rewrites a parenthesised import over all its rows while git draws only the removed line; UP034 turns `print(("hi"))` into `print("hi")`, a replacement that adds one line.
EDIT_KINDS = {
    "a line deleted": ("A = 1\nimport os\nB = 2\n", "A = 1\nB = 2\n", (1,)),
    "a line cut short": ("A = 1\nimport sys, json\nB = json.dumps(1)\n", "A = 1\nimport json\nB = json.dumps(1)\n", (1, 2)),
    "a line replaced": ('A = 1\nprint(("hi"))\nB = 2\n', 'A = 1\nprint("hi")\nB = 2\n', (1, 2)),
    "a deleted line above a cut one": ("import os\nimport sys, json\nB = json.dumps(1)\n", "import json\nB = json.dumps(1)\n", (0, 1)),
    "a cut line above a deleted one": ("import sys, json\nimport os\nB = json.dumps(1)\n", "import json\nB = json.dumps(1)\n", (0, 1)),
    "a name cut out of a multi-line import, an edit over four rows that adds three lines": (
        "from json import (\n    dumps,\n    loads,\n)\nB = dumps(1)\n", "from json import (\n    dumps,\n)\nB = dumps(1)\n", (2,)),
    "a replaced line above a deleted one": ('print(("hi"))\nimport os\nB = 2\n', 'print("hi")\nB = 2\n', (0, 1)),
}
ADJACENT = "import os\nimport sys, json\n\n\ndef dump():\n    return json.dumps(1)\n"
REMOVED = {"cart.py": {1, 2, 3}, "prices.py": {1}, "multi.py": {1, 2, 3, 4}}  # the lines (1-based) a safe F401 fix removes


def without(text, numbers):
    return "".join(line for number, line in enumerate(text.splitlines(keepends=True), 1) if number not in numbers)


@toolskip.skip_unless_on_path("ruff")
class RealRuff(ApplyCase):
    def setUp(self):
        super().setUp()
        self.fake_ruff.unlink()  # the real tool, found on the PATH of this run
        self.real = os.path.dirname(os.path.realpath(shutil.which("ruff")))

    def apply_env(self, **extra):
        env = super().apply_env(**extra)
        env["PATH"] = os.pathsep.join([env["PATH"], self.real])
        return env

    def files(self, pyproject=PYPROJECT):
        files = {"pyproject.toml": pyproject, "cart.py": CART, "prices.py": PRICES, "multi.py": MULTI, **self.ledger_file("accepted", RULE)}
        for name in ("cart", "prices"):
            files[f"tests/test_{name}.py"] = test_module(name, str(self.test_log)).replace(f"{name}.VALUE_0, 0", f"{name}.__name__, '{name}'")
        files["tests/test_multi.py"] = test_module("multi")
        return files

    def plan_with(self, files, *args, ref="F401,F841"):
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "ruff", "ref": ref})
        code, out, err, plan = self.run_plan(root, *args, checks=checks, rule=RULE, recorded=True, env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        return root, str(self.scratch / "plan.json"), plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_import_sites_are_fixed_batch_by_batch_and_the_unsafe_fix_is_left_alone(self):
        root, plan_path, plan = self.plan_with(self.files(), "--max-sites", "3")
        self.assertGreaterEqual(len(plan["batches"]), 2)
        before = tree_files(root)
        before_log = log_lines(root)
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        after = tree_files(root)
        for name, numbers in REMOVED.items():
            self.assertEqual(after[name][2].decode(), without(before[name][2].decode(), numbers), name)
        self.assertIn(b"unused = 1", after["cart.py"][2])  # F841's fix is unsafe: it stays
        self.assertEqual(len(log_lines(root)), len(before_log) + len(plan["batches"]) + 1)  # the batches and the ledger note
        undone = self.undo(self.digest_of(plan_path), root)
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        restored = tree_files(root)
        for name in before:
            if name != LEDGER_FILE:
                self.assertEqual(restored[name], before[name], name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_whose_safe_fix_only_inserts_a_line_is_manual_and_never_applied_while_a_deleting_fix_in_another_file_is(self):
        """Oracle: the lines planted in SHELF and CART. D204's fix is a blank line inserted after the docstring (ruff's start and end locations
        are equal), which the apply check cannot tell from a line the user saved there, so it is listed as manual and left alone; F401's fix
        deletes line 1 of another file and is applied."""
        files = {"pyproject.toml": PYPROJECT, "shelf.py": SHELF.replace("import os\n\n\n", ""), "cart.py": CART,
                 "tests/test_shelf.py": test_module("shelf", str(self.test_log)).replace("shelf.VALUE_0, 0", "shelf.__name__, 'shelf'"),
                 "tests/test_cart.py": test_module("cart").replace("cart.VALUE_0, 0", "cart.__name__, 'cart'"), **self.ledger_file("accepted", RULE)}
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "ruff", "ref": "F401,D204"})
        code, out, err, plan = self.run_plan(root, checks=checks, rule=RULE, recorded=True, env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        self.assertEqual({(s["file"], s["line"]) for b in plan["batches"] for s in b["sites"]}, {("cart.py", 1), ("cart.py", 2), ("cart.py", 3)})
        self.assertEqual([(s["file"], s["line"]) for s in plan["manual"] if s["file"] == "shelf.py"], [("shelf.py", 2)])
        before = tree_files(root)
        done = self.apply(str(self.scratch / "plan.json"))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        after = tree_files(root)
        self.assertEqual(after["cart.py"][2].decode(), without(CART, {1, 2, 3}))
        self.assertEqual(after["shelf.py"], before["shelf.py"])  # nothing inserted

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_with_an_insertion_fix_and_a_deleting_fix_is_left_exactly_as_it_is(self):
        """Oracle: SHELF as planted: the F401 import on line 1 and the D204 docstring site. The tool would apply both, and the apply check refuses
        the insertion, so the plan leaves the whole file to the user."""
        files = {"pyproject.toml": PYPROJECT, "shelf.py": SHELF, "tests/test_shelf.py": test_module("shelf", str(self.test_log)).replace("shelf.VALUE_0, 0", "shelf.__name__, 'shelf'"),
                 **self.ledger_file("accepted", RULE)}
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "ruff", "ref": "F401,D204"})
        code, out, err, plan = self.run_plan(root, checks=checks, rule=RULE, recorded=True, env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        self.assertEqual(plan["batches"], [])
        self.assertEqual(sorted(s["line"] for s in plan["manual"]), [1, 5])
        before, before_log = tree_files(root), log_lines(root)
        self.apply(str(self.scratch / "plan.json"))
        self.assertEqual(tree_files(root), before)
        self.assertEqual(log_lines(root), before_log)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_whose_only_site_is_an_insertion_fix_is_left_exactly_as_it_is(self):
        files = {"pyproject.toml": PYPROJECT, "shelf.py": SHELF.replace("import os\n\n\n", ""), "tests/test_shelf.py": test_module("shelf", str(self.test_log)).replace("shelf.VALUE_0, 0", "shelf.__name__, 'shelf'"),
                 **self.ledger_file("accepted", RULE)}
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "ruff", "ref": "F401,D204"})
        code, out, err, plan = self.run_plan(root, checks=checks, rule=RULE, recorded=True, env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        self.assertEqual(plan["batches"], [])
        before, before_log = tree_files(root), log_lines(root)
        self.apply(str(self.scratch / "plan.json"))
        self.assertEqual(tree_files(root), before)
        self.assertEqual(log_lines(root), before_log)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_repository_settings_that_enable_unsafe_fixes_do_not_reach_the_apply_command(self):
        settings = PYPROJECT + "\n[tool.ruff]\nunsafe-fixes = true\n\n[tool.ruff.lint]\nextend-safe-fixes = [\"F841\"]\n"
        root, plan_path, plan = self.plan_with(self.files(settings))
        manual = {(s["file"], s["line"]) for s in plan["manual"]}
        self.assertIn(("cart.py", 7), manual)
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("unused = 1", Path(root, "cart.py").read_text())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_edited_after_the_plan_is_stale_and_nothing_is_changed(self):
        root, plan_path, plan = self.plan_with(self.files())
        Path(root, "cart.py").write_text(CART + "# edited after the plan\n")
        git(root, "commit", "-q", "-am", "edit after the plan")
        before = tree_files(root)
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("stale", done.stderr)
        self.assertEqual(tree_files(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unused_import_line_deleted_right_above_one_that_only_loses_a_name_is_fixed_and_committed(self):
        """Oracle: the planted lines. `import os` (line 1) is unused, so ruff's F401 fix deletes the line; `import sys, json` (line 2) keeps
        json and loses `sys, `. git draws both as one hunk, old lines 1 to 2, new line `import json`. Nothing else may change."""
        files = {"pyproject.toml": PYPROJECT, "adj.py": ADJACENT, **self.ledger_file("accepted", RULE),
                 "tests/test_adj.py": "import unittest\nimport adj\n\n\nclass T(unittest.TestCase):\n    def test_adj(self):\n        self.assertEqual(adj.dump(), '1')\n"}
        root, plan_path, plan = self.plan_with(files)
        self.assertEqual(sorted((s["file"], s["line"]) for b in plan["batches"] for s in b["sites"]), [("adj.py", 1), ("adj.py", 2)])
        before, before_log = tree_files(root), log_lines(root)
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        after = tree_files(root)
        self.assertEqual(after["adj.py"][2].decode(), "import json\n\n\ndef dump():\n    return json.dumps(1)\n")
        for name in before:
            if name not in ("adj.py", LEDGER_FILE):
                self.assertEqual(after[name], before[name], name)
        self.assertEqual(len(log_lines(root)), len(before_log) + 2)  # the batch and the ledger note

    def saved_beside(self, planted, at):
        """A repository holding `planted` as adj.py, planned for F401 and UP034 with real ruff, and the tool wrapped so that a line is saved in
        adj.py at index `at` of the fixed text while the tool runs (the wrapper runs the real ruff, then saves the line: what the tool
        leaves is what a save during its run leaves)."""
        files = {"pyproject.toml": PYPROJECT, "adj.py": planted, **self.ledger_file("accepted", RULE),
                 "tests/test_adj.py": "import unittest\nimport adj\n\n\nclass T(unittest.TestCase):\n    def test_adj(self):\n        self.assertTrue(adj)\n"}
        wrapper = self.bin / "ruff"
        wrapper.write_text(SAVER.format(python=sys.executable, real=os.path.join(self.real, "ruff")))
        wrapper.chmod(0o755)
        root, plan_path, plan = self.plan_with(files, ref="F401,UP034")
        self.assertEqual({s["file"] for b in plan["batches"] for s in b["sites"]}, {"adj.py"}, plan["manual"])
        self.assertEqual(plan["manual"], [])
        if at is not None:
            (self.bin / "save.json").write_text(json.dumps({"file": str(Path(root) / "adj.py"), "at": at, "text": MINE}))
        return root, plan_path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_beside_any_kind_of_ruff_edit_is_never_committed_nor_restored_over_and_the_tool_alone_is_applied(self):
        """Oracle: the planted lines, and plain git. For each kind of edit ruff records (a line deleted, cut short, replaced, and each pair
        of them side by side) the tool's fix is worked out by hand from the planted text; the line `import evil` is saved right above or right
        below the fixed lines, which git merges with the tool's change into one hunk. The batch must be stopped at changed-lines, the file must hold
        the fixed text with the user's line in it, and no commit may contain the line. Without a saved line the same fix is applied and
        committed. A later failing step cannot be told apart here: changed-lines stops the batch before the tests run, and a guard that let the
        line through would commit it or put the file back over it, which both show below."""
        for kind, (planted, fixed_text, places) in EDIT_KINDS.items():
            for at in (None,) + places:
                with self.subTest(f"{kind}, line saved at {at}"):
                    root, plan_path = self.saved_beside(planted, at)
                    before_log = log_lines(root)
                    done = self.apply(plan_path, "--no-ledger")
                    kept = fixed_text.splitlines(keepends=True)
                    if at is None:
                        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                        self.assertEqual(tree_files(root)["adj.py"][2].decode(), fixed_text)
                        self.assertEqual(len(log_lines(root)), len(before_log) + 1)
                    else:
                        kept.insert(at, MINE)
                        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
                        self.assertIn("step changed-lines", done.stdout)
                        self.assertEqual(tree_files(root)["adj.py"][2].decode(), "".join(kept))
                        self.assertEqual(log_lines(root), before_log)
                        self.assertNotIn(b"import evil", git(root, "log", "-p", "--all").stdout)
                    for leftover in ("save.json",):
                        (self.bin / leftover).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
