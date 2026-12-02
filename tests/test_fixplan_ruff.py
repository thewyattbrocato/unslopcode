"""A plan built from the real ruff on planted violations, compared with the oracle. Skipped when ruff is not on PATH."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import unittest

from fixplan_support import FixCase, have, oracle_plan, plan_batches

PYPROJECT = "[project]\nname = 'shop'\nversion = '1'\n"
FILES = {
    "pyproject.toml": PYPROJECT,
    "src/shop/__init__.py": "from .cart import total\nimport os\n",
    "src/shop/cart.py": "import os\nimport sys\nfrom typing import List\n\n\ndef total(items):\n    unused = 1\n    return sum(items)\n",
    "src/shop/prices.py": 'import math\n__all__ = ["tax"]\n\n\ndef tax(x):\n    return x * 2\n',
    "src/shop/audit.py": "import re\nimport json\nX = 1\n",
    "src/shop/multi.py": "from typing import (\n    Dict,\n    List,\n)\nX = 1\n",
    "tests/test_cart.py": "from shop.cart import total\n\n\ndef test_total():\n    assert total([1]) == 1\n",
    "tests/test_prices.py": "from shop import prices\n\n\ndef test_tax():\n    assert prices.tax(1) == 2\n",
    "tests/test_multi.py": "from shop.multi import X\n",
}
FACTS = [  # file, line, safe, tested, public, lines changed by the fix
    ("src/shop/cart.py", 1, True, True, False, 1), ("src/shop/cart.py", 2, True, True, False, 1),
    ("src/shop/cart.py", 3, True, True, False, 1), ("src/shop/cart.py", 7, False, True, False, 1),
    ("src/shop/prices.py", 1, True, True, True, 1),
    ("src/shop/audit.py", 1, True, False, False, 1), ("src/shop/audit.py", 2, True, False, False, 1),
    ("src/shop/multi.py", 2, True, True, False, 4), ("src/shop/multi.py", 3, True, True, False, 4),
    ("src/shop/__init__.py", 1, False, True, True, 1), ("src/shop/__init__.py", 2, False, True, True, 1),
]


def facts():
    return [dict(zip(("file", "line", "safe", "tested", "public", "lines"), row)) for row in FACTS]


@unittest.skipUnless(have("ruff"), "ruff is not on PATH; real-tool runs skipped")
class RealRuff(FixCase):
    def plan(self, files=None, *args, ref="F401,F841"):
        root = self.repo(files or FILES)
        checks = self.checks_file({"id": "rule-x-001", "method": "ruff", "ref": ref})
        code, out, err, plan = self.run_plan(root, *args, checks=checks, path_dirs=[])
        self.assertEqual(code, 0, err)
        return root, out, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_is_the_oracles_plan_at_the_default_caps(self):
        root, out, plan = self.plan()
        expected = oracle_plan(facts())
        self.assertEqual(plan_batches(plan), expected["batches"])
        self.assertEqual(len(plan["batches"]), 1)
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["one_at_a_time"]), expected["one_at_a_time"])
        self.assertEqual(sorted((s["file"], s["line"]) for s in plan["manual"]), expected["manual"])
        for batch in plan["batches"]:
            for site in batch["sites"]:
                self.assertEqual(site["risk"], expected["risk"][(site["file"], site["line"])], site)
        self.assertEqual(plan["batches"][0]["sites"][0]["file"], "src/shop/prices.py")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_plan_is_the_oracles_plan_at_a_small_cap(self):
        root, out, plan = self.plan(None, "--max-sites", "3")
        expected = oracle_plan(facts(), max_sites=3)
        self.assertEqual(plan_batches(plan), expected["batches"])
        self.assertEqual(len(plan["batches"]), 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_ruffs_unsafe_and_missing_fixes_are_manual_with_ruffs_own_reason(self):
        root, out, plan = self.plan()
        why = {(s["file"], s["line"]): s["why"] for s in plan["manual"]}
        self.assertIn("unsafe", why[("src/shop/cart.py", 7)])
        self.assertIn("no fix", why[("src/shop/__init__.py", 1)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_that_turns_unsafe_fixes_on_does_not_make_them_safe(self):
        files = dict(FILES, **{"pyproject.toml": PYPROJECT + "\n[tool.ruff]\nunsafe-fixes = true\n"})
        root, out, plan = self.plan(files)
        manual = {(s["file"], s["line"]) for s in plan["manual"]}
        self.assertIn(("src/shop/cart.py", 7), manual)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_that_makes_a_rule_unfixable_gets_no_batches_for_it(self):
        files = dict(FILES, **{"pyproject.toml": PYPROJECT + "\n[tool.ruff.lint]\nunfixable = [\"F401\"]\n"})
        root, out, plan = self.plan(files)
        self.assertEqual(plan["batches"], [])
        self.assertEqual(plan["counts"]["safe"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_apply_command_the_plan_records_is_ruffs_safe_fix_on_the_batch_files(self):
        root, out, plan = self.plan()
        argv = plan["batches"][0]["apply"]["argv"]
        self.assertEqual(argv[0], shutil.which("ruff") and os.path.realpath(shutil.which("ruff")))
        self.assertEqual(argv[1:4], ["check", "--isolated", "--select"])
        self.assertIn("--no-unsafe-fixes", argv)
        self.assertEqual(argv[argv.index("--") + 1:], sorted(plan["batches"][0]["files"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_json_plan_is_valid_and_records_where_the_plan_started(self):
        root, out, plan = self.plan()
        self.assertEqual(plan["plan_version"], 1)
        self.assertEqual(len(plan["base"]["head"]), 40)
        self.assertEqual(len(plan["base"]["tree"]), 40)
        self.assertEqual(plan["tool"]["name"], "ruff")
        self.assertTrue(plan["tool"]["version"].startswith("ruff"))
        json.dumps(plan)


if __name__ == "__main__":
    unittest.main()
