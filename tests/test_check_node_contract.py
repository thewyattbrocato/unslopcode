"""The command line of the project-written Node check (ts-merge-001), and what it reports, run as a real `node` process.

It follows the contract of the Python check scripts: `[--json] [--exclude GLOB] [PATH ...]`, findings as
`file:line: id: message`, `--json` with check, findings, unchecked, status and reasons, and exit 0 clean, 1 findings, 2 inconclusive
(a path left unchecked) or bad usage. Expected lines are counted by hand from the text each test writes.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

import toolskip
from nodecheck import RULE, run, script_of

CONFLICT = "const a = 1;\n<<<<<<< HEAD\nconst b = 2;\n=======\nconst b = 3;\n>>>>>>> feature\nconst c = 4;\n"  # the opener is line 2
SIZE_CAP = 2_000_000


@toolskip.skip_unless_on_path("node")
class CommandLine(unittest.TestCase):
    def tree(self, files):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root = Path(scratch.name)
        for relative, text in files.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return root

    def report(self, root, *args):
        done = run(script_of(), "--json", *args, cwd=root)
        found = json.loads(done.stdout)
        self.assertEqual(done.returncode, {"clean": 0, "findings": 1, "inconclusive": 2}[found["status"]], done.stderr)
        return found

    def test_help_describes_the_usage_and_exits_zero(self):
        done = run(script_of(), "--help")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--exclude", done.stdout)
        self.assertIn("PATH", done.stdout)

    def test_a_path_that_does_not_exist_is_a_usage_error(self):
        done = run(script_of(), "no-such-dir")
        self.assertEqual(done.returncode, 2)
        self.assertIn("no such path: no-such-dir", done.stderr)

    def test_an_option_it_does_not_know_is_a_usage_error(self):
        self.assertEqual(run(script_of(), "--frobnicate").returncode, 2)

    def test_exit_status_is_1_for_findings_and_0_for_a_clean_tree(self):
        root = self.tree({"src/a.ts": CONFLICT, "src/clean.ts": "export const x = 1;\n"})
        done = run(script_of(), cwd=root)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertTrue(done.stdout.startswith(f"src/a.ts:2: {RULE}: "), done.stdout)
        self.assertEqual(len(done.stdout.splitlines()), 1)
        self.assertEqual(len(self.report(root)["findings"]), 1)
        self.assertEqual(run(script_of(), "src/clean.ts", cwd=root).returncode, 0)

    def test_the_json_report_has_the_shape_of_the_python_checks(self):
        root = self.tree({"a.ts": CONFLICT})
        found = self.report(root)
        self.assertEqual(sorted(found), ["check", "findings", "reasons", "status", "unchecked"])
        self.assertEqual((found["check"], found["status"], found["unchecked"], found["reasons"]), (RULE, "findings", [], []))
        self.assertEqual(sorted(found["findings"][0]), ["file", "line", "message"])
        clean = self.report(self.tree({"a.ts": "export {};\n"}))
        self.assertEqual((clean["status"], clean["findings"], clean["unchecked"], clean["reasons"]), ("clean", [], [], []))

    def test_every_typescript_and_javascript_suffix_is_read_and_other_files_are_not(self):
        suffixes = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
        root = self.tree({f"src/f{suffix}": CONFLICT for suffix in suffixes} | {"src/notes.md": CONFLICT, "src/data.json": CONFLICT})
        self.assertEqual(sorted(item["file"] for item in self.report(root)["findings"]), sorted(f"src/f{s}" for s in suffixes))

    def test_a_directory_walk_skips_hidden_vendored_and_linked_files(self):
        skipped = [".hidden/a.ts", "node_modules/a.ts", "x/node_modules/a.ts"]
        root = self.tree({"src/deep/a.ts": CONFLICT, **{path: CONFLICT for path in skipped}})
        (root / "src" / "linked.ts").symlink_to(root / "src" / "deep" / "a.ts")
        self.assertEqual([item["file"] for item in self.report(root)["findings"]], ["src/deep/a.ts"])

    def test_exclude_skips_matching_paths_and_may_repeat(self):
        root = self.tree({"a/x.ts": CONFLICT, "b/y.ts": CONFLICT, "c/z.ts": CONFLICT})
        found = self.report(root, "--exclude", "a/*", "--exclude", "*/y.ts")
        self.assertEqual([item["file"] for item in found["findings"]], ["c/z.ts"])

    def test_a_file_named_on_the_command_line_is_checked_even_if_hidden_or_not_a_script_suffix(self):
        root = self.tree({".hidden/a.ts": CONFLICT, "notes.txt": CONFLICT})
        self.assertEqual([item["file"] for item in self.report(root, ".hidden/a.ts")["findings"]], [".hidden/a.ts"])
        self.assertEqual([item["file"] for item in self.report(root, "notes.txt")["findings"]], ["notes.txt"])

    def test_a_path_is_reported_in_its_plain_form_however_it_was_written(self):
        root = self.tree({"a.ts": CONFLICT, "pkg/b.ts": CONFLICT})
        for given, shown in (("./a.ts", "a.ts"), ("pkg/../a.ts", "a.ts"), ("./pkg", "pkg/b.ts"), ("pkg/./", "pkg/b.ts")):
            self.assertEqual([item["file"] for item in self.report(root, given)["findings"]], [shown], given)
            self.assertTrue(run(script_of(), given, cwd=root).stdout.startswith(f"{shown}:"), given)

    def test_a_file_that_is_not_utf8_is_listed_not_checked_and_never_hides_the_others(self):
        root = self.tree({"ok.ts": CONFLICT})
        (root / "latin.ts").write_bytes(b"const s = '\xff';\n")
        found = self.report(root)
        self.assertEqual([item["file"] for item in found["findings"]], ["ok.ts"])
        self.assertEqual(found["unchecked"], ["latin.ts"])
        self.assertEqual(found["reasons"][0]["kind"], "unchecked")
        plain = run(script_of(), cwd=root)
        self.assertEqual(plain.returncode, 2)  # a finding, and a path not checked: inconclusive
        self.assertIn("latin.ts: not checked", plain.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read any directory")
    def test_a_directory_that_cannot_be_read_is_listed_as_not_checked(self):
        root = self.tree({"ok.ts": CONFLICT, "locked/a.ts": CONFLICT})
        locked = root / "locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, stat.S_IRWXU)
        found = self.report(root)
        self.assertEqual([item["file"] for item in found["findings"]], ["ok.ts"])
        self.assertEqual(found["unchecked"], ["locked"])
        self.assertEqual(self.report(root, "locked/")["unchecked"], ["locked"])  # a trailing slash is not part of the name

    def test_a_named_pipe_called_x_ts_does_not_hang_the_check_and_is_listed(self):
        root = self.tree({"ok.ts": CONFLICT})
        os.mkfifo(root / "pipe.ts")
        done = run(script_of(), "--json", cwd=root, timeout=10)
        self.assertEqual(done.returncode, 2, done.stderr)
        found = json.loads(done.stdout)
        self.assertEqual(([item["file"] for item in found["findings"]], found["unchecked"]), (["ok.ts"], ["pipe.ts"]))

    def test_a_file_over_the_size_cap_is_listed_not_read_and_one_at_the_cap_is_read(self):
        root = self.tree({})
        for name, extra in (("at_cap.ts", 0), ("over_cap.ts", 1)):
            body = CONFLICT + "// "
            (root / name).write_text(body + "x" * (SIZE_CAP - len(body) - 1 + extra) + "\n", encoding="utf-8")
        self.assertEqual((root / "at_cap.ts").stat().st_size, SIZE_CAP)
        found = self.report(root)
        self.assertEqual([item["file"] for item in found["findings"]], ["at_cap.ts"])
        self.assertEqual(found["unchecked"], ["over_cap.ts"])

    def test_a_path_that_looks_like_an_option_can_follow_a_double_dash(self):
        root = self.tree({"--max=0/a.ts": CONFLICT, "other/b.ts": CONFLICT})
        done = run(script_of(), "--json", "--", "--max=0", cwd=root)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual([item["file"] for item in json.loads(done.stdout)["findings"]], ["--max=0/a.ts"])

    def test_the_script_never_runs_the_code_it_reads(self):
        marker = "was-run"
        root = self.tree({"a.mjs": f"import fs from 'node:fs';\nfs.writeFileSync({marker!r}, 'x');\n" + CONFLICT})
        self.report(root)
        self.assertFalse((root / marker).exists())


@toolskip.skip_unless_on_path("node")
class ConflictBlocks(unittest.TestCase):
    """What counts as an unresolved merge conflict: a complete block at the start of a line, reported at its opener."""

    def lines(self, text, name="a.ts"):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        (Path(scratch.name) / name).write_bytes(text.encode("utf-8"))
        done = run(script_of(), "--json", name, cwd=Path(scratch.name))
        self.assertIn(done.returncode, (0, 1), done.stderr)
        return [item["line"] for item in json.loads(done.stdout)["findings"]]

    def test_each_complete_block_is_one_finding_at_its_opening_line(self):
        two = "<<<<<<< ours\nx\n=======\ny\n>>>>>>> theirs\nok\n<<<<<<< HEAD\na\n=======\nb\n>>>>>>> topic\n"
        self.assertEqual(self.lines(two), [1, 7])  # counted by hand

    def test_a_three_way_block_with_a_base_section_is_one_finding(self):
        text = "head\n<<<<<<< HEAD\nours\n||||||| base\nbase\n=======\ntheirs\n>>>>>>> topic\n"
        self.assertEqual(self.lines(text), [2])

    def test_windows_line_endings_are_read_the_same(self):
        self.assertEqual(self.lines(CONFLICT.replace("\n", "\r\n")), [2])

    def test_the_closing_marker_may_stand_without_a_label(self):
        self.assertEqual(self.lines("<<<<<<<\nx\n=======\ny\n>>>>>>>\n"), [1])

    def test_an_opener_that_never_closes_is_not_a_conflict(self):
        self.assertEqual(self.lines("<<<<<<< HEAD\nx\n=======\ny\n"), [])
        self.assertEqual(self.lines("=======\ny\n>>>>>>> topic\n"), [])

    def test_a_block_with_no_divider_is_not_a_conflict(self):
        self.assertEqual(self.lines("<<<<<<< HEAD\nx\n>>>>>>> topic\n"), [])

    def test_markers_that_do_not_start_the_line_are_not_markers(self):
        indented = "  <<<<<<< HEAD\n  x\n  =======\n  y\n  >>>>>>> topic\n"
        comment = "// <<<<<<< HEAD\n// =======\n// >>>>>>> topic\n"
        self.assertEqual(self.lines(indented), [])
        self.assertEqual(self.lines(comment), [])

    def test_a_longer_or_shorter_run_of_marker_characters_is_not_a_marker(self):
        # each text is a complete block except for one marker, so that one marker's length is all that decides
        for text in ("<<<<<<<< HEAD\n=======\n>>>>>>> topic\n", "<<<<<< HEAD\n=======\n>>>>>>> topic\n",
                     "<<<<<<< HEAD\n========\n>>>>>>> topic\n", "<<<<<<< HEAD\n======\n>>>>>>> topic\n",
                     "<<<<<<< HEAD\n=======\n>>>>>>>> topic\n", "<<<<<<< HEAD\n=======\n>>>>>> topic\n"):
            with self.subTest(text):
                self.assertEqual(self.lines(text), [])
        self.assertEqual(self.lines("<<<<<<< HEAD\n=======\n>>>>>>> topic\n"), [1])

    def test_a_second_closing_marker_after_a_closed_block_is_not_another_finding(self):
        self.assertEqual(self.lines("<<<<<<< a\n=======\n>>>>>>> b\n>>>>>>> c\n"), [1])

    def test_a_divider_that_belongs_to_an_earlier_opener_does_not_complete_a_later_block(self):
        self.assertEqual(self.lines("<<<<<<< a\nx\n=======\n<<<<<<< b\ny\n>>>>>>> c\n"), [])

    def test_the_next_block_is_found_after_a_closed_one_even_when_a_stray_opener_comes_first(self):
        text = "<<<<<<< stray\nx\n<<<<<<< HEAD\na\n=======\nb\n>>>>>>> topic\n"
        self.assertEqual(self.lines(text), [3])


if __name__ == "__main__":
    unittest.main()
