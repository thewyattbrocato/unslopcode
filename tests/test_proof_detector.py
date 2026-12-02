"""tests/proof_detector.py, the command docs/detector-proof.md tells a reader to run, on throwaway repositories.

The proof compares what detect.py reports with a direct run of each tool. It once knew only ruff, eslint and ast-grep, so a
vulture entry (no rule file) crashed it with a TypeError and a Node check script (.mjs) was handed to ast-grep. These run the
real command on a small repository with the real tools. The oracle is what each repository plants on purpose: the counts are
written in the test, from the files it makes, not read from detect.py or from the proof's own output.

Skipped, through toolskip.py, when a tool they need is not on PATH.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import re
import subprocess
import sys
import unittest

from gitrepo import RepoCase
from helpers import ROOT, SKILL
import proof_detector  # the module the proof command runs; its split leg is tested directly below
import toolskip

PROOF = ROOT / "tests" / "proof_detector.py"
PYTHON_CATALOG = SKILL / "assets" / "catalog" / "python.yaml"
TYPESCRIPT_CATALOG = SKILL / "assets" / "catalog" / "typescript.yaml"

PYTHON_FILES = {
    "src/a.py": (
        "def used():\n"
        "    return 1\n"
        "    print('never')\n"  # vulture: unreachable code, 100% confidence
        "\n\n"
        "def helper():\n"  # vulture: unused function, 60%
        "    pass\n"
        "\n\n"
        "def lookup(table, key):\n"  # vulture: unused function, 60%; py-err-005: the second handler can never run
        "    try:\n"
        "        return table[key]\n"
        "    except LookupError:\n"
        "        return None\n"
        "    except KeyError:\n"
        "        return None\n"
        "\n\n"
        "used()\n"
    ),
}
TYPESCRIPT_FILES = {
    "package.json": '{"name": "tiny", "version": "1.0.0", "main": "src/index.ts"}\n',
    "eslint.config.js": "module.exports = [{ files: ['**/*.js'], rules: {} }];\n",
    "src/index.ts": 'import { used } from "./used";\nimport pad from "left-pad";\n\nconsole.log(used(), pad("a", 3));\n',  # left-pad: not listed
    "src/used.ts": "export const used = (): number => 1;\nexport const neverImported = (): number => 2;\n",  # one unused export
    "src/orphan.ts": "export const orphan = 3;\n",  # reached by nothing
    "src/conflict.ts": "const x = 1;\n<<<<<<< HEAD\nconst y = 2;\n=======\nconst y = 3;\n>>>>>>> other\nexport { x };\n",  # one conflict block; also reached by nothing
}


def rows(text: str) -> dict:
    """id -> (direct, detector, verdict) from the proof's own table rows."""
    found = {}
    for line in text.splitlines():
        parts = line.split("\t")
        match = re.match(r"^direct=(\d+)$", parts[2]) if len(parts) > 3 else None
        if match:
            found[parts[0]] = (int(match.group(1)), int(re.match(r"^detector=(\d+)$", parts[3]).group(1)), parts[-1])
    return found


class TheProofRunsOnEveryKindOfCatalogEntry(RepoCase):
    def proof(self, files, *catalogs):
        done = subprocess.run([sys.executable, "-I", str(PROOF), self.repo(files), *map(str, catalogs)],
                              capture_output=True, text=True, timeout=600)
        return done, rows(done.stdout)

    @toolskip.skip_unless_on_path("ruff", "ast-grep", "vulture")
    def test_the_python_catalog_runs_to_the_end_with_vulture_and_script_entries_compared(self):
        done, table = self.proof(PYTHON_FILES, PYTHON_CATALOG)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        self.assertEqual(table["py-dead-003"], (1, 1, "MATCH"))  # the unreachable line
        self.assertEqual(table["py-dead-004"], (2, 2, "MATCH"))  # helper and lookup
        self.assertEqual(table["py-err-005"], (1, 1, "MATCH"))  # a Python check script, run directly
        self.assertEqual([name for name, row in table.items() if row[2] != "MATCH"], [])
        self.assertNotIn("SKIPPED", done.stdout)

    @toolskip.skip_unless_on_path("ast-grep", "eslint", "knip", "node")
    def test_the_typescript_catalog_runs_to_the_end_with_knip_and_a_node_check_compared(self):
        done, table = self.proof(TYPESCRIPT_FILES, TYPESCRIPT_CATALOG)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:] + done.stderr[-2000:])
        self.assertEqual(table["ts-merge-001"], (1, 1, "MATCH"))  # the .mjs check script, run directly under node
        self.assertEqual(table["ts-dead-001"], (1, 1, "MATCH"))  # neverImported
        self.assertEqual(table["ts-dead-003"], (3, 3, "MATCH"))  # orphan.ts, conflict.ts and the eslint config nothing imports
        self.assertEqual(table["ts-dep-001"], (1, 1, "MATCH"))  # left-pad, used and not listed
        self.assertEqual([name for name, row in table.items() if row[2] != "MATCH"], [])
        self.assertNotIn("SKIPPED", done.stdout)


SPLIT_FILES = {
    "src/a.ts": "let a: any = 1;\ndebugger;\n",  # ts-type-001: a hit; ts-dbg-001: a hit
    "test/b.ts": "let b: any = 2;\ndebugger;\n",  # ts-type-001's scope leaves tests out; ts-dbg-001 counts it as excluded: test
    "types/x.d.ts": "declare let c: any;\n",  # ts-type-001's scope leaves declaration files out
}


