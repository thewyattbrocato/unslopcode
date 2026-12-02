"""Weaken the vulture adapter and its catalog rules on purpose and show a named test notices each time.

Each mutant is a one-place edit of a script or of the catalog in a throwaway copy of the whole project; the one test named
for it runs against the copy, and the mutant is killed when that test fails. A control run of every named test with no edit
must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

The named tests use a stand-in vulture, so they run, and kill, with no real vulture installed.

Weakenings that change nothing are not listed, because no test could kill them: for py-dead-004 a floor of 0 instead of 60
(vulture never marks a function, class or method below 60) is one; the pull request lists it as a survivor.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

DEAD = "scripts/_deadcode.py"
DETECT = "scripts/detect.py"
FIXPLAN = "scripts/fixplan.py"
CATALOG = "assets/catalog/python.yaml"
ADAPTER = "test_detect_vulture.Adapter"
KEEPS = f"{ADAPTER}.test_each_rule_keeps_its_own_confidence_and_kinds"
ARGV = f"{ADAPTER}.test_the_run_floor_is_the_lowest_floor_asked_and_every_tracked_python_file_is_passed"
SHIPPED = f"{ADAPTER}.test_the_shipped_rules_read_the_same_report_as_the_hand_written_ones_and_carry_the_caution_to_the_card"
CRASH = f"{ADAPTER}.test_a_crash_is_a_failed_tool_never_a_clean_result"
SCOPE = f"{ADAPTER}.test_scope_narrows_what_is_reported_not_what_vulture_reads"
UNPARSED = f"{ADAPTER}.test_a_file_vulture_cannot_parse_is_listed_as_unparsed_and_makes_the_run_inconclusive"
WARNING = f"{ADAPTER}.test_a_syntax_warning_on_stderr_is_not_a_file_vulture_could_not_parse"
MISSING = "test_detect_vulture.AbsentAndCrashed.test_vulture_missing_from_path_exits_2_and_says_so"
NOFIX = "test_detect_vulture.NoAutomaticFix.test_the_fix_planner_refuses_both_rules_and_writes_no_plan"
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the confidence floor and the kinds
    (DEAD, "the confidence floor is dropped from each check's filter",
     "if confidence >= floor and (kinds is None or unused_kind(message) in kinds):", "if kinds is None or unused_kind(message) in kinds:", KEEPS),
    (DEAD, "the kind filter is dropped",
     "if confidence >= floor and (kinds is None or unused_kind(message) in kinds):", "if confidence >= floor:", KEEPS),
    (DEAD, "the floor is off by one", "if confidence >= floor and", "if confidence > floor and", KEEPS),
    (DEAD, "vulture runs with no floor", '"--min-confidence", str(min(floor for floor, _ in wants.values())),', '"--min-confidence", "0",', ARGV),
    (DEAD, "vulture runs at the highest floor, so a lower rule loses its findings",
     '"--min-confidence", str(min(floor for floor, _ in wants.values())),', '"--min-confidence", str(max(floor for floor, _ in wants.values())),', ARGV),
    (CATALOG, "the confidence-100 rule runs at 60", 'ref: "min-confidence=100"', 'ref: "min-confidence=60"', SHIPPED),
    (CATALOG, "the functions rule loses its kinds", 'ref: "min-confidence=60,kind=function,kind=class,kind=method"', 'ref: "min-confidence=60"', SHIPPED),
    (CATALOG, "the functions rule also lists unused properties", 'ref: "min-confidence=60,kind=function,kind=class,kind=method"',
     'ref: "min-confidence=60,kind=function,kind=class,kind=method,kind=property"', SHIPPED),
    # the site
    (DEAD, "the reported line is off by one", 'in kinds):\n                found[check["id"]].append((path, line, check["id"]))',
     'in kinds):\n                found[check["id"]].append((path, line + 1, check["id"]))', KEEPS),
    (DEAD, "the reported file is the wrong one", 'in kinds):\n                found[check["id"]].append((path, line, check["id"]))',
     'in kinds):\n                found[check["id"]].append((files[0], line, check["id"]))', KEEPS),
    # a missing tool, a crash and unreadable output are never clean
    (DETECT, "a missing tool is not a reason, so the run is clean",
     'causes.append({"kind": kind, "tool": check["tool"], "check": cid, "message": reason})\n            continue', "continue", MISSING),
    (DETECT, "an inconclusive run exits 0", 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}', 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 0}', MISSING),
    (DEAD, "a crash is read as a clean run",
     'raise ToolFailure(f"vulture exited {done.returncode}: {error_line([line for line in stderr if line.strip()])}",\n                          done.returncode, "tool-failed")',
     "return found", CRASH),
    (DEAD, "a line detect cannot read is skipped",
     'raise ToolFailure(f"vulture printed a line detect cannot read: {line[:120]!r}", kind="tool-failed")', "continue", CRASH),
    (DEAD, "a timeout is read as a clean run", 'raise ToolFailure(f"vulture timed out after {timeout}s", kind="timeout") from None', "return found",
     f"{ADAPTER}.test_a_vulture_that_runs_out_of_time_is_a_timeout_never_a_clean_result"),
    (DEAD, "too many files for one command is read as a clean run", "if sum(len(path) + 1 for path in files) > VULTURE_ARGV_LIMIT:", "if False:",
     f"{ADAPTER}.test_too_many_files_for_one_command_is_inconclusive"),
    (DEAD, "a repository with no tracked Python file is a failure", "    if not files:\n        return found\n", "", f"{ADAPTER}.test_no_python_file_is_clean_without_running_vulture"),
    # what vulture could not read
    (DEAD, "a file vulture could not parse is not listed", "        if unparsed is not None:\n            unparsed.append((\"vulture\"", "        if False:\n            unparsed.append((\"vulture\"", UNPARSED),
    (DEAD, "a syntax warning is read as a parse error", "(?!\\w*Warning:)", "", WARNING),
    # the scope
    (DEAD, "the scope does not narrow what is reported", "        if not in_scope_path(path, scope):\n            continue\n        for check in checks:\n            floor, kinds",
     "        for check in checks:\n            floor, kinds", SCOPE),
    (DEAD, "the scope narrows what vulture reads", 'if path.endswith(".py") and os.path.isfile', 'if path.endswith(".py") and in_scope_path(path, scope) and os.path.isfile', SCOPE),
    # the caution the card shows, and the rule's place
    (CATALOG, "the 60% caution is dropped from the card's lines",
     "vulture marks these at 60% confidence and is wrong when code is called by name, by a framework or by a decorator, so check each one by hand before removing anything.",
     "vulture marks these and finds dead code.", SHIPPED),
    (CATALOG, "the check-by-hand sentence is dropped from the card's lines", "so check each one by hand before removing anything.", "so go ahead.", SHIPPED),
    (FIXPLAN, "the fix planner no longer refuses a vulture rule", 'if check["tool"] in ("vulture", "knip"):', 'if check["tool"] in ("knip",):', NOFIX),
]


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class VultureMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_in_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(run_test(self.project, test))

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for file, what, old, new, test in MUTANTS:
            with self.subTest(f"{file}: {what}"):
                path = self.project / SKILL.name / file
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(run_test(self.project, test), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        file, _, old, new, test = MUTANTS[0]
        mutantgate.control(self, self.project / SKILL.name / file, old, new, lambda: run_test(self.project, test))


if __name__ == "__main__":
    unittest.main()
