"""detect runs vulture (Python dead code) as a separate process and reports what it finds as sites.

Two catalog rules share one vulture run: py-dead-003 keeps only what vulture marks 100% confident (unreachable code,
unused arguments) and py-dead-004 keeps only unused functions, classes and methods, which vulture marks 60%.

Three groups, all through the real interface (the detect command line or detect.detect on a throwaway git repository):

- the sample repository: the real vulture, with its own output as the oracle. Skipped, and counted, when vulture is
  not on PATH (tests/toolskip.py);
- the adapter's contract with a stand-in `vulture` that prints what the real one prints (the lines are written
  next to each test, counted by hand);
- the absent, crashed and skipped cases: inconclusive with a reason, exit 2, never clean.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS, SKILL
from test_detect import DetectCase
import toolskip

import detect
import miniyaml

CATALOG = SKILL / "assets" / "catalog" / "python.yaml"
RULES = ("py-dead-003", "py-dead-004")
# Counted by hand: line 1 is an unused import (90%), 8 an unused function, 12 a function getattr reaches by a name held
# in a variable, 16 an unused argument (100%), 22 code after return (100%), 26 an unused local (60%), 30 an unused
# class, 34 a function getattr reaches by a string literal.
PRICING = textwrap.dedent("""\
    import os


    def total(prices):
        return sum(prices)


    def legacy_total(prices):
        return sum(prices)


    def on_refund(order):
        return -order


    def describe(order, verbose):
        return f"order {order}"


    def clamp(value):
        return value
        print("unreachable")


    def scale(value):
        factor = 2
        return value * 3


    class Unused:
        pass


    def on_cancel(order):
        return order
    """)
DISPATCH = textwrap.dedent("""\
    from shop import pricing


    def refund(order):
        name = "on_refund"
        return getattr(pricing, name)(order)


    def cancel(order):
        return getattr(pricing, "on_cancel")(order)
    """)
TESTS = textwrap.dedent("""\
    import unittest

    from shop import dispatch, pricing


    class PricingTest(unittest.TestCase):
        def test_total(self):
            self.assertEqual(pricing.total([1, 2]), 3)

        def test_describe(self):
            self.assertEqual(pricing.describe(7, True), "order 7")

        def test_clamp(self):
            self.assertEqual(pricing.clamp(4), 4)

        def test_scale(self):
            self.assertEqual(pricing.scale(2), 6)

        def test_refund(self):
            self.assertEqual(dispatch.refund(5), -5)

        def test_cancel(self):
            self.assertEqual(dispatch.cancel(5), 5)
    """)
SAMPLE = {"shop/__init__.py": "", "tests/__init__.py": "", "shop/pricing.py": PRICING, "shop/dispatch.py": DISPATCH,
          "tests/test_pricing.py": TESTS}
OUTPUT_LINE = re.compile(r"^(?P<file>.+):(?P<line>\d+): (?P<message>.+) \((?P<confidence>\d+)% confidence")


def shipped_checks(directory, ids=RULES):
    """A checks file holding the shipped catalog's entries with these ids (the catalog as shipped, not a copy of it)."""
    entries = {entry["id"]: entry for entry in miniyaml.loads(CATALOG.read_text(encoding="utf-8"))["entries"]}
    path = Path(directory) / "checks.yaml"
    path.write_text(miniyaml.dumps([entries[rule] for rule in ids]), encoding="utf-8")
    return path


def detect_cli(root, checks, *extra, path=None):
    env = dict(os.environ, **({"PATH": path} if path is not None else {}))
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks), *extra],
                          capture_output=True, text=True, env=env, timeout=300)


def vulture_oracle(root, *files):
    """vulture's own lines for these files, parsed as (file, line, message, confidence)."""
    done = subprocess.run([shutil.which("vulture"), "--min-confidence", "0", *files], cwd=root, capture_output=True, text=True)
    return [(m["file"], int(m["line"]), m["message"], int(m["confidence"]))
            for m in map(OUTPUT_LINE.match, done.stdout.splitlines()) if m]


def sites(result, rule):
    (check,) = [item for item in result["checks"] if item["id"] == rule]
    return {(site["file"], site["line"]) for site in check["sites"]}


