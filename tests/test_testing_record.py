"""scripts/record_testing.py runs the real commands and records the results; these tests run its pieces.

The mutation engine is tried on a small project built here, whose mutants have known outcomes: one a test
catches, one no test can catch (an equivalent change), one only the whole suite catches, and two patterns
that cannot be applied. The unit test parser is tried on a suite built to pass, skip, fail and error.
"""
from __future__ import annotations

import hashlib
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
from unittest import mock

from helpers import ROOT, SKILL

RECORDER = ROOT / "scripts" / "record_testing.py"


def record(*args):
    return subprocess.run([sys.executable, "-B", str(RECORDER), *args], capture_output=True, text=True)


FILES = {
    "skillx/SKILL.md": "---\nname: skillx\n---\n",
    "skillx/scripts/x.py": "LIMIT = 3\n\n\ndef clip(items):\n    return items[:LIMIT]\n\n\ndef same(value):\n    return value + 0\n\n\n"
                           "def other():\n    return 7\n\n\nTWICE = 1\nTWICE2 = 1\n",
    "tests/test_x.py": textwrap.dedent('''
        import sys, unittest
        sys.path.insert(0, "skillx/scripts")
        import x

        class T(unittest.TestCase):
            def test_clip(self):
                self.assertEqual(x.clip([1, 2, 3, 4]), [1, 2, 3])

            def test_same(self):
                self.assertEqual(x.same(2), 2)
        '''),
    "scripts/gen_testing.py": textwrap.dedent('''
        import argparse, pathlib, sys
        parser = argparse.ArgumentParser()
        parser.add_argument("--root")
        parser.add_argument("--check", action="store_true")
        root = pathlib.Path(parser.parse_args().root)
        page = "limit line: " + (root / "skillx" / "scripts" / "x.py").read_text().splitlines()[0] + "\\n"
        target = root / "docs" / "TESTING.md"
        if parser.parse_args().check:
            sys.exit(0 if target.read_text() == page else 1)
        target.write_text(page)
        '''),
    "docs/TESTING.md": "limit line: LIMIT = 3\n",
    "tests/test_page.py": textwrap.dedent('''
        import subprocess, sys, unittest

        class T(unittest.TestCase):
            def test_the_page_is_what_the_generator_prints(self):
                done = subprocess.run([sys.executable, "scripts/gen_testing.py", "--root", ".", "--check"])
                self.assertEqual(done.returncode, 0)
        '''),
    "tests/test_other.py": textwrap.dedent('''
        import sys, unittest
        sys.path.insert(0, "skillx/scripts")
        import x

        class T(unittest.TestCase):
            def test_other(self):
                self.assertEqual(x.other(), 7)
        '''),
}

MUTANTS = [
    {"id": "K1", "file": "{skill}/scripts/x.py", "old": "LIMIT = 3", "new": "LIMIT = 5",
     "description": "the limit grows", "tests": ["test_x"]},
    {"id": "E1", "file": "{skill}/scripts/x.py", "old": "return value + 0", "new": "return value - 0",
     "description": "an equivalent change", "tests": ["test_x"]},
    {"id": "W1", "file": "{skill}/scripts/x.py", "old": "return 7", "new": "return 8",
     "description": "only the other module sees it", "tests": ["test_x"]},
    {"id": "N1", "file": "{skill}/scripts/x.py", "old": "no such text", "new": "x",
     "description": "a pattern that matches nothing", "tests": ["test_x"]},
    {"id": "N2", "file": "{skill}/scripts/x.py", "old": "= 1\n", "new": "= 2\n",
     "description": "a pattern that matches twice", "tests": ["test_x"]},
]


def build(root, files=FILES):
    for name, text in files.items():
        path = Path(root) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def digest(root):
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(root).rglob("*")) if path.is_file() and "__pycache__" not in path.parts
    }


