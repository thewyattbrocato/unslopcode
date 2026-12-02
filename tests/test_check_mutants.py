"""Weaken each project-written check on purpose and show the tests notice.

Each mutant is a one-place edit of a check script in a throwaway copy of the catalog (an off-by-one
line, a wrong node type, a dropped condition). The ordinary tests of that check run against the copy
through CHECKS_CATALOG_UNDER_TEST; a mutant is killed when they fail. A control run with no edit must
pass, so a kill is never the harness breaking.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mutantgate
from checkrun import CATALOG

TESTS = Path(__file__).resolve().parent
MODULE = {"py-err-005": "test_check_except_order", "py-init-001": "test_check_super_init",
          "py-cplx-003": "test_check_cognitive"}

def since(*version):
    return lambda running: running >= version


def before(*version):
    return lambda running: running < version


# (rule id, what the weakening is, text in check.py, its replacement[, when it can be killed]); the text must
# occur exactly once. The last item is a test of the running version for a weakening that only shows on some
# interpreters (match needs 3.10, except* 3.11, a NUL byte is a ValueError before 3.12).
MUTANTS = [
    ("py-err-005", "line off by one", "found.append((handler.lineno, f\"except", "found.append((handler.lineno + 1, f\"except"),
    ("py-err-005", "wrong node type: looks at if, not try", "if not isinstance(node, ast.Try):", "if not isinstance(node, ast.If):"),
    ("py-err-005", "a group is dead when any member is covered", "if all(reasons) and any(", "if any(reasons) and any("),
    ("py-err-005", "an exact repeat counts as dead", "any(one not in covered for one in keys)", "True"),
    ("py-err-005", "a name the file rebinds is still trusted", "if name in self.other:", "if False:"),
    ("py-err-005", "grandparents are not followed", "found |= self.ancestors(self.key(base.id), seen)", "found |= {self.key(base.id)}"),
    ("py-err-005", "a cycle is not guarded", "if key in seen:", "if False:"),
    ("py-err-005", "an earlier unknown handler is trusted to cover", "if keys is None:\n                continue", "if keys is None:\n                break"),
    ("py-init-001", "line off by one", "found.append((init.lineno,", "found.append((init.lineno + 1,"),
    ("py-init-001", "wrong node type: looks for a class, not a def", "isinstance(node, ast.FunctionDef) and node.name == \"__init__\"", "isinstance(node, ast.ClassDef) and node.name == \"__init__\""),
    ("py-init-001", "no attribute counts as an init call", "node.attr == \"__init__\" for node in ast.walk(init)", "node.attr == \"__new__\" for node in ast.walk(init)"),
    ("py-init-001", "only a direct call counts, not a saved bound method", "isinstance(node, ast.Attribute) and node.attr == \"__init__\" for node in ast.walk(init))", "isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == \"__init__\" for node in ast.walk(init))"),
    ("py-init-001", "a parent with real setup is read as empty", "return all(isinstance(node, (ast.Pass, ast.Raise))", "return any(isinstance(node, (ast.Pass, ast.Raise))"),
    ("py-init-001", "grandparents are not searched", "found = inherited_init(parent, classes, answers, above + (cls.name,))", "found = None"),
    ("py-init-001", "a class defined twice is analysed", "counted[node.name] == 1", "counted[node.name] >= 1"),
    ("py-init-001", "a cycle is not guarded", "if parent is None or parent.name in above:", "if parent is None:"),
    ("py-init-001", "an answer is not kept, so every path is searched again", "    answers[cls.name] = found\n", ""),
    ("py-init-001", "a class already searched is searched again", "    if cls.name in answers:\n", "    if False:\n"),
    ("py-init-001", "hidden directories are walked", "not d.startswith(\".\") and", "True and"),
    ("py-cplx-003", "line off by one", "found.append((node.lineno,", "found.append((node.lineno + 1,"),
    ("py-cplx-003", "the limit is inclusive", "if scorer.score > options.max:", "if scorer.score >= options.max:"),
    ("py-cplx-003", "the default limit moves", "DEFAULT_MAX = 15", "DEFAULT_MAX = 16"),
    ("py-cplx-003", "an if ignores its nesting", "        self.score += 1 + nesting\n        self.expr(node.test, nesting)\n        self.body(node.body, nesting + 1)\n        while",
     "        self.score += 1\n        self.expr(node.test, nesting)\n        self.body(node.body, nesting + 1)\n        while"),
    ("py-cplx-003", "else if is read as elif", "and only.col_offset == node.col_offset:  # elif", "and True:  # elif"),
    ("py-cplx-003", "every boolean operator counts", "self.score += 0 if type(node.op) is parent_operator else 1", "self.score += 1"),
    ("py-cplx-003", "a lambda does not nest", "elif isinstance(node, ast.Lambda):\n            self.expr(node.body, nesting + 1)", "elif isinstance(node, ast.Lambda):\n            self.expr(node.body, nesting)"),
    ("py-cplx-003", "while is not a loop", "LOOPS = (ast.For, ast.AsyncFor, ast.While)", "LOOPS = (ast.For, ast.AsyncFor)"),
    ("py-cplx-003", "an except ignores its nesting", "                self.score += 1 + nesting\n                self.expressions(handler", "                self.score += 1\n                self.expressions(handler"),
    ("py-cplx-003", "a nested function does not nest", "elif isinstance(node, FUNCTIONS):\n            self.body(node.body, nesting + 1)", "elif isinstance(node, FUNCTIONS):\n            self.body(node.body, nesting)"),
    ("py-cplx-003", "a conditional expression ignores its nesting", "        elif isinstance(node, ast.IfExp):\n            self.score += 1 + nesting", "        elif isinstance(node, ast.IfExp):\n            self.score += 1"),
    ("py-cplx-003", "a with block nests", "            self.expressions(node, nesting, skip=(\"body\",))\n            self.body(node.body, nesting)", "            self.expressions(node, nesting, skip=(\"body\",))\n            self.body(node.body, nesting + 1)"),
    ("py-cplx-003", "match is not counted", "elif hasattr(ast, \"Match\") and isinstance(node, ast.Match):", "elif False:", since(3, 10)),
    ("py-cplx-003", "symbolic links are walked", "and not os.path.islink(os.path.join(base, name))", ""),
    ("py-err-005", "a function parameter does not shadow", "elif isinstance(node, ast.arg):\n                self.other.add(node.arg)", "elif isinstance(node, ast.arg):\n                pass"),
    ("py-err-005", "a name bound by except-as does not shadow", "and node.name:\n                self.other.add(node.name)", "and node.name:\n                pass"),
    ("py-err-005", "a def name does not shadow", "(ast.FunctionDef, ast.AsyncFunctionDef)):\n                self.other.add(node.name)", "(ast.FunctionDef, ast.AsyncFunctionDef)):\n                pass"),
    ("py-err-005", "an assignment target does not shadow", "not isinstance(node.ctx, ast.Load):\n                self.other.add(node.id)", "not isinstance(node.ctx, ast.Load):\n                pass"),
    ("py-err-005", "a star import is ignored", "self.star = self.star or node.name == \"*\"", "pass"),
    ("py-err-005", "a star import also hides the classes of the file", "if name in self.other:\n            return None", "if name in self.other or self.star:\n            return None"),
    ("py-init-001", "an overload stub counts as the constructor", "and not is_overload(node)]", "]"),
    ("py-init-001", "only a plain @overload is read as an overload", "isinstance(item, ast.Name) and item.id == \"overload\" or ", ""),
    ("py-init-001", "only @overload, not @typing.overload, is read as an overload", " or isinstance(item, ast.Attribute) and item.attr == \"overload\"", ""),
    ("py-init-001", "the first def is read, not the last", "return inits[-1] if inits else None", "return inits[0] if inits else None"),
    ("py-init-001", "an abstract constructor counts as setup", "isinstance(node, (ast.Pass, ast.Raise))", "isinstance(node, ast.Pass)"),
    ("py-cplx-003", "a case guard is ignored", "if case.guard is not None:", "if False:", since(3, 10)),
    ("py-cplx-003", "the subject of a match is ignored", "            self.expr(node.subject, nesting)", "            pass", since(3, 10)),
    ("py-cplx-003", "else and finally of a try sit one level deeper", "self.body(node.orelse + node.finalbody, nesting)", "self.body(node.orelse + node.finalbody, nesting + 1)"),
    ("py-cplx-003", "except* is not scored", "(\"Try\", \"TryStar\")", "(\"Try\",)", since(3, 11)),
    ("py-cplx-003", "the header of a loop is ignored", "self.expressions(node, nesting, skip=(\"body\", \"orelse\"))", "pass"),
    ("py-cplx-003", "the condition of an elif is ignored", "self.expr(only.test, nesting)", "pass"),
    ("py-cplx-003", "a method is reported without its class", "prefix + child.name + \".\" if", "prefix if"),
    ("py-err-005", "the message does not name the earlier class", "already catches {', '.join(by)}\"", "already catches {handler.lineno}\""),
    ("py-init-001", "the message names the subclass as the parent", "never calls {parent[0].name}.__init__", "never calls {cls.name}.__init__"),
]
# The command line is the same text in every check script, so each weakening of it is planted in all three.
SHARED = [
    ("a file named on the command line is not normalised", "candidates = [os.path.normpath(given)]", "candidates = [given]"),
    ("a file found in a directory is not normalised", "candidates += [os.path.normpath(os.path.join(base, name))", "candidates += [os.path.join(base, name)"),
    ("RecursionError is not caught", "RecursionError, MemoryError):", "MemoryError):"),
    ("ValueError is not caught", "except (OSError, SyntaxError, ValueError,", "except (OSError, SyntaxError,", before(3, 12)),
    ("the size cap is off by one", "info.st_size > MAX_BYTES", "info.st_size >= MAX_BYTES"),
    ("the size cap is not applied", " or info.st_size > MAX_BYTES", ""),
    ("a special file is opened", "not stat.S_ISREG(info.st_mode) or ", ""),
    ("an unreadable directory is not listed", ", onerror=lambda error: unreadable.append(os.path.normpath(error.filename))", ""),
    ("a path left unchecked does not make the run inconclusive", 'status = "inconclusive" if unchecked else "findings" if found else "clean"',
     'status = "findings" if found else "clean"'),
    ("a finding does not change the status", 'status = "inconclusive" if unchecked else "findings" if found else "clean"',
     'status = "inconclusive" if unchecked else "clean"'),
    ("an inconclusive run exits 0", 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}', 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 0}'),
    ("a run with findings exits 0", 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}', 'STATUS_EXIT = {"clean": 0, "findings": 0, "inconclusive": 2}'),
    ("the reason for unchecked paths is dropped from the JSON", '"reasons": reasons}', '"reasons": []}'),
    ("the status is dropped from the JSON", '"unchecked": unchecked, "status": status,', '"unchecked": unchecked, "status": "clean",'),
]
MUTANTS += [(rule_id, *shared) for shared in SHARED for rule_id in MODULE]


def tests_pass(catalog_copy, rule_id):
    env = {**os.environ, "CHECKS_CATALOG_UNDER_TEST": str(catalog_copy), "CHECKS_ONLY": rule_id}
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", MODULE[rule_id], "test_check_cli_contract", "test_check_status"], cwd=TESTS, env=env,
                          capture_output=True, text=True)
    return done.returncode == 0


class Mutants(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.copy = Path(scratch.name) / "catalog"
        shutil.copytree(CATALOG, self.copy)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_every_check_passes_its_tests_through_the_copy(self):
        for rule_id in MODULE:
            with self.subTest(rule_id):
                self.assertTrue(tests_pass(self.copy, rule_id))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_mutant_is_killed(self):
        for rule_id, what, old, new, *when in MUTANTS:
            if when and not when[0](sys.version_info[:2]):
                continue
            with self.subTest(f"{rule_id}: {what}"):
                path = self.copy / "python" / rule_id / "check.py"
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(tests_pass(self.copy, rule_id), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_rules_tests_and_they_pass_without_the_edit(self):
        rule_id, _, old, new = MUTANTS[0][:4]
        mutantgate.control(self, self.copy / "python" / rule_id / "check.py", old, new, lambda: tests_pass(self.copy, rule_id))


if __name__ == "__main__":
    unittest.main()