@toolskip.skip_unless_on_path("vulture")
class SampleRepository(RepoCase):
    """The real vulture on a small shop package with tests, against vulture's own output."""

    def setUp(self):
        self.root = self.repo(SAMPLE)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.checks = shipped_checks(scratch.name)

    def detect(self):
        done = detect_cli(self.root, self.checks)
        self.assertTrue(done.stdout.strip(), done.stderr)
        return done, json.loads(done.stdout)

    def oracle(self, wanted):
        # vulture reads the tests too (a function only a test calls is used); the rules list the shop package's own code
        return {(file, line) for file, line, message, confidence in vulture_oracle(self.root, "shop", "tests")
                if file.startswith("shop/") and wanted(message, confidence)}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unused_functions_and_classes_are_listed_with_vultures_own_file_and_line(self):
        done, result = self.detect()
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(result["status"], "findings")
        expected = self.oracle(lambda message, _: re.match(r"unused (function|class|method) ", message))
        self.assertEqual(expected, {("shop/pricing.py", 8), ("shop/pricing.py", 12), ("shop/pricing.py", 30)})
        self.assertEqual(sites(result, "py-dead-004"), expected)
        self.assertEqual([c["hits"] for c in result["checks"] if c["id"] == "py-dead-004"], [3])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_confidence_100_rule_lists_only_what_vulture_marks_100(self):
        _, result = self.detect()
        expected = self.oracle(lambda _, confidence: confidence == 100)
        self.assertEqual(expected, {("shop/pricing.py", 16), ("shop/pricing.py", 22)})
        self.assertEqual(sites(result, "py-dead-003"), expected)
        everything = {line for file, line, _, _ in vulture_oracle(self.root, "shop", "tests") if file == "shop/pricing.py"}
        self.assertIn(1, everything)   # vulture does see the unused import (90%) and the unused local (60%) ...
        self.assertIn(26, everything)
        self.assertFalse({("shop/pricing.py", 1), ("shop/pricing.py", 26)} & (
            sites(result, "py-dead-003") | sites(result, "py-dead-004")))  # ... and neither rule lists them

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_getattr_by_a_literal_name_is_followed_and_by_a_variable_name_is_a_known_false_positive(self):
        # What vulture really does, asserted from its own output and not hidden. dispatch.cancel calls on_cancel through
        # getattr(pricing, "on_cancel"): vulture follows a string literal, so it is not reported (the must-not-match case).
        # dispatch.refund calls on_refund through a name held in a variable: vulture cannot follow that, marks it
        # unused (60%) although it is called, and detect lists it. That is the false positive the card warns about.
        found = {(file, line): message for file, line, message, _ in vulture_oracle(self.root, "shop", "tests")}
        self.assertEqual(found[("shop/pricing.py", 12)], "unused function 'on_refund'")
        self.assertNotIn(("shop/pricing.py", 34), found)
        _, result = self.detect()
        self.assertIn(("shop/pricing.py", 12), sites(result, "py-dead-004"))
        self.assertNotIn(("shop/pricing.py", 34), sites(result, "py-dead-004"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_deleting_the_dead_function_keeps_the_tests_green_and_ends_the_finding(self):
        pricing = Path(self.root, "shop", "pricing.py")
        pricing.write_text(PRICING.replace('def legacy_total(prices):\n    return sum(prices)\n\n\n', ""), encoding="utf-8")
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        tests = subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                               cwd=self.root, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(tests.returncode, 0, tests.stderr)
        self.assertNotIn("legacy_total", subprocess.run(
            [shutil.which("vulture"), "--min-confidence", "60", "shop", "tests"], cwd=self.root, capture_output=True, text=True).stdout)
        _, result = self.detect()
        self.assertEqual(sites(result, "py-dead-004"), {("shop/pricing.py", 8), ("shop/pricing.py", 26)})  # shifted up 4 lines
        self.assertEqual(sites(result, "py-dead-004"), self.oracle(lambda message, _: re.match(r"unused (function|class) ", message)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unused_code_in_a_test_file_is_counted_not_listed(self):
        extra = dict(SAMPLE, **{"tests/test_extra.py": "def helper():\n    return 1\n"})
        root = self.repo(extra)
        result = json.loads(detect_cli(root, self.checks).stdout)
        (check,) = [c for c in result["checks"] if c["id"] == "py-dead-004"]
        self.assertGreaterEqual(check["excluded"].get("test", 0), 1)
        self.assertTrue(all(site["file"].startswith("shop/") for site in check["sites"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_package_is_clean(self):
        root = self.repo({"app/__init__.py": "", "app/main.py": "def run():\n    return 1\n\n\nrun()\n"})
        done = detect_cli(root, self.checks)
        self.assertEqual((done.returncode, json.loads(done.stdout)["status"]), (0, "clean"), done.stderr)


def vulture_line(file, line, message, confidence):
    return f"{file}:{line}: {message} ({confidence}% confidence)\n"


class Adapter(DetectCase):
    """The adapter with a stand-in vulture that prints what the real one prints."""

    FLOOR_100 = {"id": "py-dead-003", "method": "vulture", "ref": "min-confidence=100"}
    FUNCTIONS = {"id": "py-dead-004", "method": "vulture", "ref": "min-confidence=60,kind=function,kind=class,kind=method"}
    FILES = {"src/a.py": "x = 1\n", "src/b.py": "x = 1\n", "tests/test_a.py": "x = 1\n", "notes.txt": "x\n"}
    REPORT = "".join([
        vulture_line("src/a.py", 3, "unused function 'f'", 60), vulture_line("src/a.py", 9, "unused class 'K'", 60),
        vulture_line("src/b.py", 4, "unused method 'm'", 60), vulture_line("src/b.py", 5, "unused import 'os'", 90),
        vulture_line("src/b.py", 6, "unused variable 'v'", 60), vulture_line("src/b.py", 7, "unused property 'p'", 60),
        vulture_line("src/b.py", 8, "unreachable code after 'return'", 100),
        vulture_line("src/a.py", 2, "unused variable 'arg'", 100),
        vulture_line("src/b.py", 10, "unsatisfiable 'if' condition", 100),
        vulture_line("tests/test_a.py", 1, "unused function 'helper'", 60),
    ])

    def run_detect(self, *rules, output=REPORT, code=3, **options):
        root = self.repo(self.FILES)
        self.shim("vulture", output, code=code, version="vulture 2.16")
        return root, detect.detect(root, self.checks(*rules), **options)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_rule_keeps_its_own_confidence_and_kinds(self):
        _, result = self.run_detect(self.FLOOR_100, self.FUNCTIONS)
        self.assertEqual(sites(result, "py-dead-003"), {("src/a.py", 2), ("src/b.py", 8), ("src/b.py", 10)})
        self.assertEqual(sites(result, "py-dead-004"), {("src/a.py", 3), ("src/a.py", 9), ("src/b.py", 4)})
        counts = {c["id"]: (c["hits"], c["excluded"]) for c in result["checks"]}
        self.assertEqual(counts, {"py-dead-003": (3, {}), "py-dead-004": (3, {"test": 1})})
        self.assertEqual(result["status"], "findings")
        self.assertEqual(result["tools"]["vulture"]["version"], "vulture 2.16")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_run_floor_is_the_lowest_floor_asked_and_every_tracked_python_file_is_passed(self):
        self.run_detect(self.FLOOR_100, self.FUNCTIONS)
        (argv,) = self.argv_log("vulture")
        self.assertEqual(argv[:2], ["--min-confidence", "60"])
        self.assertEqual(sorted(argv[2:]), ["src/a.py", "src/b.py", "tests/test_a.py"])
        for flag in ("--make-whitelist", "--exclude", "--ignore-names", "--config"):
            self.assertNotIn(flag, argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_floor_100_rule_alone_runs_vulture_at_100(self):
        self.run_detect(self.FLOOR_100)
        (argv,) = self.argv_log("vulture")
        self.assertEqual(argv[:2], ["--min-confidence", "100"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_scope_narrows_what_is_reported_not_what_vulture_reads(self):
        _, result = self.run_detect(self.FUNCTIONS, scope="src/a.py")
        self.assertEqual(sites(result, "py-dead-004"), {("src/a.py", 3), ("src/a.py", 9)})
        (argv,) = self.argv_log("vulture")
        self.assertIn("src/b.py", argv)  # a function used from outside the scope is still seen as used

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_output_and_exit_0_is_clean(self):
        _, result = self.run_detect(self.FUNCTIONS, output="", code=0)
        self.assertEqual((result["status"], result["reasons"]), ("clean", []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_vulture_cannot_parse_is_listed_as_unparsed_and_makes_the_run_inconclusive(self):
        root = self.repo(self.FILES)
        self.shim("vulture", self.REPORT, code=3, version="vulture 2.16")
        # the stand-in prints the syntax error on stderr, as vulture does
        path = self.bin / "vulture"
        path.write_text(path.read_text().replace("sys.stdout.write", 'sys.stderr.write("src/b.py:1: invalid syntax at \\"def (:\\"\\n")\nsys.stdout.write', 1))
        result = detect.detect(root, self.checks(self.FUNCTIONS))
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual([(u["tool"], u["file"], u["line"]) for u in result["unparsed"]], [("vulture", "src/b.py", 1)])
        self.assertEqual([r["kind"] for r in result["reasons"]], ["unparsed"])
        self.assertEqual(len(sites(result, "py-dead-004")), 3)  # what it could read is still listed

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_crash_is_a_failed_tool_never_a_clean_result(self):
        for code, output in ((1, ""), (2, ""), (139, ""), (3, "Traceback (most recent call last):\n"), (0, "garbage\n")):
            with self.subTest(code=code, output=output):
                _, result = self.run_detect(self.FUNCTIONS, output=output, code=code)
                self.assertEqual(result["status"], "inconclusive")
                self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("tool-failed", "vulture")])
                self.assertEqual(result["tools"]["vulture"]["status"], "failed")
                self.assertEqual(result["checks"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_vulture_that_runs_out_of_time_is_a_timeout_never_a_clean_result(self):
        root = self.repo(self.FILES)
        program = self.bin / "vulture"
        program.write_text(f"#!{sys.executable}\nimport sys, time\nif sys.argv[1:] == ['--version']:\n    print('vulture 2.16'); sys.exit(0)\ntime.sleep(30)\n")
        program.chmod(0o755)
        result = detect.detect(root, self.checks(self.FUNCTIONS), timeout=1)
        self.assertEqual((result["status"], [r["kind"] for r in result["reasons"]], result["checks"]), ("inconclusive", ["timeout"], []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_python_file_is_clean_without_running_vulture(self):
        root = self.repo({"notes.txt": "x\n"})
        self.shim("vulture", self.REPORT, code=3)
        result = detect.detect(root, self.checks(self.FUNCTIONS))
        self.assertEqual((result["status"], [c["hits"] for c in result["checks"]]), ("clean", [0]))
        self.assertFalse((self.bin / "vulture.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_skip_at_the_users_request_never_runs_vulture(self):
        root = self.repo(self.FILES)
        self.shim("vulture", self.REPORT, code=3)
        result = detect.detect(root, self.checks(self.FUNCTIONS), skip_tools=("vulture",))
        self.assertEqual((result["status"], [r["kind"] for r in result["reasons"]]), ("inconclusive", ["skipped-by-request"]))
        self.assertFalse((self.bin / "vulture.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_too_many_files_for_one_command_is_inconclusive(self):
        files = {f"pkg/m{n:05d}_{'x' * 60}.py": "x = 1\n" for n in range(2600)}
        root = self.repo(files)
        self.shim("vulture", "", code=0)
        result = detect.detect(root, self.checks(self.FUNCTIONS))
        self.assertEqual([r["kind"] for r in result["reasons"]], ["tool-failed"])
        self.assertFalse((self.bin / "vulture.argv").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_rules_read_the_same_report_as_the_hand_written_ones_and_carry_the_caution_to_the_card(self):
        root = self.repo(self.FILES)
        self.shim("vulture", self.REPORT, code=3, version="vulture 2.16")
        result = detect.detect(root, detect.load_checks([str(shipped_checks(self.scratch))]))
        self.assertEqual(sites(result, "py-dead-003"), {("src/a.py", 2), ("src/b.py", 8), ("src/b.py", 10)})
        self.assertEqual(sites(result, "py-dead-004"), {("src/a.py", 3), ("src/a.py", 9), ("src/b.py", 4)})
        self.assertEqual({c["id"]: c["hits"] for c in result["checks"]}, {"py-dead-003": 3, "py-dead-004": 3})  # sites are capped at 3
        (check,) = [c for c in result["checks"] if c["id"] == "py-dead-004"]
        statements = " ".join(check["keep_when"] + check["drop_when"]).lower()  # what the proposal card shows, as written
        for words in ("60% confidence", "called by name", "framework", "decorator", "check each one by hand before removing"):
            self.assertIn(words, statements)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_syntax_warning_on_stderr_is_not_a_file_vulture_could_not_parse(self):
        root = self.repo(self.FILES)
        self.shim("vulture", self.REPORT, code=3, version="vulture 2.16")
        path = self.bin / "vulture"
        warning = 'src/a.py:2: SyntaxWarning: "\\d" is an invalid escape sequence\n  x = "\\d"\n'
        path.write_text(path.read_text().replace("sys.stdout.write", f"sys.stderr.write({warning!r})\nsys.stdout.write", 1))
        result = detect.detect(root, self.checks(self.FUNCTIONS))
        self.assertEqual((result["status"], result["unparsed"], result["reasons"]), ("findings", [], []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ref_detect_cannot_read_is_refused_when_the_checks_load(self):
        for ref in ("min-confidence=101", "min-confidence=60,kind=thing", "kind=function", "min-confidence=x", "60"):
            with self.subTest(ref=ref), self.assertRaises(SystemExit):
                self.checks({"id": "py-dead-009", "method": "vulture", "ref": ref})


class AbsentAndCrashed(RepoCase):
    """The command line: exit 2 with a reason in each of these, never 0."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.checks = shipped_checks(self.scratch)
        self.root = self.repo({"src/a.py": "def unused():\n    return 1\n"})
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        os.symlink(shutil.which("git"), self.bin / "git")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_vulture_missing_from_path_exits_2_and_says_so(self):
        done = detect_cli(self.root, self.checks, path=str(self.bin))
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual((result["status"], [(r["kind"], r["tool"]) for r in result["reasons"]]),
                         ("inconclusive", [("tool-missing", "vulture")]))
        self.assertEqual(sorted(result["reasons"][0]["checks"]), list(RULES))
        self.assertIn("vulture is not installed", result["reasons"][0]["message"])
        self.assertIn("pip install vulture", result["reasons"][0]["message"])
        self.assertEqual(result["checks"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_vulture_that_crashes_exits_2_with_its_message(self):
        program = self.bin / "vulture"
        program.write_text(f"#!{sys.executable}\nimport sys\n"
                           "if sys.argv[1:] == ['--version']:\n    print('vulture 2.16'); sys.exit(0)\n"
                           "sys.stderr.write('Error: Could not read file x.py\\n'); sys.exit(1)\n")
        program.chmod(0o755)
        done = detect_cli(self.root, self.checks, path=str(self.bin))
        result = json.loads(done.stdout)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([(r["kind"], r["tool"]) for r in result["reasons"]], [("tool-failed", "vulture")])
        self.assertIn("Could not read file", result["reasons"][0]["message"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_skip_tool_vulture_exits_2_as_skipped_by_request(self):
        done = detect_cli(self.root, self.checks, "--skip-tool", "vulture", path=str(self.bin))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual([r["kind"] for r in json.loads(done.stdout)["reasons"]], ["skipped-by-request"])


class VerifyIgnoresTheRepositorysVultureSettings(unittest.TestCase):
    """`catalog.py verify python` is run from inside the repository being cleaned; its [tool.vulture] must not reach the fixtures."""

    NAMES = ("total", "first", "stop", "legacy_total", "Unused")

    def verify(self, directory, path=None):
        env = dict(os.environ, **({"PATH": path} if path is not None else {}))
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "catalog.py"), "verify", "python"],
                              cwd=directory, capture_output=True, text=True, env=env, timeout=300)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("vulture")
    def test_a_repository_that_ignores_the_fixture_names_does_not_fail_the_entries(self):
        with tempfile.TemporaryDirectory() as repo:
            names = ", ".join(f'"{name}"' for name in self.NAMES)
            Path(repo, "pyproject.toml").write_text(f"[tool.vulture]\nignore_names = [{names}]\n", encoding="utf-8")
            done = self.verify(repo)
        lines = {line.split(":")[0].split()[-1]: line.split()[0] for line in done.stdout.splitlines() if line.startswith(("ok", "fail"))}
        self.assertEqual((lines["py-dead-003"], lines["py-dead-004"]), ("ok", "ok"), done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_vulture_is_run_from_a_directory_that_is_not_the_callers(self):
        with tempfile.TemporaryDirectory() as scratch, tempfile.TemporaryDirectory() as repo:
            bin_dir = Path(scratch)
            log = bin_dir / "cwd.log"
            script = bin_dir / "vulture"
            script.write_text(f"#!{sys.executable}\nimport os\nopen({str(log)!r}, 'w').write(os.getcwd() + '\\n' + str(os.path.exists('pyproject.toml')))\n")
            script.chmod(0o755)
            Path(repo, "pyproject.toml").write_text("[tool.vulture]\n", encoding="utf-8")
            self.verify(repo, path=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
            ran_in, has_config = log.read_text().split("\n")
            self.assertNotEqual(os.path.realpath(ran_in), os.path.realpath(repo))
            self.assertEqual(has_config, "False")


class NoAutomaticFix(RepoCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_fix_planner_refuses_both_rules_and_writes_no_plan(self):
        root = self.repo({"src/a.py": "def unused():\n    return 1\n"})
        subprocess.run(["git", "-C", root, "-c", "user.email=a@b.c", "-c", "user.name=n", "commit", "-qm", "x"], check=True)
        with tempfile.TemporaryDirectory() as scratch:
            for rule in RULES:
                with self.subTest(rule):
                    plan = Path(scratch) / f"{rule}.json"
                    done = subprocess.run(
                        [sys.executable, "-B", str(SCRIPTS / "fixplan.py"), root, "--rule", rule, "--allow-unrecorded",
                         "--checks", str(CATALOG), "--json", str(plan)], capture_output=True, text=True, timeout=120)
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn("no automatic fix", done.stderr)
                    self.assertFalse(plan.exists())


if __name__ == "__main__":
    unittest.main()
