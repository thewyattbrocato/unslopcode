"""Weaken the Python file listing of the floor test on purpose, and show the tests notice.

Each mutant is a one-place edit of tests/test_python_floor.py in a throwaway copy of the whole project, which has no git
directory, so the listing that is under test is the walk. The tests named for it run against the copy, and a mutant is
killed when one of them fails. A control run with no edit must pass first, so a kill is never the harness breaking. A
mutant counts as killed only when a test fails, not when the edit breaks the file: a syntax or import error is refused.

Not listed, because it changes nothing a caller can see: making is_git_checkout always say no (a copy with no git
directory, the only place the walk is read, gets the same answer).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import List, Tuple

import mutantgate
from helpers import ROOT

FLOOR = "tests/test_python_floor.py"
F = "test_python_floor.Floor.test_every_python_file_the_repository_holds_parses_with_the_grammar_of_the_floor"
L = "test_python_floor.Listing."

# (file, what the weakening is, the text in it, its replacement, the tests that must notice)
Mutant = Tuple[str, str, str, str, List[str]]
MUTANTS: List[Mutant] = [
    (FLOOR, "the fallback list is empty", "    return walked_python_files(root)\n", "    return []\n",
     [F, L + "test_without_a_git_directory_the_listing_is_the_walk_in_a_stable_order"]),
    (FLOOR, "the walk finds nothing", "    return names\n", "    return []\n",
     [F, L + "test_the_walk_lists_what_git_lists_and_leaves_out_what_a_checkout_would_not_hold"]),
    (FLOOR, "the walk lists the cache folders", '{".git", "__pycache__", ".ruff_cache",', '{".git", ".ruff_cache",',
     [L + "test_the_walk_lists_what_git_lists_and_leaves_out_what_a_checkout_would_not_hold"]),
    (FLOOR, "the walk lists build output", '"node_modules", "build", "dist",', '"node_modules", "dist",',
     [L + "test_the_walk_lists_what_git_lists_and_leaves_out_what_a_checkout_would_not_hold"]),
    (FLOOR, "the walk lists a packaging folder", 'and not d.endswith(".egg-info"))', ")",
     [L + "test_without_a_git_directory_the_listing_is_the_walk_in_a_stable_order"]),
    (FLOOR, "the walk lists only the top folder", "        subfolders[:] = sorted(", "        subfolders[:] = [] and sorted(",
     [F, L + "test_without_a_git_directory_the_listing_is_the_walk_in_a_stable_order"]),
    (FLOOR, "a file other than Python is listed", 'if name.endswith(".py")]', "]",
     [L + "test_without_a_git_directory_the_listing_is_the_walk_in_a_stable_order"]),
    (FLOOR, "a copy inside another repository is listed from that repository", "    return bool(top) and Path(top).resolve() == root.resolve()",
     "    return bool(top)", [L + "test_a_copy_inside_another_repository_is_not_listed_from_that_repository"]),
]


def run_tests(project: Path, ids: List[str]) -> Tuple[bool, str]:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", *ids], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0, done.stderr


class FloorMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_with_no_edit_the_named_tests_pass_through_the_copy(self):
        self.assertTrue(run_tests(self.project, sorted({i for *_, ids in MUTANTS for i in ids}))[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only
    def test_every_mutant_is_killed(self):
        for relative, what, old, new, ids in MUTANTS:
            with self.subTest(what):
                path = self.project / relative
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    passed, output = run_tests(self.project, ids)
                    self.assertFalse(passed, "survived: " + ", ".join(ids))
                    for broken in ("SyntaxError", "IndentationError", "ImportError", "ModuleNotFoundError"):
                        self.assertNotIn(broken, output, "the edit broke the file; that is not a kill")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_the_empty_fallback_is_killed_by_its_named_tests_and_they_pass_without_the_edit(self):
        relative, _, old, new, ids = MUTANTS[0]
        mutantgate.control(self, self.project / relative, old, new, lambda: run_tests(self.project, ids)[0])


if __name__ == "__main__":
    unittest.main()
