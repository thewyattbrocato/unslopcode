"""run_suite.py --shards: the suite split by test module into parallel child runs, with the result of a serial run.

Each test writes a small test directory, runs tests/run_suite.py on it as a command, and compares the exit code and
the printed summary with an oracle that is not the runner: plain `unittest` discovery for the counts, the
planted failures and skips for the outcome, and the text the runner printed before sharding existed for the serial
output. The real `parse_unittest` of scripts/record_testing.py reads the summaries, as the recorder does.
"""
from __future__ import annotations

import importlib.util
import os
import re
import shlex
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT

RUNNER = ROOT / "tests" / "run_suite.py"
TESTS = ROOT / "tests"


def load_recorder():
    spec = importlib.util.spec_from_file_location("record_testing_under_test", ROOT / "scripts" / "record_testing.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


RECORDER = load_recorder()


def module(*tests, extra=""):
    """Source of a test module whose tests are given as name=body pairs."""
    body = "".join(f"    def test_{name}(self):\n{textwrap.indent(code, '        ')}\n" for name, code in tests)
    return f"import os\nimport tempfile\nimport unittest\n\nimport toolskip\n{extra}\n\nclass Sample(unittest.TestCase):\n{body}"


OK = "self.assertTrue(True)"
SAMPLE = {
    "test_alpha.py": module(("one", OK), ("two", OK), ("three", OK)),
    "test_bravo.py": module(("one", OK), ("two", OK)),
    "test_charlie.py": module(("one", OK), ("needs_ruff", "self.skipTest(toolskip.reason('ruff'))")),
    "test_delta.py": module(("fine", OK), ("breaks", "print('NOISE-FROM-THE-FAILING-TEST')\nself.fail('the sum is wrong')")),
    "test_echo.py": module(("fine", OK), ("raises", "raise RuntimeError('planted error')")),
    "test_foxtrot.py": module(("one", OK), ("two", OK), ("three", OK), ("four", OK)),
    "test_golf.py": module(("fine", OK), ("offline", "self.skipTest('needs a network')")),
}
PASSING = {name: text for name, text in SAMPLE.items() if name not in ("test_delta.py", "test_echo.py")}
CLEAN_ENV = {key: value for key, value in os.environ.items() if key not in ("REQUIRE_TOOLS", "SUITE_SHARDS")}


# What the runner printed on SAMPLE before sharding existed (recorded from that runner), with the folder and the time masked.
# Python 3.11 and newer mark the failing part of a line with ~~~^^^ lines; the comparison drops those.
GOLDEN = """.....s.F..E.....s
======================================================================
ERROR: test_raises (test_echo.Sample.test_raises)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "<dir>/test_echo.py", line 12, in test_raises
    raise RuntimeError('planted error')
RuntimeError: planted error

======================================================================
FAIL: test_breaks (test_delta.Sample.test_breaks)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "<dir>/test_delta.py", line 13, in test_breaks
    self.fail('the sum is wrong')
AssertionError: the sum is wrong

----------------------------------------------------------------------
Ran 17 tests in S.SSSs

FAILED (failures=1, errors=1, skipped=2)
"""


class Sample(unittest.TestCase):
    def folder(self, files=None):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        for name, text in (SAMPLE if files is None else files).items():
            (folder / name).write_text(text)
        return folder

    def run_runner(self, folder, *args, **env):
        merged = dict(CLEAN_ENV, **env)
        return subprocess.run([sys.executable, "-B", str(RUNNER), *args, str(folder)], capture_output=True, text=True, env=merged)

    def discovered(self, folder, pattern="test*.py"):
        """The number of tests plain unittest finds: the oracle for every total."""
        done = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(folder), "-p", pattern],
                              capture_output=True, text=True, env=dict(CLEAN_ENV, PYTHONPATH=str(TESTS)))
        return int(re.search(r"^Ran (\d+) tests?", done.stderr, re.MULTILINE).group(1))

    def masked(self, text, folder):
        text = re.sub(r"(?m)^ +[~^]+\n", "", text.replace(str(folder.resolve()), "<dir>").replace(str(folder), "<dir>"))
        text = re.sub(r"in \d+\.\d{3}s", "in S.SSSs", text)
        return re.sub(r"\((\w+(?:\.\w+)*?)\.test_\w+\)", r"(\1)", text)  # Python 3.10 prints (module.Class), later versions (module.Class.test)


