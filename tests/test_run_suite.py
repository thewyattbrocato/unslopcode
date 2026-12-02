"""run_suite.py: a test run that skipped checks because a tool is missing says so, and can be made to fail.

Each test writes a small test directory, runs the runner on it as a command, and reads its exit code and
output. The runner is how `make test` runs the suite, so this is what stops a green run without ruff,
ast-grep or eslint from passing for a run that checked the catalog.
"""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from helpers import ROOT

RUNNER = ROOT / "tests" / "run_suite.py"
SKIP_HELPER = ROOT / "tests" / "toolskip.py"


def missing(*tools):
    """Source of a skip for these missing tools, written the way a test in this suite writes it."""
    return f"self.skipTest(toolskip.reason({', '.join(repr(tool) for tool in tools)}))"


class RunSuite(unittest.TestCase):
    def start_dir(self, **tests):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        folder = Path(scratch.name)
        body = "".join(f"    def test_{name}(self):\n{textwrap.indent(code, '        ')}\n" for name, code in tests.items())
        (folder / "test_sample.py").write_text("import unittest\n\nimport toolskip\n\nclass Sample(unittest.TestCase):\n" + body)
        return folder

    def run_runner(self, folder, *args, require=None):
        env = {key: value for key, value in os.environ.items() if key != "REQUIRE_TOOLS"}
        if require is not None:
            env["REQUIRE_TOOLS"] = require
        return subprocess.run([sys.executable, "-B", str(RUNNER), *args, str(folder)], capture_output=True, text=True, env=env)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_passing_tests_exit_zero_and_print_no_warning(self):
        done = self.run_runner(self.start_dir(a="self.assertTrue(True)"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Ran 1 test", done.stderr)
        self.assertNotIn("INCOMPLETE", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failing_test_exits_one(self):
        done = self.run_runner(self.start_dir(a="self.fail('no')"))
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("INCOMPLETE", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_tests_skipped_for_a_missing_tool_are_counted_and_named_loudly(self):
        folder = self.start_dir(
            a=missing("ruff"),
            b=missing("ruff"),
            c=missing("ast-grep"),
            d="self.skipTest('needs a network')",
            e="self.assertTrue(True)",
        )
        done = self.run_runner(folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INCOMPLETE: 3 tests were skipped because ast-grep, ruff are not installed", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_skip_names_every_tool_it_lacks_and_each_tool_is_counted_once_per_test(self):
        folder = self.start_dir(a=missing("ast-grep", "eslint", "knip"), b=missing("knip"))
        done = self.run_runner(folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INCOMPLETE: 2 tests were skipped because ast-grep, eslint, knip are not installed", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_of_any_name_counts_and_prose_that_only_says_not_installed_does_not(self):
        folder = self.start_dir(
            a=missing("some-new-checker"),
            b="self.skipTest('ruff is not installed')",
            c="self.skipTest('ast-grep is not on PATH; real-tool runs skipped')",
        )
        done = self.run_runner(folder)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INCOMPLETE: 1 test was skipped because some-new-checker is not installed", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_skip_for_another_reason_is_not_a_missing_tool(self):
        done = self.run_runner(self.start_dir(a="self.skipTest('needs a network')"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("INCOMPLETE", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_require_tools_turns_the_warning_into_a_failure_by_flag_or_environment(self):
        folder = self.start_dir(a=missing("ruff"))
        for label, done in (("flag", self.run_runner(folder, "--require-tools")), ("environment", self.run_runner(folder, require="1"))):
            with self.subTest(label):
                self.assertEqual(done.returncode, 3, done.stderr)
                self.assertIn("INCOMPLETE: 1 test was skipped because ruff is not installed", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_or_zero_environment_value_does_not_require_tools(self):
        folder = self.start_dir(a=missing("ruff"))
        for value in ("0", ""):
            with self.subTest(repr(value)):
                done = self.run_runner(folder, require=value)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("INCOMPLETE", done.stderr)
                self.assertNotIn("REQUIRE_TOOLS is set", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_require_tools_does_not_fail_a_run_that_skipped_nothing(self):
        done = self.run_runner(self.start_dir(a="self.assertTrue(True)"), "--require-tools")
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_real_failure_beats_the_missing_tool_code(self):
        folder = self.start_dir(a=missing("ruff"), b="self.fail('no')")
        self.assertEqual(self.run_runner(folder, "--require-tools").returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_start_directory_with_no_tests_is_an_error_not_a_pass(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        done = self.run_runner(scratch.name)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no tests", done.stderr.lower())


class WithoutTheTools(unittest.TestCase):
    """The real catalog tests, run by the runner with a PATH that has no ruff, ast-grep or eslint."""

    def run_catalog_tests(self, pattern="test_catalog.py", **env):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        base = {key: value for key, value in os.environ.items() if key != "REQUIRE_TOOLS"}
        base.update(PATH=empty.name, **env)
        return subprocess.run([sys.executable, "-B", str(RUNNER), "-p", pattern, str(ROOT / "tests")],
                              capture_output=True, text=True, env=base)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_by_default_the_run_passes_and_says_the_catalog_fixtures_never_ran(self):
        done = self.run_catalog_tests()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stderr, r"INCOMPLETE: \d+ tests were skipped because ast-grep, ruff are not installed")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_require_tools_the_same_run_fails(self):
        done = self.run_catalog_tests(REQUIRE_TOOLS="1")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertIn("REQUIRE_TOOLS is set, so this run fails", done.stderr)


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_typescript_fixture_checks_cannot_pass_without_their_tools_when_they_are_required(self):
        done = self.run_catalog_tests("test_catalog_typescript.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stderr, r"INCOMPLETE: \d+ tests? (?:was|were) skipped because ast-grep, eslint, knip, node are not installed")
        done = self.run_catalog_tests("test_catalog_typescript.py", REQUIRE_TOOLS="1")
        self.assertEqual(done.returncode, 3, done.stderr)


class MakeTest(unittest.TestCase):
    """`make test` is wired to the runner, and REQUIRE_TOOLS on the make command line reaches it."""

    def project(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        (root / "skill").mkdir()
        (root / "skill" / "SKILL.md").write_text("---\nname: skill\n---\n")
        (root / "tests").mkdir()
        (root / "Makefile").write_text((ROOT / "Makefile").read_text())
        (root / "tests" / "run_suite.py").write_text(RUNNER.read_text())
        (root / "tests" / "toolskip.py").write_text(SKIP_HELPER.read_text())
        (root / "tests" / "test_x.py").write_text(
            "import unittest\n\nimport toolskip\n\nclass T(unittest.TestCase):\n    def test_x(self):\n"
            "        self.skipTest(toolskip.reason('ruff'))\n")
        return root

    def make_test(self, root, *args):
        env = {key: value for key, value in os.environ.items() if key not in ("REQUIRE_TOOLS", "MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        return subprocess.run(["make", "test", *args], cwd=root, capture_output=True, text=True, env=env)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_test_warns_by_default_and_fails_with_require_tools(self):
        root = self.project()
        done = self.make_test(root)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("INCOMPLETE: 1 test was skipped because ruff is not installed", done.stderr)
        done = self.make_test(root, "REQUIRE_TOOLS=1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("REQUIRE_TOOLS is set", done.stderr)


if __name__ == "__main__":
    unittest.main()
