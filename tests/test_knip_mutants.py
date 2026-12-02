"""Weaken the knip adapter, its consent gate and its catalog rules on purpose and show a named test notices each time.

Each mutant is a one-place edit of a script or of the catalog in a throwaway copy of the whole project; the one test named
for it runs against the copy, and the mutant is killed when that test fails. A control run of every named test with no edit
must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

The named tests use a stand-in knip, so they run, and kill, with no real knip installed.

Weakenings that change nothing are not listed, because no test could kill them: knip exiting 2 with a report on stdout is one
(knip prints no report when it fails), so reading exit 2 as a possible success changes nothing; the pull request lists it.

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
TOOLRUN = "scripts/_toolrun.py"
CATALOG = "assets/catalog/typescript.yaml"
STUB = "test_detect_knip.Stub"
KEEPS = f"{STUB}.test_each_rule_keeps_its_own_issue_types_and_a_file_is_line_1"
ARGV = f"{STUB}.test_knip_runs_once_with_the_union_of_the_issue_types_read_only_and_with_no_cache"
SHIPPED = f"{STUB}.test_the_shipped_rules_read_the_same_report_as_the_hand_written_ones_and_carry_their_lists"
CRASH = f"{STUB}.test_a_crash_is_a_failed_tool_never_a_clean_result"
CONSENT = f"{STUB}.test_without_consent_knip_is_never_run_and_the_run_is_inconclusive"
NOPACKAGE = f"{STUB}.test_a_repository_with_no_package_json_is_not_asked_and_says_why"
LOCAL = f"{STUB}.test_the_repositorys_own_knip_runs_before_the_one_on_path_like_eslint"
SCOPE = f"{STUB}.test_scope_narrows_what_is_reported_not_what_knip_reads"
REFS = f"{STUB}.test_a_ref_detect_cannot_read_is_refused_when_the_checks_load"
MISSING = "test_detect_knip.AbsentAndCrashed.test_knip_missing_from_path_exits_2_and_says_so"
MESSAGE = "test_detect_knip.AbsentAndCrashed.test_a_knip_that_crashes_exits_2_with_its_message"
NOCONSENT = "test_detect_knip.AbsentAndCrashed.test_no_consent_exits_2_and_runs_no_knip"
NOFIX = "test_detect_knip.NoAutomaticFix.test_the_fix_planner_refuses_every_knip_rule_and_writes_no_plan"
APPEND = 'if kind in wants[check["id"]]:\n                found[check["id"]].append((path, line, check["id"]))'
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the issue types
    (DEAD, "knip is asked for exports only", '"--include", ",".join(sorted(asked))]', '"--include", "exports"]', ARGV),
    (DEAD, "a check keeps issue types it does not name", "            if kind in wants[check[\"id\"]]:\n                found", "            if True:\n                found", KEEPS),
    (DEAD, "a check keeps only its first issue type", "            if kind in wants[check[\"id\"]]:\n                found", "            if kind == sorted(wants[check[\"id\"]])[0]:\n                found", KEEPS),
    (CATALOG, "the exports rule asks for files", 'ref: "--include exports"', 'ref: "--include files"', SHIPPED),
    (CATALOG, "the files rule asks for exports", 'ref: "--include files"', 'ref: "--include exports"', SHIPPED),
    (CATALOG, "the dependency rule loses unresolved imports", 'ref: "--include unlisted,unresolved"', 'ref: "--include unlisted"', SHIPPED),
    # the site
    (DEAD, "the reported line is off by one", APPEND,
     'if kind in wants[check["id"]]:\n                found[check["id"]].append((path, line + 1, check["id"]))', KEEPS),
    (DEAD, "an unused file is reported at line 2", 'line = item.get("line", 1)', 'line = item.get("line", 2)', KEEPS),
    (DEAD, "a line that is not a positive integer is trusted", "line if type(line) is int and line >= 1 else 1", "line",
     f"{STUB}.test_a_line_knip_does_not_give_or_gives_badly_is_line_1"),
    (DEAD, "the reported file is the wrong one", APPEND,
     'if kind in wants[check["id"]]:\n                found[check["id"]].append(("package.json", line, check["id"]))', KEEPS),
    # a report detect cannot read is never clean
    (DEAD, "a report that is not a list of issues is read as clean",
     'raise ToolFailure("knip printed a report that is not a list of issues", kind="tool-failed")', "return []", CRASH),
    (DEAD, "issues that are not a list are skipped",
     'raise ToolFailure(f"knip printed a report whose {kind} are not a list", kind="tool-failed")', "continue", CRASH),
    # the gate: no consent, no package.json, the repository's own knip, a missing tool
    (DETECT, "the user's no is ignored", "        if tool in skip_tools:", "        if False:", CONSENT),
    (DETECT, "the user's no is ignored on the command line", "        if tool in skip_tools:", "        if False:", NOCONSENT),
    (DETECT, "a skip at the user's request is reported as a missing tool",
     '("skipped-by-request" if check["tool"] in requested else "tool-missing")', '"tool-missing"', CONSENT),
    (DETECT, "knip runs in a repository with no package.json", '        if "package.json" not in tracked:', "        if False:", NOPACKAGE),
    (DETECT, "the repository's own knip is not used", 'candidates = [local if os.access(local, os.X_OK) else shutil.which("knip")]',
     'candidates = [shutil.which("knip")]', LOCAL),
    (DETECT, "a missing tool is not a reason, so the run is clean",
     'causes.append({"kind": kind, "tool": check["tool"], "check": cid, "message": reason})\n            continue', "continue", MISSING),
    (DETECT, "an inconclusive run exits 0", 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}', 'STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 0}', MISSING),
    (DETECT, "the install hint for knip is dropped", '"knip": "npm install --save-dev knip, and a package.json at the repository root",', '"knip": "",', MISSING),
    # the scope, the refs, the message, the fix
    (DEAD, "the scope does not narrow what is reported", "        if not in_scope_path(path, scope):\n            continue\n        for check in checks:\n            if kind in",
     "        for check in checks:\n            if kind in", SCOPE),
    (DEAD, "any ref is read as issue types", "    if not types or any(kind not in KNIP_TYPES for kind in types):", "    if not found:", REFS),
    (DEAD, "a ref with a flag after the types is accepted", r'KNIP_REF = re.compile(r"^--include (?P<types>[A-Za-z]+(?:,[A-Za-z]+)*)$")',
     r'KNIP_REF = re.compile(r"^--include (?P<types>[A-Za-z]+(?:,[A-Za-z]+)*)")', REFS),
    (TOOLRUN, "knip's own error line is not picked", '        if line.startswith("ERROR:"):', "        if False:", MESSAGE),
    (FIXPLAN, "the fix planner no longer refuses a knip rule", 'if check["tool"] in ("vulture", "knip"):', 'if check["tool"] in ("vulture",):', NOFIX),
]


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class KnipMutants(unittest.TestCase):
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