class Scratch(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "project"
        self.root.mkdir()
        build(self.root)
        self.mutants = Path(scratch.name) / "mutants.json"
        self.mutants.write_text(json.dumps(MUTANTS), encoding="utf-8")

    def mutate(self, *extra, root=None):
        return record("mutation", "--root", str(root or self.root), "--mutants", str(self.mutants), *extra)


class Mutation(Scratch):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_killed_survived_and_not_applied_are_told_apart(self):
        done = self.mutate()
        report = json.loads(done.stdout)
        outcome = {mutant["id"]: mutant for mutant in report["mutants"]}
        self.assertEqual(outcome["K1"]["outcome"], "killed")
        self.assertEqual(outcome["K1"]["killed_by"], "test_x")
        self.assertEqual(outcome["E1"]["outcome"], "survived")
        self.assertEqual(outcome["W1"]["outcome"], "survived")  # test_x cannot see it; the suite is not asked
        self.assertEqual(outcome["N1"]["outcome"], "not-applied")
        self.assertEqual(outcome["N2"]["outcome"], "not-applied")
        self.assertTrue(report["baseline_ok"])
        self.assertEqual(done.returncode, 1)  # something could not be applied: the run says so

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_whole_suite_is_run_for_survivors_when_asked(self):
        report = json.loads(self.mutate("--full-suite-on-survivors").stdout)
        outcome = {mutant["id"]: mutant for mutant in report["mutants"]}
        self.assertEqual(outcome["W1"]["outcome"], "killed")
        self.assertEqual(outcome["W1"]["killed_by"], "test_other")
        self.assertEqual(outcome["E1"]["outcome"], "survived")  # nothing can catch it
        self.assertTrue(report["full_suite_on_survivors"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_names_the_skill_by_placeholder_and_keeps_the_description(self):
        report = json.loads(self.mutate().stdout)
        first = report["mutants"][0]
        self.assertEqual(first["file"], "<skill>/scripts/x.py")
        self.assertEqual(first["description"], "the limit grows")
        self.assertNotIn("skillx", self.mutate().stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_original_tree_is_not_touched(self):
        before = digest(self.root)
        self.mutate("--full-suite-on-survivors")
        self.assertEqual(digest(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_failing_baseline_refuses_to_run_instead_of_counting_false_kills(self):
        (self.root / "tests" / "test_x.py").write_text(
            FILES["tests/test_x.py"] + "\n    def test_broken(self):\n        self.fail('red before any change')\n",
            encoding="utf-8")
        done = self.mutate()
        self.assertEqual(done.returncode, 2)
        self.assertIn("baseline", done.stderr)
        self.assertEqual(done.stdout, "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_naming_a_missing_test_module_refuses(self):
        bad = [dict(MUTANTS[0], tests=["test_absent"])]
        self.mutants.write_text(json.dumps(bad), encoding="utf-8")
        done = self.mutate()
        self.assertEqual(done.returncode, 2)
        self.assertIn("test_absent", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_duplicate_mutant_ids_are_refused(self):
        self.mutants.write_text(json.dumps([MUTANTS[0], MUTANTS[0]]), encoding="utf-8")
        done = self.mutate()
        self.assertEqual(done.returncode, 2)
        self.assertIn("K1", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_all_applied_run_exits_zero(self):
        self.mutants.write_text(json.dumps(MUTANTS[:2]), encoding="utf-8")
        self.assertEqual(self.mutate().returncode, 0)


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_file_outside_the_copy_is_refused_and_nothing_outside_is_written(self):
        victim = Path(self.root).parent / "victim.txt"
        victim.write_text("SECRET-ORIGINAL-CONTENT", encoding="utf-8")
        for target in ("../victim.txt", str(victim), "{skill}/../../victim.txt"):
            with self.subTest(target):
                bad = [dict(MUTANTS[0], file=target, old="SECRET", new="TAMPERED")]
                self.mutants.write_text(json.dumps(bad), encoding="utf-8")
                done = self.mutate()
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("outside", done.stderr)
                self.assertEqual(victim.read_text(encoding="utf-8"), "SECRET-ORIGINAL-CONTENT")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_kill_needs_the_confirming_second_run(self):
        counter = Path(self.root).parent / "runs-so-far"
        (self.root / "tests" / "test_flaky.py").write_text(textwrap.dedent(f'''
            import os, unittest

            COUNTER = {str(counter)!r}

            class T(unittest.TestCase):
                def test_fails_on_the_second_run_only(self):
                    runs = int(open(COUNTER).read()) + 1 if os.path.exists(COUNTER) else 1
                    open(COUNTER, "w").write(str(runs))
                    self.assertNotEqual(runs, 2, "a failure that does not repeat")
            '''), encoding="utf-8")
        flaky = [dict(MUTANTS[0], id="F1", tests=["test_flaky"], description="no test can fail twice")]
        self.mutants.write_text(json.dumps(flaky), encoding="utf-8")
        # run 1 is the baseline, run 2 the planted copy (red), run 3 the confirming run (green)
        done = self.mutate("--jobs", "1")
        self.assertEqual(json.loads(done.stdout)["mutants"][0]["outcome"], "survived", done.stderr)
        self.assertEqual(counter.read_text(encoding="utf-8"), "3")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_that_asks_for_the_page_to_be_regenerated_is_not_killed_by_drift_alone(self):
        change = dict(MUTANTS[0], tests=["test_page"])
        mutants = [dict(change, id="D1", description="the limit grows; the page is left as it was"),
                   dict(change, id="D2", description="the limit grows; the page is regenerated", regenerate=True)]
        self.mutants.write_text(json.dumps(mutants), encoding="utf-8")
        outcome = {m["id"]: m["outcome"] for m in json.loads(self.mutate().stdout)["mutants"]}
        self.assertEqual(outcome, {"D1": "killed", "D2": "survived"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_job_gives_the_same_report_as_several(self):
        self.mutants.write_text(json.dumps(MUTANTS[:2]), encoding="utf-8")
        one = json.loads(self.mutate("--jobs", "1").stdout)
        many = json.loads(self.mutate("--jobs", "3").stdout)
        self.assertEqual(one["mutants"], many["mutants"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutants_file_of_the_wrong_shape_is_refused_not_a_traceback(self):
        for text in ('{"id": "K1"}', '["K1"]', "not json"):
            with self.subTest(text):
                self.mutants.write_text(text, encoding="utf-8")
                done = self.mutate()
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_target_that_is_not_text_is_not_applied_not_a_traceback(self):
        (self.root / "skillx" / "scripts" / "blob.py").write_bytes(b"\xff\xfe\x00binary")
        blob = [dict(MUTANTS[0], file="{skill}/scripts/blob.py")]
        self.mutants.write_text(json.dumps(blob), encoding="utf-8")
        done = self.mutate()
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(json.loads(done.stdout)["mutants"][0]["outcome"], "not-applied")


class BadMutantInput(Scratch):
    def refused(self, mutants, *extra):
        self.mutants.write_text(json.dumps(mutants), encoding="utf-8")
        done = self.mutate(*extra)
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("record_testing:", done.stderr)
        return done.stderr

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_that_changes_nothing_is_refused(self):
        self.assertIn("changes nothing", self.refused([dict(MUTANTS[0], new=MUTANTS[0]["old"])]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_id_that_is_not_text_is_refused(self):
        self.assertIn("id must be text", self.refused([dict(MUTANTS[0], id=["K1"])]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_mutant_with_no_test_module_is_refused_and_not_reported_as_a_survivor(self):
        self.assertIn("names no test module", self.refused([dict(MUTANTS[0], tests=[])]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_zero_jobs_is_refused_in_either_place_it_can_be_given(self):
        self.mutants.write_text(json.dumps(MUTANTS[:1]), encoding="utf-8")
        # given before no command at all, it is refused before anything is run (this root is not a git checkout, which
        # would be the other reason to stop)
        for done in (record("--jobs", "0", "--root", str(self.root)), self.mutate("--jobs", "0"), self.mutate("--jobs", "-2")):
            self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
            self.assertIn("--jobs must be 1 or more", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dangling_link_or_a_link_loop_in_the_tree_is_left_out_of_the_copy(self):
        self.mutants.write_text(json.dumps(MUTANTS[:1]), encoding="utf-8")
        os.symlink("nowhere-at-all", self.root / "dangling")
        os.symlink("loop", self.root / "loop")
        done = self.mutate()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["mutants"][0]["outcome"], "killed")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "a superuser can read any file")
    def test_a_file_that_cannot_be_copied_is_refused_not_a_traceback(self):
        self.mutants.write_text(json.dumps(MUTANTS[:1]), encoding="utf-8")
        secret = self.root / "unreadable.txt"
        secret.write_text("x", encoding="utf-8")
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o644)
        done = self.mutate()
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("cannot copy the tree", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class RunTests(Scratch):
    def run_tests(self, root):
        done = record("run-tests", "--root", str(root))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_come_from_the_unittest_summary(self):
        (self.root / "tests" / "test_mix.py").write_text(textwrap.dedent('''
            import unittest

            class T(unittest.TestCase):
                def test_pass(self):
                    pass

                @unittest.skip("not now")
                def test_skip(self):
                    pass

                def test_fail(self):
                    self.fail("red")

                def test_fail_again(self):
                    self.fail("red again")

                def test_error(self):
                    raise RuntimeError("boom")
            '''), encoding="utf-8")
        result = self.run_tests(self.root)
        self.assertNotEqual(result["exit_code"], 0)
        # 2 in test_x, 1 in test_other, 1 in test_page, 5 in test_mix: two failures, one error, one skip
        self.assertEqual(result["tests"], {"ran": 9, "skipped": 1, "failures": 2, "errors": 1})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_green_suite_reports_exit_zero_and_no_failures(self):
        result = self.run_tests(self.root)
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["tests"], {"ran": 4, "skipped": 0, "failures": 0, "errors": 0})
        self.assertGreaterEqual(result["seconds"], 0)

    def skip_for_a_missing_tool(self):
        (self.root / "tests" / "test_tool.py").write_text(
            "import unittest\n\nimport toolskip\n\nclass T(unittest.TestCase):\n    def test_t(self):\n"
            "        self.skipTest(toolskip.reason('ruff'))\n", encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_run_that_skipped_for_a_missing_tool_is_a_pass_only_when_tools_were_not_required(self):
        self.skip_for_a_missing_tool()
        lenient = self.run_tests(self.root)
        self.assertEqual((lenient["exit_code"], lenient["tests"]["skipped"]), (0, 1))
        strict = json.loads(record("run-tests", "--root", str(self.root), "--require-tools").stdout)
        self.assertEqual((strict["exit_code"], strict["tests"]["skipped"]), (3, 1))
        self.assertIn("--require-tools", strict["command"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_required_run_with_nothing_skipped_passes(self):
        done = json.loads(record("run-tests", "--root", str(self.root), "--require-tools").stdout)
        self.assertEqual((done["exit_code"], done["tests"]["skipped"]), (0, 0))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_require_tools_variable_in_the_callers_environment_does_not_make_a_run_strict(self):
        self.skip_for_a_missing_tool()
        os.environ["REQUIRE_TOOLS"] = "1"
        self.addCleanup(os.environ.pop, "REQUIRE_TOOLS", None)
        self.assertEqual(self.run_tests(self.root)["exit_code"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_interpreter_that_does_not_exist_is_reported_not_crashed(self):
        done = record("run-tests", "--root", str(self.root), "--python", str(self.root / "no-python"))
        self.assertEqual(done.returncode, 0, done.stderr)
        result = json.loads(done.stdout)
        self.assertEqual(result["status"], "not run")
        self.assertIn("no-python", result["reason"])


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_root_is_refused_not_a_traceback(self):
        done = record("run-tests", "--root", str(self.root / "absent"))
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("Traceback", done.stderr)


class Environment(unittest.TestCase):
    """The runs 'without tools' must lose the analysis tools and nothing else."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.bin = self.dir / "shared-bin"
        self.bin.mkdir()
        for name in ("ruff", "eslint", "keepme"):
            (self.bin / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (self.bin / name).chmod(0o755)
        self.tools = self.dir / "tools"
        self.tools.mkdir()
        (self.tools / "ast-grep").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (self.tools / "ast-grep").chmod(0o755)

    def show_path(self, probe, *extra):
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}/usr/bin{os.pathsep}/bin")
        done = subprocess.run([sys.executable, "-B", str(RECORDER), "show-path", *extra, "--probe", *probe],
                              capture_output=True, text=True, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["found"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_that_holds_a_tool_next_to_other_programs_keeps_the_other_programs(self):
        found = self.show_path(["ruff", "eslint", "keepme", "ls"])
        self.assertIsNone(found["ruff"])
        self.assertIsNone(found["eslint"])
        self.assertEqual(found["keepme"], os.path.realpath(self.bin / "keepme"))
        self.assertIsNotNone(found["ls"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_program_found_first_stays_the_one_found_first(self):
        second = self.dir / "second-bin"
        second.mkdir()
        for folder in (self.bin, second):
            (folder / "pick").write_text("#!/bin/sh\n", encoding="utf-8")
            (folder / "pick").chmod(0o755)
        env = dict(os.environ, PATH=f"{self.bin}{os.pathsep}{second}{os.pathsep}/usr/bin{os.pathsep}/bin")
        done = subprocess.run([sys.executable, "-B", str(RECORDER), "show-path", "--probe", "pick"],
                              capture_output=True, text=True, env=env)
        self.assertEqual(json.loads(done.stdout)["found"]["pick"], os.path.realpath(self.bin / "pick"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tools_directory_is_put_in_front_for_the_run_that_needs_the_tools(self):
        (self.tools / "keepme").write_text("#!/bin/sh\n", encoding="utf-8")
        (self.tools / "keepme").chmod(0o755)
        found = self.show_path(["ast-grep", "ruff", "keepme"], "--tools-dir", str(self.tools))
        self.assertEqual(found["ast-grep"], os.path.realpath(self.tools / "ast-grep"))
        self.assertEqual(found["keepme"], os.path.realpath(self.tools / "keepme"))  # in front of the same name elsewhere
        self.assertIsNone(found["ruff"])


class DirtyTree(unittest.TestCase):
    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], cwd=self.root,
                              capture_output=True, text=True, check=True)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        build(self.root)
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_modified_or_untracked_file_stops_the_recording_before_anything_runs(self):
        for change in (lambda: (self.root / "skillx" / "scripts" / "x.py").write_text("LIMIT = 4\n", encoding="utf-8"),
                       lambda: (self.root / "new.txt").write_text("x", encoding="utf-8")):
            with self.subTest():
                change()
                done = record("--root", str(self.root), "--no-page")
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                self.assertIn("uncommitted", done.stderr)
                self.assertFalse((self.root / "docs" / "results" / "results.json").exists())
                self.git("checkout", "-q", "--", ".")
                self.git("clean", "-fdq")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tree_that_is_not_a_git_checkout_is_refused_too(self):
        with tempfile.TemporaryDirectory() as bare:
            done = record("--root", bare, "--no-page")
            self.assertEqual(done.returncode, 2)
            self.assertIn("git", done.stderr)


class CatalogCounts(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counts_match_a_line_count_of_the_catalog_files(self):
        done = record("catalog-counts", "--root", str(ROOT))
        self.assertEqual(done.returncode, 0, done.stderr)
        counts = json.loads(done.stdout)
        entries = pairs = 0
        for path in sorted((SKILL / "assets" / "catalog").glob("*.yaml")):
            lines = path.read_text(encoding="utf-8").splitlines()
            entries += sum(1 for line in lines if re.match(r"^ *- id: ", line))
            pairs += sum(1 for line in lines if re.match(r'^ *url: "https?://', line))
        self.assertEqual(counts, {"entries": entries, "source_pairs": pairs})
        self.assertGreater(entries, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_root_with_no_skill_is_refused(self):
        with tempfile.TemporaryDirectory() as bare:
            done = record("catalog-counts", "--root", bare)
            self.assertEqual(done.returncode, 2)
            self.assertIn("SKILL.md", done.stderr)


class Pieces(unittest.TestCase):
    """Functions the recorder runs in the one command, called here with real programs and real processes."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "scripts"))
        import record_testing
        cls.recorder = record_testing

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(str(ROOT / "scripts"))

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def program(self, name, text, folder=None):
        path = (folder or self.dir) / name
        path.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        path.chmod(0o755)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_recorded_run_never_sees_a_tool_list_from_the_callers_environment(self):
        os.environ["CATALOG_TOOLS"] = "from-the-caller"
        self.addCleanup(os.environ.pop, "CATALOG_TOOLS", None)
        env = self.recorder.env_with("/usr/bin:/bin")
        self.assertEqual((env["PATH"], env["PYTHONDONTWRITEBYTECODE"], "CATALOG_TOOLS" in env), ("/usr/bin:/bin", "1", False))
        seen = subprocess.run(["/bin/sh", "-c", "echo ${CATALOG_TOOLS-unset}"], env=env, capture_output=True, text=True)
        self.assertEqual(seen.stdout.strip(), "unset")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tool_version_is_the_last_word_of_what_it_prints_without_a_leading_v(self):
        self.program("ruff", "echo ruff 0.17.2")
        self.program("ast-grep", "echo ast-grep 0.51.0")
        self.program("eslint", "echo v10.13.0")
        self.program("vulture", "echo vulture 2.16")
        self.program("knip", "echo 'knip 6.1.0' >&2")
        found = self.recorder.tool_versions({"PATH": str(self.dir)})
        self.assertEqual(found, {"ruff": "0.17.2", "ast-grep": "0.51.0", "eslint": "10.13.0", "vulture": "2.16", "knip": "6.1.0"})
        (self.dir / "knip").unlink()
        self.program("ruff", "true")
        found = self.recorder.tool_versions({"PATH": str(self.dir)})
        self.assertEqual((found["ruff"], found["knip"]), ("unknown", None))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_floor_runs_are_the_validator_then_the_tests_then_the_self_check_with_their_exit_codes(self):
        build(self.dir, {
            "skx/SKILL.md": "---\nname: skx\n---\n",
            "skx/scripts/validate_skill.py": "import sys\nsys.exit(0)\n",
            "skx/scripts/selfcheck.py": "import sys\nsys.exit(4)\n",
            "tests/test_a.py": "import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n",
        })
        runs = self.recorder.floor_runs(self.dir, sys.executable, self.recorder.env_with(os.environ["PATH"]))
        self.assertEqual([(run["label"], run["command"], run["exit_code"]) for run in runs], [
            ("validator", "python3.10 <skill>/scripts/validate_skill.py <skill>", 0),
            ("unit tests", "python3.10 tests/run_suite.py --require-tools tests", 0),
            ("self-check", "python3.10 <skill>/scripts/selfcheck.py", 4),
        ])
        self.assertEqual(runs[1]["tests"], {"ran": 1, "skipped": 0, "failures": 0, "errors": 0})
        self.assertNotIn("tests", runs[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_floor_run_that_skipped_for_a_missing_tool_is_not_a_pass(self):
        build(self.dir, {
            "skx/SKILL.md": "---\nname: skx\n---\n",
            "skx/scripts/validate_skill.py": "import sys\nsys.exit(0)\n",
            "skx/scripts/selfcheck.py": "import sys\nsys.exit(0)\n",
            "tests/test_a.py": "import unittest\n\nimport toolskip\n\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                               "        self.skipTest(toolskip.reason('knip'))\n",
        })
        runs = self.recorder.floor_runs(self.dir, sys.executable, self.recorder.env_with(os.environ["PATH"]))
        self.assertEqual(runs[1]["exit_code"], 3)
        self.assertEqual(runs[1]["tests"]["skipped"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_make_check_is_strict_only_when_asked(self):
        build(self.dir, {"Makefile": 'check:\n\t@test -z "$(REQUIRE_TOOLS)" || { echo strict >&2; exit 3; }\n'})
        env = self.recorder.env_with(os.environ["PATH"])
        lenient = self.recorder.make_check(self.dir, env, "no tools")
        strict = self.recorder.make_check(self.dir, env, "tools", strict=True)
        self.assertEqual((lenient["command"], lenient["exit_code"]), ("make check", 0))
        self.assertEqual(strict["command"], "make check REQUIRE_TOOLS=1")
        self.assertNotEqual(strict["exit_code"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_lenient_make_check_stays_lenient_when_the_recorder_runs_under_a_strict_make(self):
        # What a real `make ... REQUIRE_TOOLS=1` puts in the environment of the commands it runs is read from a real make,
        # not written here, so this holds for whichever make is installed.
        build(self.dir, {"Makefile": 'check:\n\t@test -z "$(REQUIRE_TOOLS)" || { echo strict >&2; exit 3; }\n'
                                     'show:\n\t@env\n'})
        shown = subprocess.run(["make", "show", "REQUIRE_TOOLS=1"], cwd=self.dir, capture_output=True, text=True)
        injected = dict(line.split("=", 1) for line in shown.stdout.splitlines() if line.startswith(("MAKEFLAGS=", "MFLAGS=")))
        self.assertIn("REQUIRE_TOOLS=1", " ".join(injected.values()), shown.stdout)  # the premise: make does carry it down
        with mock.patch.dict(os.environ, injected):
            env = self.recorder.env_with(os.environ["PATH"])
        self.assertEqual(sorted({"MAKEFLAGS", "MFLAGS"} & set(env)), [])
        lenient = self.recorder.make_check(self.dir, env, "no tools")
        self.assertEqual((lenient["command"], lenient["exit_code"]), ("make check", 0))


class CatalogFileThatIsNotText(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_catalog_file_that_is_not_text_is_refused_not_a_traceback(self):
        with tempfile.TemporaryDirectory() as scratch:
            build(scratch, {"skx/SKILL.md": "---\nname: skx\n---\n",
                            "skx/scripts/miniyaml.py": (SKILL / "scripts" / "miniyaml.py").read_text(encoding="utf-8")})
            catalog = Path(scratch) / "skx" / "assets" / "catalog"
            catalog.mkdir(parents=True)
            (catalog / "python.yaml").write_bytes(b"\xff\xfe\x00 not text")
            done = record("catalog-counts", "--root", scratch)
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("cannot read the catalog file", done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class Interpreters(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_python_3_10_is_not_taken_as_the_floor(self):
        done = record("find-floor", "--python", sys.executable)
        result = json.loads(done.stdout)
        if sys.version_info[:2] == (3, 10):
            self.assertEqual(result["status"], "found")
        else:
            self.assertEqual(result["status"], "not found")
            self.assertIn("3.10", result["reason"])


if __name__ == "__main__":
    unittest.main()
