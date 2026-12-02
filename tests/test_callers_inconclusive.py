"""Every command here that reads a detect result or runs a check script handles status 2: never clean, never a crash.

Each test runs the caller's own command line. The callers that never run detect.py or a check script (export.py,
demote.py, selfcheck.py, the Makefile and the staged CI workflows) have nothing to read, so they have no test here.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from convrepo import ConventionCase, module
from gitrepo import RepoCase
from helpers import ROOT, SCRIPTS, SKILL, TempTree

BARE = "def f():\n    try:\n        pass\n    except:\n        pass\n"
EXC = "py-conv-exception-name-001"


def python_command(script, *args, env=None):
    return subprocess.run([sys.executable, "-B", str(script), *args], capture_output=True, text=True, env=env, timeout=120)


def path_with_git_only(case):
    """A PATH that holds git and nothing else, so no checker is found."""
    scratch = tempfile.TemporaryDirectory()
    case.addCleanup(scratch.cleanup)
    os.symlink(shutil.which("git"), Path(scratch.name) / "git")
    return {**os.environ, "PATH": scratch.name}


class CatalogVerifyDoesNotPassAnInconclusiveScript(TempTree):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_script_that_exits_2_on_its_fixture_is_a_fail_not_an_ok(self):
        script = self.skill / "assets" / "catalog" / "python" / "py-err-005" / "check.py"
        script.write_text(
            "import json, sys\n"
            "CHECK_ID = \"py-err-005\"\n"
            "print(json.dumps({'check': 'py-err-005', 'findings': [], 'unchecked': ['x.py'], "
            "'status': 'inconclusive', 'reasons': []}))\n"
            "sys.exit(2)\n", encoding="utf-8")
        done = self.run_script("catalog.py", "verify", "python")
        row = next(line for line in done.stdout.splitlines() if " py-err-005:" in line)
        self.assertTrue(row.startswith("fail "), row)
        self.assertIn("exited 2", row)
        self.assertEqual(done.returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_script_that_exits_1_with_exactly_the_marked_lines_is_ok(self):
        done = self.run_script("catalog.py", "verify", "python")
        row = next(line for line in done.stdout.splitlines() if " py-err-005:" in line)
        self.assertTrue(row.startswith("ok "), row)  # the shipped script finds its marked lines and exits 1 on them


class ProofRunIsInconclusiveWhenAToolIsMissing(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_the_detector_did_not_run_exits_2_and_is_never_a_match(self):
        root = self.repo({"src/a.py": BARE})
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        checks = Path(scratch.name) / "checks.yaml"
        checks.write_text('- id: py-err-001\n  severity: high\n  detection:\n    method: ruff\n    ref: "E722"\n')
        done = subprocess.run([sys.executable, "-I", str(ROOT / "tests" / "proof_detector.py"), root, str(checks)],
                              capture_output=True, text=True, env=path_with_git_only(self), timeout=120)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("detector status: inconclusive", done.stdout)
        self.assertIn("SKIPPED by detector", done.stdout)
        self.assertNotIn("MATCH", done.stdout)


class ConventionsDoesNotShowAnInconclusiveCountAsAZero(ConventionCase):
    def exception_repo(self):
        repo = self.repo()
        body = "try:\n    run()\nexcept ValueError as exc:\n    log(exc)\n"
        for index in range(12):
            repo.commit("alder" if index % 2 else "birch", {f"m{index}.py": body + module(1, 0, f"m{index}")})
        return repo

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_count_from_a_check_an_inconclusive_run_names_is_marked_and_the_others_are_not(self):
        repo = self.exception_repo()
        detect = self.tmp() / "detect.json"
        detect.write_text(json.dumps({
            "status": "inconclusive",
            "reasons": [{"kind": "unparsed", "tool": "ruff", "checks": ["py-err-001"], "message": "ruff could not read 1 file", "count": 1}],
            "checks": [{"id": "py-err-001", "tool": "ruff", "hits": 0}, {"id": "py-err-003", "tool": "ruff", "hits": 5}],
            "skipped": [],
        }))
        result = self.practice(self.conv(repo.dir, "--detect", str(detect)), EXC)
        by_check = {entry["check"]: entry for entry in result["tool_hits"]}
        self.assertEqual(by_check["py-err-001"], {"check": "py-err-001", "tool": "ruff", "hits": 0, "inconclusive": True})
        self.assertEqual(by_check["py-err-003"], {"check": "py-err-003", "tool": "ruff", "hits": 5})


class FixplanRefusesWhenTheToolCannotRun(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_tool_leaves_nothing_to_plan_and_no_plan_is_written(self):
        root = self.repo({"src/a.py": BARE})
        for args in (("-c", "user.name=t", "-c", "user.email=t@t.test", "commit", "-q", "-m", "first"),):
            subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        plan = Path(scratch.name) / "plan.json"
        done = python_command(SCRIPTS / "fixplan.py", root, "--rule", "py-err-001", "--checks",
                              str(SKILL / "assets" / "catalog" / "python.yaml"), "--json", str(plan), "--allow-unrecorded",
                              env=path_with_git_only(self))
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("ruff cannot run for py-err-001", done.stderr)
        self.assertFalse(plan.exists())


if __name__ == "__main__":
    unittest.main()
