"""Every command in the table below runs on a scratch repository and ends with the exit status the table gives.

The table is COMMANDS: each script's safe invocation and the status it ends with. `<skill>` is the skill folder, `<repo>`
the scratch repository and `<ledger>` a file outside it; the lines run in order. The test builds a scratch git repository
(a Python project with a bare except and unittest tests, no manifest), runs the lines in order, and compares each exit
status with the table. The oracles that do not come from the docs are
what the test itself knows about the scratch repository: the repository is byte for byte as it was afterwards, the
inventory's test command really runs the repository's tests, and no run ends in a traceback.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
from _config import LEDGER_DIR
from gitrepo import build_repo

# `detect.py` ends 1 when ruff, ast-grep and vulture are installed, because the scratch repository has a bare `except`, and 2
# when one of them is missing, because the run is then inconclusive; it ends 0 only for a repository with nothing to report.
COMMANDS = (
    ("python3 -B <skill>/scripts/inventory.py <repo>", {0}),
    ("python3 -B <skill>/scripts/detect.py <repo> --checks <skill>/assets/catalog/python.yaml", {1, 2}),
    ("python3 -B <skill>/scripts/redundancy.py <repo> --checks <skill>/assets/catalog/python.yaml", {0, 2}),
    ("python3 -B <skill>/scripts/conventions.py <repo>", {0}),
    ("python3 -B <skill>/scripts/ledger.py --file <ledger> validate", {1}),
    ("python3 -B <skill>/scripts/ledger.py --file <ledger> set py-err-001 accepted --from-catalog <skill>/assets/catalog/python.yaml --tier instructed", {0}),
    ("python3 -B <skill>/scripts/ledger.py --file <ledger> validate", {0}),
    ("python3 -B <skill>/scripts/ledger.py --file <ledger> get py-err-001 status", {0}),
    ("python3 -B <skill>/scripts/export.py --repo <repo> --file <ledger>", {0}),
    ("python3 -B <skill>/scripts/export_counts.py --repo <repo> --file <ledger>", {0}),
    ("python3 -B <skill>/scripts/demote.py candidates --repo <repo> --file <ledger>", {0}),
    ("python3 -B <skill>/scripts/packs.py --repo <repo> --file <ledger>", {0}),
    ("python3 -B <skill>/scripts/catalog.py verify python", {0}),
    ("python3 -B <skill>/scripts/inventory.py <repo> --scope no-such-folder", {2}),
)
NOT_TRIED = {"fixplan": "needs an accepted rule and writes a plan file", "fixapply": "edits the repository and runs its tests", "rename": "rewrites the repository it runs in",
             "selfcheck": "checks this repository, not a scratch one", "validate_skill": "checks this repository, not a scratch one"}
# Library modules, not commands a user runs.
NOT_COMMANDS = {"listcheck", "miniyaml", "schemalite"}
FILES = {
    "app.py": "def f():\n    try:\n        pass\n    except:\n        pass\n",
    "tests/test_app.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n",
}


def documented_lines() -> list:
    """(page, command, statuses) for every row of COMMANDS; `{1, 2}` allows either."""
    return [("COMMANDS", command, statuses) for command, statuses in COMMANDS]


def tree_digest(path: Path) -> dict:
    return {str(p.relative_to(path)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file() and ".git" not in p.relative_to(path).parts[:1]}


def run_lines(lines: list, repo: Path, ledger: Path) -> list:
    """Run each (page, command, statuses) with the placeholders filled in; return the problems found."""
    problems = []
    env = {"PATH": os.environ["PATH"], "HOME": str(ledger.parent), "LC_ALL": "C", "PYTHONDONTWRITEBYTECODE": "1"}
    for page, command, statuses in lines:
        words = [str(ROOT / SKILL.name) if w == "<skill>" else w for w in shlex.split(command)]
        words = [sys.executable if w == "python3" else w for w in words]
        words = [w.replace("<skill>", str(SKILL)).replace("<repo>", str(repo)).replace("<ledger>", str(ledger)) for w in words]
        done = subprocess.run(words, cwd=str(repo.parent), env=env, capture_output=True, text=True)
        if done.returncode not in statuses:
            problems.append(f"{page}: `{command}` ended {done.returncode}, documented {sorted(statuses)}: {done.stderr.strip()[:200]}")
        if "Traceback" in done.stderr:
            problems.append(f"{page}: `{command}` ended in a traceback")
    return problems


class DocumentedCommands(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = build_repo(Path(scratch.name) / "repo", FILES)
        self.ledger = Path(scratch.name) / "ledger" / "rules.yaml"
        self.ledger.parent.mkdir()
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "init"], check=True)

    def test_there_are_documented_commands_to_run(self):
        self.assertGreaterEqual(len(documented_lines()), 10)

    def test_every_documented_command_ends_as_documented(self):
        self.assertEqual(run_lines(documented_lines(), self.repo, self.ledger), [])

    def test_the_run_leaves_the_scratch_repository_as_it_was(self):
        before = tree_digest(self.repo)
        status = subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"], capture_output=True, text=True).stdout
        run_lines(documented_lines(), self.repo, self.ledger)
        self.assertEqual(tree_digest(self.repo), before)
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "status", "--porcelain"], capture_output=True, text=True).stdout, status)
        self.assertFalse((self.repo / LEDGER_DIR).exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_detect_on_the_scratch_repository_ends_1_with_the_tools_and_2_without_them(self):
        """The scratch repository has a bare except, which ruff and ast-grep report; with either tool missing the run cannot say clean."""
        have_tools = all(shutil.which(tool) for tool in ("ruff", "ast-grep"))
        done = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / "detect.py"), str(self.repo), "--checks", str(SKILL / "assets" / "catalog" / "python.yaml")],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 1 if have_tools else 2, done.stderr)
        self.assertEqual(json.loads(done.stdout)["status"], "findings" if have_tools else "inconclusive")

    def test_the_test_command_inventory_prints_for_a_repository_with_no_manifest_runs_its_tests(self):
        out = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / "inventory.py"), str(self.repo)], capture_output=True, text=True)
        (item,) = json.loads(out.stdout)["test_commands"]["items"]
        line = item["command"].replace("python ", shlex.quote(sys.executable) + " ", 1)
        done = subprocess.run(line, shell=True, cwd=str(self.repo), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 test", done.stderr)

    def test_every_script_is_tried_or_excused(self):
        shown = {path.stem for path in (SKILL / "scripts").glob("*.py") if not path.name.startswith("_")} - NOT_COMMANDS
        tried = {re.search(r"scripts/(\w+)\.py", command).group(1) for command, _ in COMMANDS}
        self.assertEqual(sorted(shown - tried - set(NOT_TRIED)), [])
        self.assertTrue(set(NOT_TRIED) <= shown, "an excused script is gone; drop it from NOT_TRIED")


class TheComparisonCatchesWhatItIsThereFor(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.repo = build_repo(Path(scratch.name) / "repo", FILES)
        self.ledger = Path(scratch.name) / "rules.yaml"

    def test_a_wrong_documented_status_is_reported(self):
        problems = run_lines([("page", "python3 -B <skill>/scripts/inventory.py <repo>", {3})], self.repo, self.ledger)
        self.assertEqual(len(problems), 1)
        self.assertIn("ended 0, documented [3]", problems[0])

    def test_a_traceback_is_reported_even_when_the_status_matches(self):
        command = "python3 -c 'import sys; sys.stderr.write(\"Traceback (most recent call last):\\n\"); sys.exit(1)'"
        problems = run_lines([("page", command, {1})], self.repo, self.ledger)
        self.assertEqual(len(problems), 1)
        self.assertIn("traceback", problems[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_status_may_name_two_outcomes_and_either_passes_but_a_third_does_not(self):
        for code, wrong in ((1, 0), (2, 0), (0, 1)):
            problems = run_lines([("page", f"python3 -c 'import sys; sys.exit({code})'", {1, 2})], self.repo, self.ledger)
            self.assertEqual(len(problems), wrong, problems)


if __name__ == "__main__":
    unittest.main()
