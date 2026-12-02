"""The default check does not run the slow mutant runs, `make mutants` does, and every harness keeps a cheap control.

Every test runs a real interface: the unittest loader in a child process with the switch off and on, `make -n`
for the three targets, and the control helper against small files of its own. The oracles are numbers and words
written here (one control per harness; the switch is the name RUN_MUTANTS; the targets name what they run).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import mutantgate
from helpers import ROOT

TESTS = Path(__file__).resolve().parent
LIST_CHILD = (
    "import json, sys, unittest, pathlib\\n"
    "out = {}\\n"
    "for path in sorted(pathlib.Path('.').glob('test_*mutants*.py')):\\n"
    "    suite = unittest.defaultTestLoader.loadTestsFromName(path.stem)\\n"
    "    def walk(s):\\n"
    "        for t in s:\\n"
    "            yield from walk(t) if isinstance(t, unittest.TestSuite) else [t]\\n"
    "    out[path.stem] = [[t.id().rsplit('.', 1)[1], bool(getattr(getattr(t, t._testMethodName), '__unittest_skip__', False))] for t in walk(suite)]\\n"
    "print(json.dumps(out))\\n"
)


def harness_tests(switch):
    env = {k: v for k, v in os.environ.items() if k != "RUN_MUTANTS"}
    if switch is not None:
        env["RUN_MUTANTS"] = switch
    done = subprocess.run([sys.executable, "-B", "-c", LIST_CHILD.replace("\\n", "\n")], cwd=TESTS, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


class DefaultRun(unittest.TestCase):
    def test_there_are_nineteen_harnesses_and_each_runs_exactly_one_control_by_default(self):
        found = harness_tests(None)
        self.assertEqual(len(found), 19, sorted(found))
        for module, tests in found.items():
            with self.subTest(module):
                running = [name for name, skipped in tests if not skipped]
                self.assertEqual(len(running), 1, running)
                self.assertTrue(running[0].startswith("test_control_"), running)
                self.assertGreaterEqual(len(tests), 2, "the slow tests must still exist, only skipped")

    def test_the_switch_turns_the_slow_tests_on_and_zero_or_empty_leaves_it_off(self):
        for switch, slow_runs in (("1", True), ("yes", True), ("0", False), ("", False)):
            with self.subTest(switch):
                for module, tests in harness_tests(switch).items():
                    running = [name for name, skipped in tests if not skipped]
                    self.assertEqual(len(running) > 1, slow_runs, (module, running))


class TheControl(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.file = Path(scratch.name) / "target.py"
        self.file.write_text("LIMIT = 3\n", encoding="utf-8")

    def reads_limit(self):
        return self.file.read_text(encoding="utf-8") == "LIMIT = 3\n"

    def test_a_working_harness_passes_its_control_and_the_file_is_put_back(self):
        mutantgate.control(self, self.file, "LIMIT = 3", "LIMIT = 4", self.reads_limit)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "LIMIT = 3\n")

    def test_a_runner_that_always_says_pass_fails_the_control(self):
        with self.assertRaisesRegex(AssertionError, "survived"):
            mutantgate.control(self, self.file, "LIMIT = 3", "LIMIT = 4", lambda: True)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "LIMIT = 3\n")

    def test_a_runner_that_always_says_fail_fails_the_control(self):
        with self.assertRaisesRegex(AssertionError, "before any edit"):
            mutantgate.control(self, self.file, "LIMIT = 3", "LIMIT = 4", lambda: False)

    def test_an_edit_that_no_longer_applies_fails_the_control(self):
        with self.assertRaisesRegex(AssertionError, "exactly one place"):
            mutantgate.control(self, self.file, "LIMIT = 9", "LIMIT = 4", self.reads_limit)


@unittest.skipUnless(shutil.which("make"), "make is not installed")
class MakeTargets(unittest.TestCase):
    def dry_run(self, target):
        done = subprocess.run(["make", "--no-print-directory", "-n", target], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line for line in done.stdout.splitlines() if not line.startswith("make[")]

    def test_check_runs_the_unit_tests_without_the_switch_and_the_slow_target_sets_it(self):
        check = self.dry_run("check")
        self.assertTrue(any("tests/run_suite.py" in line for line in check), check)
        self.assertFalse(any("RUN_MUTANTS" in line or "mutants" in line for line in check), check)
        self.assertEqual(self.dry_run("mutants"), ["RUN_MUTANTS=1 python3 tests/run_suite.py -p 'test_*mutants*.py'"])

    def test_check_full_runs_everything_check_runs_and_then_the_slow_target(self):
        full = self.dry_run("check-full")
        self.assertEqual(full[:-1], self.dry_run("check"))
        self.assertEqual(full[-1:], self.dry_run("mutants"))

    def test_a_bare_make_still_runs_the_default_check(self):
        done = subprocess.run(["make", "--no-print-directory", "-n"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual([line for line in done.stdout.splitlines() if not line.startswith("make[")], self.dry_run("check"))

    def test_the_help_names_the_three_targets_and_what_each_runs(self):
        done = subprocess.run(["make", "help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        for word in ("make check ", "make mutants", "make check-full", "REQUIRE_TOOLS=1"):
            self.assertIn(word, done.stdout)

    def test_the_slow_target_really_runs_the_slow_tests_of_a_harness(self):
        # `make mutants` is one command; run its command's pattern on a one-harness scratch folder with the switch on.
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        for name in ("run_suite.py", "toolskip.py", "mutantgate.py"):
            shutil.copyfile(TESTS / name, folder / name)
        (folder / "test_toy_mutants.py").write_text(
            "import unittest, mutantgate\n"
            "class T(unittest.TestCase):\n"
            "    def test_control_x(self):\n        pass\n"
            "    @mutantgate.full_only\n    def test_slow(self):\n        pass\n"
            "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
        for switch, expected in (("1", "Ran 2 tests"), ("0", "Ran 2 tests")):
            env = {**os.environ, "RUN_MUTANTS": switch}
            done = subprocess.run([sys.executable, "-B", str(folder / "run_suite.py"), "-p", "test_*mutants*.py", str(folder)],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(expected, done.stderr)
            self.assertEqual("skipped=1" in done.stderr, switch == "0", done.stderr)


if __name__ == "__main__":
    unittest.main()
