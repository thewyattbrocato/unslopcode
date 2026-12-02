"""Every command the docs tell a user to try runs on a scratch repository and ends the way the docs say.

The documented commands are the `sh try` blocks of README.md and docs/REFERENCE.md, each line ending in `# exit N`. The
test builds a scratch git repository (a Python project with a bare except and unittest tests, no manifest), runs the lines
in order, and compares each exit status with the number written beside it. The oracles that do not come from the docs are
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
from readmedoc import fenced_blocks

PAGES = ("README.md", "docs/REFERENCE.md")
LINE = re.compile(r"^(?P<command>.+?)\s+#\s*exit\s+(?P<status>\d+(?:\s+or\s+\d+)*)\s*$")
NOT_TRIED = {"fixplan": "needs an accepted rule and writes a plan file", "fixapply": "edits the repository and runs its tests", "rename": "rewrites the repository it runs in"}
FILES = {
    "app.py": "def f():\n    try:\n        pass\n    except:\n        pass\n",
    "tests/test_app.py": "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(True)\n",
}


def documented_lines() -> list:
    """(page, command, statuses) for every line of every `sh try` block; `# exit 1 or 2` allows either."""
    found = []
    for page in PAGES:
        for info, body in fenced_blocks((ROOT / page).read_text(encoding="utf-8")):
            if info != "sh try":
                continue
            for line in body.splitlines():
                parsed = LINE.match(line)
                if not parsed:
                    raise AssertionError(f"{page}: a line of a `sh try` block has no `# exit N`: {line!r}")
                found.append((page, parsed["command"], {int(n) for n in re.findall(r"\d+", parsed["status"])}))
    return found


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

    def test_every_script_the_reference_shows_a_command_for_is_tried_or_excused(self):
        text = (ROOT / "docs" / "REFERENCE.md").read_text(encoding="utf-8")
        shown = set(re.findall(r"python3 <skill>/scripts/(\w+)\.py", text))
        tried = {re.search(r"scripts/(\w+)\.py", command).group(1) for _, command, _ in documented_lines()}
        self.assertEqual(sorted(shown - tried - set(NOT_TRIED)), [])
        self.assertTrue(set(NOT_TRIED) <= shown, "an excused script is not documented any more; drop it from NOT_TRIED")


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

    def test_a_line_without_a_status_is_refused(self):
        self.assertIsNone(LINE.match("python3 -B <skill>/scripts/inventory.py <repo>"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_status_may_name_two_outcomes_and_either_passes_but_a_third_does_not(self):
        parsed = LINE.match("python3 -c 'pass'    # exit 1 or 2")
        self.assertEqual({int(n) for n in re.findall(r"\d+", parsed["status"])}, {1, 2})
        for code, wrong in ((1, 0), (2, 0), (0, 1)):
            problems = run_lines([("page", f"python3 -c 'import sys; sys.exit({code})'", {1, 2})], self.repo, self.ledger)
            self.assertEqual(len(problems), wrong, problems)


if __name__ == "__main__":
    unittest.main()
