"""Weaken the skill's own scripts on purpose, where they run or guard project-written checks, and show the tests notice.

Each mutant is a one-place edit of a script in a throwaway copy of the whole project; the tests that cover that
script run against the copy, and a mutant is killed when they fail. A control run with no edit must pass, so a
kill is never the harness breaking. The check scripts have their own harness in test_check_mutants.py.

Not listed, because they are equivalent: replacing resolve() by absolute() in script_problem (parse_check has already
resolved the script's path before script_problem sees it, so no input tells the two apart), and dropping the path itself
from the candidates of at_or_below (a script is a file, never the folder it is compared with).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mutantgate
from helpers import ROOT, SKILL

DETECT = "scripts/detect.py"
EXPORT = "scripts/export.py"
CATALOG = "scripts/catalog.py"
SELFCHECK = "scripts/selfcheck.py"
DETECT_TESTS = "test_checks_detect"
EXPORT_TESTS = "test_checks_export"
# (script, what the weakening is, text in it, its replacement, the test module that must notice[, a test of the
# running version]); the text must occur exactly once.
MUTANTS = [
    (DETECT, "a finding that is not a dict with a text file is accepted", 'isinstance(item.get("file"), str) and ', "", DETECT_TESTS),
    (DETECT, "a finding whose line is not a number is accepted", ' and isinstance(item.get("line"), int)', "", DETECT_TESTS),
    (DETECT, "a report whose findings are not a list is accepted", "isinstance(findings, list) and ", "", DETECT_TESTS),
    (DETECT, "a report whose unchecked is not a list is accepted", " and isinstance(unchecked, list)", "", DETECT_TESTS),
    (DETECT, "the script is not run isolated", '[exe, "-I", "-B", check["rule_file"]', '[exe, "-B", check["rule_file"]', DETECT_TESTS),
    (DETECT, "a scope that starts with a dash is passed as it is", 'if target.startswith("-"):', "if False:", DETECT_TESTS),
    (DETECT, "only a scope that starts with two dashes is made a path", 'if target.startswith("-"):', 'if target.startswith("--"):', DETECT_TESTS),
    (DETECT, "a failure names the interpreter, not the script", "name = name or os.path.basename(argv[0])", "name = os.path.basename(argv[0])", DETECT_TESTS),
    (DETECT, "a path outside the scope is counted as unchecked", "        return in_scope(scope, path)", "        return True", DETECT_TESTS),
    (DETECT, "an untracked or vendored path is counted as unchecked", 'classes[p] in evidence | {"skipped"} for p in missed_inside[cid]', 'True for p in missed_inside[cid]', DETECT_TESTS),
    (DETECT, "a folder the script could not list is not counted", "return path not in tracked_set and os.path.isdir(os.path.join(root, path))", "return False", DETECT_TESTS),
    (DETECT, "a folder is in scope without a tracked file of the scope beneath it", "return any(name.startswith(path + \"/\") and in_scope(scope, name) for name in tracked)", "return True", DETECT_TESTS),
    (DETECT, "a folder is counted whatever its class", 'classes.update({p: inventory.classify_path(p + "/") or "source" for p in folders})', 'classes.update({p: "source" for p in folders})', DETECT_TESTS),
    (DETECT, "a script inside the scanned repository is run", "if not at_or_below(real, SKILL_DIR) and (", "if False and (", DETECT_TESTS),
    (DETECT, "the skill folder is never trusted", "if not at_or_below(real, SKILL_DIR) and (", "if True and (", DETECT_TESTS),
    (DETECT, "only the scan root counts as the repository, not the git repository that holds it", " or at_or_below(real, Path(repository_top(root)))", "", DETECT_TESTS),
    (DETECT, "a path is inside only when it is spelled so", "os.path.samestat(os.stat(candidate), wanted)", "candidate == folder", DETECT_TESTS),
    (CATALOG, "verification runs the script without isolation", '[sys.executable, "-I", "-B", str(script)', '[sys.executable, "-B", str(script)', DETECT_TESTS),
    (CATALOG, "a script that declares another check id is accepted", "elif f'CHECK_ID = \"{entry[\"id\"]}\"\\n' not in text:", "elif False:", DETECT_TESTS),
    (CATALOG, "a script that is not UTF-8 raises instead of being reported", "except UnicodeDecodeError:\n        return None", "except UnicodeDecodeError:\n        raise", DETECT_TESTS),
    (SELFCHECK, "a call to __import__ is allowed", 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "compile"})', 'DYNAMIC_NAMES = frozenset({"exec", "eval", "compile"})', DETECT_TESTS),
    (SELFCHECK, "a call to exec is allowed", 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "compile"})', 'DYNAMIC_NAMES = frozenset({"__import__", "eval", "compile"})', DETECT_TESTS),
    (SELFCHECK, "a call to eval is allowed", 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "compile"})', 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "compile"})', DETECT_TESTS),
    (SELFCHECK, "a call to compile is allowed", 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval", "compile"})', 'DYNAMIC_NAMES = frozenset({"__import__", "exec", "eval"})', DETECT_TESTS),
    (SELFCHECK, "a call to import_module is allowed", 'DYNAMIC_ATTRIBUTES = frozenset({"__import__", "import_module", "exec", "eval"})', 'DYNAMIC_ATTRIBUTES = frozenset({"__import__", "exec", "eval"})', DETECT_TESTS),
    (SELFCHECK, "builtins.__import__ is allowed", 'DYNAMIC_ATTRIBUTES = frozenset({"__import__", "import_module", "exec", "eval"})', 'DYNAMIC_ATTRIBUTES = frozenset({"import_module", "exec", "eval"})', DETECT_TESTS),
    (SELFCHECK, "a function called through an attribute is not looked at", "or (\n        isinstance(func, ast.Attribute) and func.attr in DYNAMIC_ATTRIBUTES)", "or False", DETECT_TESTS),
    (SELFCHECK, "importing exec from builtins is allowed", 'node.module == "builtins" and any', 'node.module == "" and any', DETECT_TESTS),
    (SELFCHECK, "a relative import is allowed", 'modules = [node.module or ""] if node.level == 0 else [""]', 'modules = [node.module or ""] if node.level == 0 else []', DETECT_TESTS),
    (SELFCHECK, "a relative import is read as an absolute one", 'modules = [node.module or ""] if node.level == 0 else [""]', 'modules = [node.module or ""] if True else [""]', DETECT_TESTS),
    (SELFCHECK, "a module that is not on the list is allowed", "elif top not in CHECK_STDLIB:", "elif False:", DETECT_TESTS),
    (SELFCHECK, "a dotted import is compared whole", 'top = module.split(".")[0]\n            if not top:', 'top = module\n            if not top:', DETECT_TESTS),
    (EXPORT, "any command that holds the path will do", "return any(", "return True or any(", EXPORT_TESTS),
    (EXPORT, "any program that is given the path will do", "or not PYTHON.fullmatch(os.path.basename(argv[0]))", "", EXPORT_TESTS),
    (EXPORT, "any argument that is the path will do", "os.path.normpath(script) == wanted", "wanted in map(os.path.normpath, argv[1:])", EXPORT_TESTS),
    (EXPORT, "operators do not end a command", "punctuation_chars=True", "punctuation_chars=False", EXPORT_TESTS),
    (EXPORT, "a variable assignment before the program is not skipped", "while argv and ASSIGNMENT.fullmatch(argv[0]):", "while False:", EXPORT_TESTS),
    (EXPORT, "the path is not normalised", "os.path.normpath(script) == wanted", "script == wanted", EXPORT_TESTS),
    (EXPORT, "the ref is not normalised", "wanted = os.path.normpath(ref)", "wanted = ref", EXPORT_TESTS),
    (EXPORT, "a ref that is absolute or climbs out of the repository is accepted", "not exists_in_repo(root, ref) or not (root / ref).is_file()", "not (root / ref).is_file()", EXPORT_TESTS),
    (EXPORT, "only python3 is a python", 'PYTHON = re.compile(r"python(3(\\.\\d+)?)?")', 'PYTHON = re.compile(r"python3")', EXPORT_TESTS),
    (EXPORT, "-c is not read as taking code", 'if letter in "cmhV?":', 'if letter in "mhV?":', EXPORT_TESTS),
    (EXPORT, "-m is not read as taking a module", 'if letter in "cmhV?":', 'if letter in "chV?":', EXPORT_TESTS),
    (EXPORT, "-h and -V are read as running the file", 'if letter in "cmhV?":', 'if letter in "cm":', EXPORT_TESTS),
    (EXPORT, "-W and -X do not take a value", 'if letter in "WX":', 'if letter in "":', EXPORT_TESTS),
    (EXPORT, "-W and -X always take the next word", "index += position == len(word) - 1", "index += 1", EXPORT_TESTS),
    (EXPORT, "-W and -X never take the next word", "index += position == len(word) - 1", "index += 0", EXPORT_TESTS),
    (EXPORT, "a program read from standard input is taken for the file", 'if word == "-":\n            return None', 'if False:\n            return None', EXPORT_TESTS),
    (EXPORT, "a long option other than the one with a value is skipped", "if word != LONG_OPTION_WITH_VALUE:\n                return None", "if False:\n                return None", EXPORT_TESTS),
    (EXPORT, "the long option with a value does not take the next word", "            index += 1\n            continue", "            continue", EXPORT_TESTS),
]


def tests_pass(project: Path, module: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", module], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class ScriptMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_the_tests_pass_through_the_copy(self):
        for module in (DETECT_TESTS, EXPORT_TESTS):
            with self.subTest(module):
                self.assertTrue(tests_pass(self.project, module))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_mutant_is_killed(self):
        for script, what, old, new, module, *when in MUTANTS:
            if when and not when[0](sys.version_info[:2]):
                continue
            with self.subTest(f"{script}: {what}"):
                path = self.project / SKILL.name / script
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(tests_pass(self.project, module), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_module_and_the_module_passes_without_the_edit(self):
        script, _, old, new, module = MUTANTS[0][:5]
        mutantgate.control(self, self.project / SKILL.name / script, old, new, lambda: tests_pass(self.project, module))


if __name__ == "__main__":
    unittest.main()
