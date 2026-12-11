"""The Python version the project says it needs is the one its CI tests and its code is written for.

The floor is read from the CI matrix, the one place a version is actually run. Every page that states it must state
that one, the skill's own validator must accept the skill's front matter, and every Python file the repository holds must
parse with the grammar of that version: the files git tracks, or, in a copy with no git directory, the files a walk
finds. A page that still says an older version, or a matrix that moved without the pages, fails here.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import miniworkflow
from helpers import ROOT, SKILL, present
from releasekit import WORKFLOWS

# "Python 3.10 or newer", "on Python 3.10 and the latest 3.x", and the heading of the page that records the floor run.
CLAIM = re.compile(r"Python (\d+\.\d+)(?= or newer| and the latest)|^## Python (\d+\.\d+) floor run$", re.MULTILINE)
PAGES = present("README.md", "CONTRIBUTING.md", "docs/REFERENCE.md", "docs/TESTING.md",
         f"{SKILL.name}/SKILL.md", "site/index.html")

# What a git checkout does not hold: caches, build output, environments and the folders the repository's .gitignore names.
# The walk used when there is no git directory skips the same folders, so it lists what git would list.
NOT_IN_A_CHECKOUT = {".git", "__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache", "node_modules", "build", "dist",
                     ".venv", "venv", "notes", "books"}


def is_git_checkout(root: Path) -> bool:
    """True when `root` is itself the top of a git working tree; a copy inside some other repository is not."""
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root, capture_output=True, text=True).stdout.strip()
    except OSError:  # no git program
        return False
    return bool(top) and Path(top).resolve() == root.resolve()


def walked_python_files(root: Path) -> list[str]:
    names = []
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = sorted(d for d in subfolders if d not in NOT_IN_A_CHECKOUT and not d.endswith(".egg-info"))
        names += [(Path(folder) / name).relative_to(root).as_posix() for name in sorted(files) if name.endswith(".py")]
    return names


def python_files(root: Path) -> list[str]:
    """Every Python file of the repository: what git tracks when there is a git directory, else a walk of the copy."""
    if is_git_checkout(root):
        listed = subprocess.run(["git", "ls-files", "-z", "--", "*.py"], cwd=root, capture_output=True).stdout
        return [name for name in listed.decode("utf-8").split("\0") if name]
    return walked_python_files(root)


def matrix_floor() -> str:
    ci = miniworkflow.loads((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))
    return ci["jobs"]["check"]["strategy"]["matrix"]["python-version"][0]


class Floor(unittest.TestCase):
    def test_the_ci_matrix_starts_at_the_floor_the_owner_chose(self):
        self.assertEqual(matrix_floor(), "3.10")

    def test_every_page_that_states_the_floor_states_the_one_the_ci_matrix_runs(self):
        floor = matrix_floor()
        for page in PAGES:
            with self.subTest(page):
                stated = [a or b for a, b in CLAIM.findall((ROOT / page).read_text(encoding="utf-8"))]
                self.assertTrue(stated, f"{page} no longer states the floor")
                self.assertEqual(set(stated), {floor}, f"{page} states {sorted(set(stated))}, the matrix runs {floor}")

    def test_the_skills_own_validator_accepts_the_front_matter_that_states_it(self):
        done = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / "validate_skill.py"), str(SKILL)],
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    @unittest.skipIf(sys.version_info < (3, 10), "the parser of this Python cannot read the 3.10 grammar")
    def test_every_python_file_the_repository_holds_parses_with_the_grammar_of_the_floor(self):
        major, minor = (int(part) for part in matrix_floor().split("."))
        names = python_files(ROOT)
        self.assertGreater(len(names), 100)
        for name in names:
            with self.subTest(name):
                ast.parse((ROOT / name).read_bytes(), filename=name, feature_version=(major, minor))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(sys.version_info < (3, 10), "the parser of this Python cannot read the 3.10 grammar")
    def test_the_grammar_check_passes_in_a_copy_of_the_repository_that_has_no_git_directory(self):
        # The recorder runs the suite in such a copy, and so does a clean single-commit branch exported without history.
        # Oracle: the real unittest run of that one test in the copy, which must end with status 0.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        copy = Path(scratch.name) / "copy"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.assertFalse((copy / ".git").exists())
        test_id = "test_python_floor.Floor.test_every_python_file_the_repository_holds_parses_with_the_grammar_of_the_floor"
        done = subprocess.run([sys.executable, "-B", "-m", "unittest", test_id], cwd=copy / "tests", capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


class Listing(unittest.TestCase):
    """The two ways of listing the Python files agree, so a copy with no git directory is held to the same rule."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def tree(self, name: str, files: dict) -> Path:
        root = self.scratch / name
        for relative, text in files.items():
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text(text, encoding="utf-8")
        return root

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(shutil.which("git") is None, "no git program to act as the oracle")
    def test_the_walk_lists_what_git_lists_and_leaves_out_what_a_checkout_would_not_hold(self):
        # Oracle: `git ls-files` in a real repository whose .gitignore names the generated folders, after `git add -A`.
        root = self.tree("repo", {
            ".gitignore": "__pycache__/\nbuild/\nnode_modules/\n.ruff_cache/\n",
            "a.py": "x = 1\n", "pkg/b.py": "y = 2\n", "pkg/sub/c.py": "z = 3\n", "pkg/notes.txt": "not python\n",
            "__pycache__/a.py": "cached\n", "pkg/__pycache__/b.py": "cached\n", "build/lib/d.py": "built\n",
            "node_modules/dep/e.py": "dependency\n", ".ruff_cache/f.py": "cache\n"})
        git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run([*git, "init", "-q"], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        tracked = subprocess.run([*git, "ls-files", "-z", "--", "*.py"], capture_output=True, text=True, check=True).stdout
        tracked = sorted(name for name in tracked.split("\0") if name)
        self.assertEqual(tracked, ["a.py", "pkg/b.py", "pkg/sub/c.py"])  # the plan: three files, whatever else is on disk
        self.assertEqual(sorted(walked_python_files(root)), tracked)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_without_a_git_directory_the_listing_is_the_walk_in_a_stable_order(self):
        root = self.tree("copy", {"b.py": "", "a.py": "", "z/y.py": "", "z/__pycache__/y.py": "", "pkg.egg-info/g.py": "", "z/readme.md": ""})
        self.assertEqual(python_files(root), ["a.py", "b.py", "z/y.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(shutil.which("git") is None, "no git program to look inside")
    def test_a_copy_inside_another_repository_is_not_listed_from_that_repository(self):
        outer = self.tree("outer", {"outer_only.py": "", "copy/inner.py": ""})  # the copy's file is not one the outer repository tracks
        subprocess.run(["git", "-C", str(outer), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(outer), "add", "outer_only.py"], check=True)
        self.assertEqual(python_files(outer / "copy"), ["inner.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_this_repository_lists_more_than_a_hundred_files_either_way(self):
        self.assertGreater(len(walked_python_files(ROOT)), 100)
        self.assertGreater(len(python_files(ROOT)), 100)


if __name__ == "__main__":
    unittest.main()