class Totals(Sample):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_and_three_shards_give_the_totals_of_plain_discovery_and_the_same_exit_code(self):
        folder = self.folder()
        oracle = self.discovered(folder)
        self.assertEqual(oracle, 17)
        serial, sharded = self.run_runner(folder, "--shards", "1"), self.run_runner(folder, "--shards", "3")
        self.assertEqual((serial.returncode, sharded.returncode), (1, 1), sharded.stderr)
        parsed = [RECORDER.parse_unittest(done.stderr + done.stdout) for done in (serial, sharded)]
        self.assertEqual(parsed[0], parsed[1])
        self.assertEqual(parsed[1], {"ran": oracle, "skipped": 2, "failures": 1, "errors": 1})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_passing_directory_gives_the_same_ok_line_and_the_same_incomplete_line(self):
        folder = self.folder(PASSING)
        serial, sharded = self.run_runner(folder), self.run_runner(folder, "--shards", "3")
        self.assertEqual((serial.returncode, sharded.returncode), (0, 0), sharded.stderr)
        self.assertRegex(sharded.stderr, r"(?m)^OK \(skipped=2\)$")
        incomplete = lambda done: [line for line in done.stderr.splitlines() if line.startswith("INCOMPLETE")]
        self.assertEqual(incomplete(sharded), incomplete(serial))
        self.assertEqual(len(incomplete(sharded)), 1)
        self.assertIn("INCOMPLETE: 1 test was skipped because ruff is not installed", sharded.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_missing_tools_make_exit_three_when_required_and_a_failure_still_beats_it(self):
        required = self.run_runner(self.folder(PASSING), "--shards", "3", "--require-tools")
        self.assertEqual(required.returncode, 3, required.stderr)
        self.assertIn("REQUIRE_TOOLS is set, so this run fails", required.stderr)
        failing = self.run_runner(self.folder(), "--shards", "3", "--require-tools")
        self.assertEqual(failing.returncode, 1, failing.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_failing_test_is_printed_with_its_traceback_and_its_output(self):
        done = self.run_runner(self.folder(), "--shards", "3")
        self.assertRegex(done.stderr, r"(?m)^FAIL: test_breaks \(test_delta\.Sample(\.test_breaks)?\)$")
        self.assertRegex(done.stderr, r"(?m)^ERROR: test_raises \(test_echo\.Sample(\.test_raises)?\)$")
        self.assertIn("AssertionError: the sum is wrong", done.stderr)
        self.assertIn("RuntimeError: planted error", done.stderr)
        self.assertIn("NOISE-FROM-THE-FAILING-TEST", done.stderr + done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_pattern_option_works_with_shards(self):
        folder = self.folder()
        for pattern in ("test_[abf]*.py", "test_d*.py", "test_nothing_*.py"):
            with self.subTest(pattern):
                sharded = self.run_runner(folder, "-p", pattern, "--shards", "3")
                if pattern == "test_nothing_*.py":
                    self.assertEqual(sharded.returncode, 2)
                    self.assertIn("no tests found", sharded.stderr)
                    continue
                self.assertEqual(RECORDER.parse_unittest(sharded.stderr)["ran"], self.discovered(folder, pattern))


class Interface(Sample):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_environment_turns_sharding_on_and_the_flag_wins_over_it(self):
        folder = self.folder(PASSING)
        by_env = self.run_runner(folder, SUITE_SHARDS="3")
        self.assertRegex(by_env.stderr, r"parallel shards")
        flag_wins = self.run_runner(folder, "--shards", "1", SUITE_SHARDS="3")
        self.assertNotIn("parallel shards", flag_wins.stderr)
        flag_up = self.run_runner(folder, "--shards=2", SUITE_SHARDS="1")
        self.assertIn("in up to 2 parallel shards", flag_up.stderr)
        for value in ("", "1"):
            self.assertNotIn("parallel shards", self.run_runner(folder, SUITE_SHARDS=value).stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_shard_count_that_is_not_a_whole_number_of_one_or_more_is_an_error(self):
        folder = self.folder(PASSING)
        for args, env in ((["--shards", "0"], {}), (["--shards", "x"], {}), (["--shards"], {}), ([], {"SUITE_SHARDS": "-2"}),
                          ([], {"SUITE_SHARDS": "two"})):
            with self.subTest(args=args, env=env):
                done = self.run_runner(folder, *args, **env)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("shards", done.stderr)
                self.assertNotIn("Ran ", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_failing_module_gets_the_exact_serial_command_and_it_reproduces_the_failure(self):
        folder = self.folder()
        done = self.run_runner(folder, "--shards", "3")
        lines = [line for line in done.stderr.splitlines() if "tests/run_suite.py -p " in line]
        self.assertEqual(sorted(line.split()[3] for line in lines), ["test_delta.py", "test_echo.py"], lines)
        for line in lines:
            with self.subTest(line):
                words = shlex.split(line.strip())
                self.assertEqual(words[:2], ["python3", "tests/run_suite.py"])
                again = subprocess.run([sys.executable, "-B", str(RUNNER), *words[2:]], capture_output=True, text=True, env=CLEAN_ENV)
                self.assertEqual(again.returncode, 1, again.stderr)
                self.assertRegex(again.stderr, r"(?m)^Ran 2 tests in ")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failing_subtest_and_a_failing_setup_class_get_the_serial_command_of_their_own_module(self):
        files = {
            "test_fine.py": module(("one", OK), ("two", OK)),
            "test_loop.py": "import unittest\n\n\nclass Loop(unittest.TestCase):\n    def test_each(self):\n"
                            "        for i in range(2):\n            with self.subTest(i=i):\n                self.assertEqual(i, 5)\n",
            "test_setup.py": "import unittest\n\n\nclass Setup(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
                             "        raise RuntimeError('planted setup error')\n\n    def test_never(self):\n        pass\n",
        }
        folder = self.folder(files)
        done = self.run_runner(folder, "--shards", "3")
        self.assertEqual(done.returncode, 1, done.stderr)
        lines = [line for line in done.stderr.splitlines() if "tests/run_suite.py -p " in line]
        self.assertEqual(sorted(line.split()[3] for line in lines), ["test_loop.py", "test_setup.py"], lines)
        for line in lines:
            with self.subTest(line):
                words = shlex.split(line.strip())
                again = subprocess.run([sys.executable, "-B", str(RUNNER), *words[2:]], capture_output=True, text=True, env=CLEAN_ENV)
                self.assertEqual(again.returncode, 1, again.stderr)
                self.assertIn("planted setup error" if "test_setup.py" in line else "0 != 5", again.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_shard_and_no_option_print_what_the_runner_printed_before_sharding_existed(self):
        folder = self.folder()
        for args, env in (([], {}), (["--shards", "1"], {}), ([], {"SUITE_SHARDS": "1"}), (["--shards", "1"], {"SUITE_SHARDS": "4"})):
            with self.subTest(args=args, env=env):
                done = self.run_runner(folder, *args, **env)
                self.assertEqual(self.masked(done.stderr, folder), self.masked(GOLDEN, folder))
                self.assertEqual(done.stdout, "NOISE-FROM-THE-FAILING-TEST\n")


class Isolation(Sample):
    FIXED = "FIXED = os.path.join(tempfile.gettempdir(), 'shared-name.txt')"
    WRITES = (("writes_a_fixed_name", textwrap.dedent("""\
        record = os.path.join(os.environ['RECORD_DIR'], type(self).__module__ + '.txt')
        with open(record, 'w') as handle:
            handle.write('\\n'.join([tempfile.gettempdir(), os.environ.get('PYTHONDONTWRITEBYTECODE', ''), str(os.getcwd())]))
        self.assertFalse(os.path.exists(FIXED))
        with open(FIXED, 'w') as handle:
            handle.write('x')""")),)

    def writers(self):
        return {f"test_writer{n}.py": module(*self.WRITES, extra=self.FIXED) for n in (1, 2, 3)}

    def run_with_records(self, folder, *args):
        records = tempfile.TemporaryDirectory()
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(records.cleanup)
        self.addCleanup(outer.cleanup)
        done = self.run_runner(folder, *args, RECORD_DIR=records.name, TMPDIR=outer.name)
        return done, {path.stem: path.read_text().split("\n") for path in Path(records.name).glob("*.txt")}, outer.name

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_that_writes_a_fixed_name_passes_because_each_child_has_its_own_temporary_folder(self):
        folder = self.folder(self.writers())
        serial, _, _ = self.run_with_records(folder)
        self.assertEqual(serial.returncode, 1, "the control: in one process the second module finds the first one's file")
        sharded, seen, outer = self.run_with_records(folder, "--shards", "3")
        self.assertEqual(sharded.returncode, 0, sharded.stderr)
        self.assertEqual(sorted(seen), ["test_writer1", "test_writer2", "test_writer3"])
        folders = {values[0] for values in seen.values()}
        self.assertEqual(len(folders), 3, seen)
        self.assertNotIn(os.path.realpath(outer), {os.path.realpath(path) for path in folders})
        self.assertTrue(all(values[1] == "1" for values in seen.values()), seen)
        fewer, seen_again, _ = self.run_with_records(folder, "--shards", "2")
        self.assertEqual(fewer.returncode, 0, fewer.stderr)
        self.assertEqual(len({values[0] for values in seen_again.values()}), 3, "a folder per module, not per worker")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_temporary_folders_are_removed_afterwards_and_the_working_directory_is_kept(self):
        folder = self.folder(self.writers())
        sharded, seen, outer = self.run_with_records(folder, "--shards", "3")
        self.assertEqual(sharded.returncode, 0, sharded.stderr)
        self.assertEqual(os.listdir(outer), [], "every child folder is gone")
        self.assertEqual({values[2] for values in seen.values()}, {os.getcwd()})


class Children(Sample):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_child_killed_by_a_signal_counts_as_a_failure_and_names_its_modules(self):
        files = dict(PASSING, **{"test_killed.py": module(("dies", "import signal\nos.kill(os.getpid(), signal.SIGKILL)"))})
        folder = self.folder(files)
        done = self.run_runner(folder, "--shards", "3")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertRegex(done.stderr, r"killed by signal 9")
        self.assertRegex(done.stderr, r"(?m)^FAILED \(.*errors=1")
        self.assertIn("tests/run_suite.py -p test_killed.py", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_child_that_exits_early_shows_its_exit_code_and_what_it_printed(self):
        files = dict(PASSING, **{"test_quits.py": module(("quits", "print('LAST-WORDS', flush=True)\nos._exit(7)"))})
        done = self.run_runner(self.folder(files), "--shards", "3")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("exit code 7", done.stderr)
        self.assertIn("LAST-WORDS", done.stderr + done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_child_that_exits_with_status_zero_but_sent_no_report_is_still_a_failure(self):
        files = dict(PASSING, **{"test_leaves.py": module(("leaves", "os._exit(0)"))})
        done = self.run_runner(self.folder(files), "--shards", "3")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("exited with exit code 0 and sent no report", done.stderr)
        self.assertIn("tests/run_suite.py -p test_leaves.py", done.stderr)

    def flaky_folder(self, first, later, extra_files=None):
        """A module whose first import (the runner's discovery) defines `first` tests and every later import (a child) `later`."""
        counter = tempfile.TemporaryDirectory()
        self.addCleanup(counter.cleanup)
        extra = textwrap.dedent(f"""\
            MARK = {os.path.join(counter.name, 'seen')!r}
            FIRST = not os.path.exists(MARK)
            open(MARK, 'a').close()
            """)
        body = tuple((f"n{n}", OK) for n in range(max(first, later)))
        source = module(*body[:1], extra=extra)
        for n in range(1, max(first, later)):
            shown = "FIRST" if first > later else "not FIRST"
            source += f"\n    if {shown}:\n        def test_n{n}(self):\n            pass\n"
        return self.folder(dict(PASSING, **{"test_flaky.py": source}, **(extra_files or {})))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_total_that_differs_from_the_discovery_count_is_exit_two_with_a_plain_message(self):
        done = self.run_runner(self.flaky_folder(2, 1), "--shards", "3")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("shards ran 14 tests but discovery found 15", done.stderr)
        self.assertNotRegex(done.stderr, r"(?m)^(OK|FAILED)")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_that_loses_tests_is_refused_next_to_an_unrelated_failing_module(self):
        done = self.run_runner(self.flaky_folder(2, 1, {"test_echo.py": SAMPLE["test_echo.py"]}), "--shards", "3")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertRegex(done.stderr, r"shards ran \d+ tests but discovery found \d+")
        self.assertNotRegex(done.stderr, r"(?m)^(OK|FAILED)")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_class_that_skips_in_setup_class_passes_with_the_totals_and_exit_code_of_the_serial_run(self):
        skipping = ("import unittest\n\n\nclass Gated(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
                    "        raise unittest.SkipTest('needs make')\n\n    def test_one(self):\n        pass\n\n"
                    "    def test_two(self):\n        pass\n")
        folder = self.folder(dict(PASSING, **{"test_gated.py": skipping}))
        serial, sharded = self.run_runner(folder), self.run_runner(folder, "--shards", "3")
        self.assertEqual((serial.returncode, sharded.returncode), (0, 0), sharded.stderr)
        parsed = [RECORDER.parse_unittest(done.stderr) for done in (serial, sharded)]
        self.assertEqual(parsed[0], parsed[1])
        self.assertEqual(parsed[1], {"ran": 13, "skipped": 3, "failures": 0, "errors": 0})
        self.assertEqual(self.discovered(folder), 13)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_total_that_is_too_big_is_refused_as_well(self):
        done = self.run_runner(self.flaky_folder(1, 2), "--shards", "3")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("shards ran 15 tests but discovery found 14", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_that_cannot_be_imported_is_one_error_in_both_runs(self):
        folder = self.folder(dict(PASSING, **{"test_broken.py": "import a_module_that_does_not_exist\n"}))
        serial, sharded = self.run_runner(folder), self.run_runner(folder, "--shards", "3")
        self.assertEqual((serial.returncode, sharded.returncode), (1, 1), sharded.stderr)
        expected = {"ran": 14, "skipped": 2, "failures": 0, "errors": 1}
        self.assertEqual([RECORDER.parse_unittest(done.stderr) for done in (serial, sharded)], [expected, expected])
        self.assertIn("Failed to import test module: test_broken", sharded.stderr)


class Schedule(Sample):
    """One child per module, at most N at once, heaviest first, each with a folder of its own."""

    SIZES = {"test_m1.py": 6, "test_m2.py": 5, "test_m3.py": 4, "test_m4.py": 3, "test_m5.py": 2, "test_m6.py": 2}
    LOG = "import os\nLOG = os.environ.get('SCHEDULE_LOG', os.devnull)\n\ndef note(text):\n    with open(LOG, 'a') as handle:\n        handle.write(text + '\\n')\n"

    def sized(self, pause=1.2, sizes=None):
        """Modules that log when they start and end; the first test of each waits `pause` seconds."""
        files = {}
        for name, size in (sizes or self.SIZES).items():
            tests = [("t0", f"import time\nnote('+' + __name__)\nself.addCleanup(note, '-' + __name__)\ntime.sleep({pause})")]
            tests += [(f"t{n}", OK) for n in range(1, size)]
            files[name] = module(*tests, extra=self.LOG)
        return files

    def run_logged(self, folder, *args, **env):
        log = tempfile.NamedTemporaryFile("w+", suffix=".log", delete=False)
        log.close()
        self.addCleanup(os.unlink, log.name)
        done = self.run_runner(folder, *args, SCHEDULE_LOG=log.name, **env)
        return done, [line for line in Path(log.name).read_text().split() if line]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_at_most_n_modules_run_at_once_and_n_really_do_run_at_once(self):
        done, events = self.run_logged(self.folder(self.sized(pause=0.6)), "--shards", "2")
        self.assertEqual(done.returncode, 0, done.stderr)
        running, peak = 0, 0
        for event in events:
            running += 1 if event.startswith("+") else -1
            peak = max(peak, running)
        self.assertEqual(sorted(event[1:] for event in events if event[0] == "+"), sorted(Path(name).stem for name in self.SIZES))
        self.assertEqual(peak, 2, events)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_heaviest_modules_start_first(self):
        done, events = self.run_logged(self.folder(self.sized()), "--shards", "2")
        self.assertEqual(done.returncode, 0, done.stderr)
        starts = [event[1:] for event in events if event[0] == "+"]
        self.assertEqual(set(starts[:2]), {"test_m1", "test_m2"}, events)
        self.assertEqual(set(starts[2:4]), {"test_m3", "test_m4"}, events)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_cost_file_next_to_the_tests_overrides_the_test_count(self):
        folder = self.folder(self.sized())
        (folder / "suite_costs.json").write_text('{"test_m6": 90, "test_m5": 80, "test_nowhere": 500}')
        done, events = self.run_logged(folder, "--shards", "2")
        self.assertEqual(done.returncode, 0, done.stderr)
        starts = [event[1:] for event in events if event[0] == "+"]
        self.assertEqual(set(starts[:2]), {"test_m6", "test_m5"}, events)
        self.assertEqual(RECORDER.parse_unittest(done.stderr)["ran"], sum(self.SIZES.values()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_cost_file_that_cannot_be_read_is_ignored(self):
        folder = self.folder(self.sized(pause=0))
        for text in ("not json", "[1, 2]", '{"test_m1": "slow"}'):
            with self.subTest(text):
                (folder / "suite_costs.json").write_text(text)
                done = self.run_runner(folder, "--shards", "2")
                self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_more_shards_than_modules_still_runs_each_module_once_and_totals_right(self):
        folder = self.folder(self.sized(pause=0))
        done = self.run_runner(folder, "--shards", "9")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("in up to 6 parallel shards", done.stderr)
        self.assertEqual(len(re.findall(r"(?m)^\[\d+/6\] test_m\d: ran \d+ tests? in ", done.stderr)), 6, done.stderr)
        self.assertEqual(RECORDER.parse_unittest(done.stderr)["ran"], self.discovered(folder))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_variable_that_asked_for_shards_is_not_passed_to_the_tests(self):
        seen = module(("env", "open(os.environ['RECORD_FILE'], 'a').write(os.environ.get('SUITE_SHARDS', 'unset') + '\\n')"))
        folder = self.folder(dict(PASSING, **{"test_sees.py": seen}))
        record = tempfile.NamedTemporaryFile("w", delete=False)
        record.close()
        self.addCleanup(os.unlink, record.name)
        done = self.run_runner(folder, SUITE_SHARDS="3", RECORD_FILE=record.name)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(Path(record.name).read_text().split(), ["unset"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_module_that_runs_past_the_time_limit_is_ended_and_is_a_failure(self):
        files = dict(PASSING, **{"test_hangs.py": module(("hangs", "import time\ntime.sleep(60)"))})
        done = self.run_runner(self.folder(files), "--shards", "3", SUITE_SHARD_TIMEOUT="3")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("test_hangs: its child process did not finish", done.stderr)
        self.assertIn("without finishing and was ended", done.stderr)
        self.assertIn("tests/run_suite.py -p test_hangs.py", done.stderr)
        self.assertRegex(done.stderr, r"Ran 13 tests")


class MakeTarget(Sample):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_test_passes_the_environment_variable_through_unchanged(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        (root / "skill").mkdir()
        (root / "skill" / "SKILL.md").write_text("---\nname: skill\n---\n")
        (root / "tests").mkdir()
        (root / "Makefile").write_text((ROOT / "Makefile").read_text())
        for name in ("run_suite.py", "toolskip.py", "suite_shards.py"):
            (root / "tests" / name).write_text((TESTS / name).read_text())
        for name, text in PASSING.items():
            (root / "tests" / name).write_text(text)
        env = {key: value for key, value in CLEAN_ENV.items() if key not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        plain = subprocess.run(["make", "test"], cwd=root, capture_output=True, text=True, env=env)
        sharded = subprocess.run(["make", "test"], cwd=root, capture_output=True, text=True, env=dict(env, SUITE_SHARDS="2"))
        self.assertEqual((plain.returncode, sharded.returncode), (0, 0), sharded.stderr)
        self.assertNotIn("parallel shards", plain.stderr)
        self.assertRegex(sharded.stderr, r"parallel shards")
        self.assertEqual(RECORDER.parse_unittest(plain.stderr), RECORDER.parse_unittest(sharded.stderr))


if __name__ == "__main__":
    unittest.main()
