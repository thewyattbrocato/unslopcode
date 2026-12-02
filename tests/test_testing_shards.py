"""The testing record says when the unit tests ran in parallel shards, and says nothing when they did not.

record_testing.py records a "shards" field only when the output of the unit-test run says the runner really split into parallel
shards (a pattern that matches one module runs in process, whatever SUITE_SHARDS says), and the field is the number the output
states; gen_testing.py shows that field in plain words and leaves the page byte for byte as it was when the field is absent. Each test runs
the real script (as a command, or a function it exposes) on a small tree or on a copy of the recorded results, and compares with
an oracle that is not the script: the committed page, the sample's own test count, the text the test put in.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT

SCRIPTS = ROOT / "scripts"
WORDS = "run in {n} parallel shards, separate temporary folders"
CLEAN_ENV = {key: value for key, value in os.environ.items() if key not in ("SUITE_SHARDS", "REQUIRE_TOOLS", "MAKEFLAGS", "MFLAGS", "MAKELEVEL")}


def load_recorder():
    spec = importlib.util.spec_from_file_location("record_testing_shards", SCRIPTS / "record_testing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RECORDER = load_recorder()
TEST_MODULE = "import unittest\n\nclass T(unittest.TestCase):\n{body}"


def sample_tests(count_per_module=(3, 2, 4, 1)):
    return {f"test_m{n}.py": TEST_MODULE.format(body="".join(f"    def test_{k}(self):\n        pass\n" for k in range(size)))
            for n, size in enumerate(count_per_module)}


class Scratch(unittest.TestCase):
    def scratch(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return Path(folder.name)


class WhatTheRecorderWrites(Scratch):
    def tree(self):
        root = self.scratch()
        (root / "tests").mkdir()
        for name, text in sample_tests().items():
            (root / "tests" / name).write_text(text)
        return root

    def run_tests(self, root, *args, **env):
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "record_testing.py"), "run-tests", "--root", str(root), *args],
                              capture_output=True, text=True, env=dict(CLEAN_ENV, **env))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_unit_test_run_records_the_shard_count_when_it_is_above_one(self):
        root = self.tree()
        serial, sharded = self.run_tests(root), self.run_tests(root, SUITE_SHARDS="3")
        self.assertNotIn("shards", serial)
        self.assertEqual(sharded["shards"], 3)
        self.assertEqual(sharded["tests"], serial["tests"])
        self.assertEqual(sharded["tests"]["ran"], 10, "3 + 2 + 4 + 1 tests written into the sample")
        self.assertEqual(sharded["exit_code"], 0)

    def test_the_recorded_count_is_the_number_of_shards_the_run_used_not_the_number_asked_for(self):
        record = self.run_tests(self.tree(), SUITE_SHARDS="10")
        self.assertEqual(record["shards"], 4, "four modules were written into the sample, so four shards ran")
        self.assertEqual(record["tests"]["ran"], 10)

    def test_a_pattern_that_matches_one_module_runs_in_process_and_records_no_shards_field(self):
        root = self.tree()
        record = self.run_tests(root, "--pattern", "test_m0.py", SUITE_SHARDS="4")
        self.assertNotIn("shards", record)
        self.assertEqual(record["tests"]["ran"], 3, "the three tests written into test_m0.py")
        self.assertEqual(record["exit_code"], 0)

    def test_one_shard_and_a_value_that_is_not_a_count_record_no_shards_field(self):
        root = self.tree()
        for value in ("1", ""):
            with self.subTest(value):
                self.assertNotIn("shards", self.run_tests(root, SUITE_SHARDS=value))

    def test_a_make_check_record_carries_the_count_too(self):
        root = self.scratch()
        (root / "Makefile").write_text(
            "check:\n\t@if [ -n \"$$SUITE_SHARDS\" ]; then echo \"sharded run: 6 modules in up to $$SUITE_SHARDS parallel shards, one child per module\" >&2; fi;"
            " echo 'Ran 5 tests in 0.1s' >&2; echo OK >&2; echo 'selfcheck: ok'\n")
        unsharded = {key: value for key, value in RECORDER.env_with(os.environ["PATH"]).items() if key != "SUITE_SHARDS"}
        plain = RECORDER.make_check(root, unsharded, "a label")
        env = dict(unsharded, SUITE_SHARDS="3")
        sharded = RECORDER.make_check(root, env, "a label")
        self.assertNotIn("shards", plain)
        self.assertEqual(sharded["shards"], 3)
        self.assertEqual({key: value for key, value in sharded.items() if key not in ("shards", "seconds")},
                         {key: value for key, value in plain.items() if key != "seconds"})
        self.assertEqual(plain["tests"]["ran"], 5)

    def test_the_planted_change_runs_are_not_sharded_and_do_not_claim_to_be(self):
        root = self.scratch()
        (root / "lib.py").write_text("A = 1\n")
        (root / "tests").mkdir()
        seen = root.parent / (root.name + "-seen.txt")
        self.addCleanup(lambda: seen.unlink() if seen.exists() else None)
        (root / "tests" / "test_lib.py").write_text(
            f"import os\nimport sys\nimport unittest\n\nsys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))\nimport lib\n\n\n"
            f"class T(unittest.TestCase):\n    def test_a(self):\n        open({str(seen)!r}, 'a').write(os.environ.get('SUITE_SHARDS', 'unset') + '\\n')\n"
            f"        self.assertEqual(lib.A, 1)\n")
        mutants = root.parent / (root.name + "-mutants.json")
        self.addCleanup(lambda: mutants.unlink() if mutants.exists() else None)
        mutants.write_text(json.dumps([{"id": "m1", "file": "lib.py", "old": "A = 1", "new": "A = 2", "description": "a changes",
                                        "tests": ["test_lib"]}]))
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "record_testing.py"), "mutation", "--root", str(root), "--mutants",
                               str(mutants), "--jobs", "1"], capture_output=True, text=True, env=dict(CLEAN_ENV, SUITE_SHARDS="4"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["mutants"][0]["outcome"], "killed")
        self.assertEqual(set(seen.read_text().split()), {"unset"}, "no run of the mutation record got SUITE_SHARDS")


class WhatThePageSays(Scratch):
    def page(self, results, *args):
        root = self.scratch()
        shutil.copytree(ROOT / "docs" / "results", root / "docs" / "results")
        (root / "docs" / "results" / "results.json").write_text(json.dumps(results))
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "gen_testing.py"), "--root", str(root), "--stdout", *args],
                              capture_output=True, text=True)

    def raw(self):
        return json.loads((ROOT / "docs" / "results" / "results.json").read_text())

    def recorded(self):
        """The committed record made independent of how it was recorded: no shard counts, and a sample floor run."""
        results = self.raw()
        for entry in results["make_check"].values():
            if isinstance(entry, dict):
                entry.pop("shards", None)
        results["floor"] = {"status": "run", "version": "3.9.6", "source": "a test sample", "runs": [
            {"label": "validator", "command": "python3.10 scripts/validate_skill.py the-skill", "exit_code": 0, "seconds": 1.0},
            {"label": "unit tests", "command": "python3.9 -m unittest discover -s tests", "exit_code": 0, "seconds": 2.0,
             "tests": {"ran": 5, "skipped": 0, "failures": 0, "errors": 0}},
            {"label": "self-check", "command": "python3.10 the-skill/scripts/selfcheck.py", "exit_code": 0, "seconds": 1.0}]}
        return results

    def committed(self):
        """The page of the record above: the base the sharded variants are compared with."""
        return self.page(self.recorded()).stdout

    def test_the_committed_page_is_the_page_of_the_committed_record_and_a_record_without_the_field_has_no_sharded_sentence(self):
        done = self.page(self.raw())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, (ROOT / "docs" / "TESTING.md").read_text())
        plain = self.page(self.recorded())
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("parallel shards", plain.stdout)

    def test_a_sharded_make_check_run_says_so_in_plain_words_and_nothing_else_changes(self):
        results = self.recorded()
        results["make_check"]["with_tools"]["shards"] = 10
        done = self.page(results)
        self.assertEqual(done.returncode, 0, done.stderr)
        command = results["make_check"]["with_tools"]["command"]
        row = f"| analysis tools on PATH | `{command}` | passed |"
        self.assertEqual(self.committed().count(row), 1)
        expected = self.committed().replace(row, f"| analysis tools on PATH | `{command}` | passed ({WORDS.format(n=10)}) |")
        self.assertEqual(done.stdout, expected)

    def test_a_run_that_was_not_split_makes_a_page_with_no_sharded_sentence(self):
        root = self.scratch()
        (root / "tests").mkdir()
        for name, text in sample_tests().items():
            (root / "tests" / name).write_text(text)
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "record_testing.py"), "run-tests", "--root", str(root), "--pattern",
                               "test_m1.py"], capture_output=True, text=True, env=dict(CLEAN_ENV, SUITE_SHARDS="4"))
        self.assertEqual(done.returncode, 0, done.stderr)
        record = json.loads(done.stdout)
        results = self.recorded()
        results["floor"]["version"] = "3.10.4"
        unit = next(run for run in results["floor"]["runs"] if run["label"] == "unit tests")
        unit.update({key: record[key] for key in ("exit_code", "seconds", "tests")})
        page = self.page(results)
        self.assertEqual(page.returncode, 0, page.stderr)
        self.assertNotIn("parallel shards", page.stdout)

    def test_a_sharded_floor_run_says_so_too(self):
        results = self.recorded()
        results["floor"]["version"] = "3.10.4"  # the committed record is of another version, and the page then shows no floor table
        unit = next(run for run in results["floor"]["runs"] if run["label"] == "unit tests")
        baseline = self.page(results)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        unit["shards"] = 4
        done = self.page(results)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.count("parallel shards"), 1)
        self.assertIn(f"| unit tests | `python3.9 -m unittest discover -s tests` | passed ({WORDS.format(n=4)}) |", done.stdout)
        self.assertEqual(done.stdout.replace(f" ({WORDS.format(n=4)})", ""), baseline.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_planted_change_run_again_after_the_record_is_said_to_have_been_run_alone(self):
        results = self.recorded()
        results["mutation"].pop("rerun", None)
        plain = self.page(results)
        self.assertNotIn("run alone", plain.stdout)
        results["mutation"]["rerun"] = [{"id": "M98", "outcome": "killed", "killed_by": "test_testing_page"}]
        again = self.page(results)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("planted change M98 was repaired", again.stdout)
        self.assertIn("run alone with the same command: killed by test_testing_page.", again.stdout)
        self.assertEqual(again.stdout.count("run alone"), 1)

    def test_a_shard_count_that_is_not_a_whole_number_above_one_is_refused(self):
        for bad in (1, 0, -3, "10", 2.5, True, None):
            with self.subTest(bad):
                results = self.recorded()
                results["make_check"]["with_tools"]["shards"] = bad
                done = self.page(results)
                self.assertEqual(done.returncode, 2, done.stdout[:200])
                self.assertIn("shards", done.stderr)
                self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