def row_of(text: str, rule_id: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(rule_id + "\t") and "\tdirect=" in line)


class TheProofComparesTheSplitToo(RepoCase):
    @toolskip.skip_unless_on_path("ast-grep", "eslint", "knip", "node")
    def test_each_row_shows_out_of_scope_hits_and_excluded_and_an_independent_verdict_on_them(self):
        done = subprocess.run([sys.executable, "-I", str(PROOF), self.repo(SPLIT_FILES), str(TYPESCRIPT_CATALOG)],
                              capture_output=True, text=True, timeout=600)
        self.assertNotIn("Traceback", done.stderr)
        scope = row_of(done.stdout, "ts-type-001")  # three diagnostics: one source hit, two the entry's scope leaves out
        self.assertIn("\tdirect=3\tdetector=3\t", scope)
        self.assertIn("\tout_of_scope=2\t", scope)  # types/x.d.ts and test/b.ts: the entry's exclude list
        debug = row_of(done.stdout, "ts-dbg-001")  # two diagnostics: a source hit and a test file the entry does not target
        self.assertIn("\tdirect=2\tdetector=2\t", debug)
        self.assertIn("\tout_of_scope=0\t", debug)
        self.assertIn('\texcluded={"test": 1}\t', debug)
        for row in (scope, debug):
            self.assertIn("\tsplit=OK\t", row)
            self.assertTrue(row.endswith("MATCH"))


def ts_check(*paths, exclude=()):
    return {"id": "x-001", "tool": "ast-grep", "scope": {"paths": list(paths), "exclude": list(exclude), "languages": []}}


def detector_row(hits, out_of_scope=0, **excluded):
    return {"hits": hits, "out_of_scope": out_of_scope, "excluded": dict(excluded)}


class TheIndependentLegJudgesTheSplit(unittest.TestCase):
    """The leg reads only the direct tool's paths and the check's scope, never detect's matching or classes. The expected
    splits are written here from the planted paths."""

    PATHS = ["src/a.ts", "src/b.ts", "test/c.ts", "docs/d.js"]  # three paths in `**/*.ts`: two sources and one test; one outside

    def test_a_split_that_is_right_has_no_problems(self):
        self.assertEqual(proof_detector.split_problems(ts_check("**/*.ts"), self.PATHS, detector_row(2, 1, test=1)), [])

    def test_a_wrong_out_of_scope_count_is_named(self):
        problems = proof_detector.split_problems(ts_check("**/*.ts"), self.PATHS, detector_row(3, 0))
        self.assertTrue(any("out_of_scope" in problem for problem in problems), problems)

    def test_a_test_file_counted_as_a_hit_is_named(self):
        problems = proof_detector.split_problems(ts_check("**/*.ts"), self.PATHS, detector_row(3, 1))
        self.assertTrue(any("test" in problem for problem in problems), problems)

    def test_more_test_exclusions_than_the_paths_hold_are_named(self):
        problems = proof_detector.split_problems(ts_check("**/*.ts"), self.PATHS, detector_row(1, 1, test=2))
        self.assertTrue(any("test" in problem for problem in problems), problems)

    def test_a_check_that_targets_tests_excludes_none(self):
        paths = ["a.test.ts", "b.test.ts", "src/c.ts"]
        self.assertEqual(proof_detector.split_problems(ts_check("**/*.test.ts"), paths, detector_row(2, 1)), [])
        problems = proof_detector.split_problems(ts_check("**/*.test.ts"), paths, detector_row(1, 1, test=1))
        self.assertTrue(any("test" in problem for problem in problems), problems)

    def test_a_scope_exclude_moves_a_path_out_of_scope(self):
        check = ts_check("**/*.ts", exclude=["**/*.d.ts"])
        self.assertEqual(proof_detector.split_problems(check, ["src/a.ts", "types/x.d.ts"], detector_row(1, 1)), [])

    def test_a_path_under_a_fixtures_folder_may_be_excluded_as_something_else(self):
        paths = ["test/fixtures/e.ts", "src/a.ts"]
        self.assertEqual(proof_detector.split_problems(ts_check("**/*.ts"), paths, detector_row(1, 0, fixture=1)), [])

    def test_a_test_folder_file_with_a_generated_name_may_be_excluded_as_generated(self):
        paths = ["src/a.ts", "test/schema.generated.ts", "tests/api_pb2.py", "tests/types.min.js"]
        self.assertEqual(proof_detector.split_problems(ts_check("**/*"), paths, detector_row(1, 0, generated=3)), [])

    def test_a_test_folder_file_with_a_secret_name_may_be_excluded_as_sensitive(self):
        paths = ["src/a.ts", "tests/server.pem", "test/.env.local"]
        self.assertEqual(proof_detector.split_problems(ts_check("**/*"), paths, detector_row(1, 0, sensitive=2)), [])

    def test_no_hit_at_all_when_a_path_is_left_over_is_named(self):
        problems = proof_detector.split_problems(ts_check("**/*.ts"), ["src/a.ts"], detector_row(0))
        self.assertTrue(any("hit" in problem for problem in problems), problems)


if __name__ == "__main__":
    unittest.main()
