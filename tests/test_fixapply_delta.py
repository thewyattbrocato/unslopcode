"""The residual faults an independent attack review found in apply and undo, each shown on a real repository first.

N1  an edit saved to a batch file while the fix tool itself runs (or while it reports) is never overwritten and never called verified;
N2  a commit that lands while `git commit` reports failure or runs out of time is recorded, so `undo` finds it, and the marker of a
    run is never cleared while HEAD is not the commit the run started from;
N4  `undo --ledger-note` in a copy of the repository writes into the copy, never into the path recorded at apply time;
N5  a closed standard output does not end the run half way, and the confirmation does not promise a ledger commit git cannot make;
N6  a marker with a huge process group or fields of the wrong type is a clean refusal, never a traceback;
R6  undo says so when the files do not hold their earlier contents afterwards; R8 an undone plan is used up;
and a unit that was interrupted, fully restored and verified does not make its plan unusable.

Real `fixapply.py` processes run against real git repositories. A stand-in fix tool that is slow on purpose gives the test a
moment in which the tool is running, which is when a user saves a file; a git shim makes `git commit` fail after it really
committed. The oracle is a whole-tree byte comparison worked out from the lines the test planted, and plain git.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from fixapply_support import FIXAPPLY, LEDGER_DIR, LEDGER_FILE, STATE_FOLDER
from fixapply_support import ApplyCase, fixed, git, git_dir_of, log_lines, status_of, test_module, tree_files, tree_of
from test_fixapply_safety import Running

NOTE = b"# MY PRECIOUS UNSAVED THOUGHT: do not lose\n"

COMMIT_FAILS_SHIM = """#!/bin/sh
real="{real}"
for word in "$@"; do
  case "$word" in
    commit) sub=commit ;;
  esac
done
if [ "$sub" = commit ] && [ ! -e "{flag}" ]; then
  : > "{flag}"
  {on_commit}
fi
exec "$real" "$@"
"""

# `git commit` really commits and then reports failure, as a hook, a signal or a full disk can make it do
COMMITS_THEN_FAILS = '"$real" "$@"; exit 1'
# `git commit` really commits and then does not return in time
COMMITS_THEN_STALLS = '"$real" "$@"; sleep 12; exit 0'

# fixapply.py run as the real script, with the time one git call may take cut from two minutes to three seconds
SHORT_GIT_TIMEOUT = ("import os, runpy, sys\n"
                     "sys.argv = sys.argv[1:]\n"
                     "sys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
                     "import _applygit\n"
                     "_applygit.Git.run.__kwdefaults__['timeout'] = 3\n"
                     "runpy.run_path(sys.argv[0], run_name='__main__')\n")


class Editing(Running):
    """Helpers for a user who saves a file while the run works."""

    def planned(self, files):
        self.root = self.committed_repo(files)
        self.plan_path, self.plan_json = self.plan(self.root)
        self.original = tree_files(self.root)
        self.log_before = log_lines(self.root)
        self.calls_before = len(self.tool_commands())  # the tool logs every call it gets, so a test can tell which call is running
        self.fixes_before = len(self.fix_commands())

    def append(self, name, text=NOTE):
        with open(Path(self.root, name), "ab") as handle:
            handle.write(text)

    def wait_until(self, condition, what, seconds=60):
        for _ in range(seconds * 20):
            if condition():
                return
            time.sleep(0.05)
        self.fail(f"never saw {what}")

    def finished(self, run):
        out, err = run.communicate(timeout=120)
        return out, err

    def assert_kept_and_not_called_verified(self, run, out, err, expected_files):
        self.assertEqual(run.returncode, 5, out + err)
        self.assertEqual(tree_files(self.root), expected_files)  # every byte of every file, the user's included
        self.assertEqual(log_lines(self.root), self.log_before)  # nothing was committed
        self.assertIn("STATE LEFT, NOT VERIFIED", out)
        self.assertNotIn("byte-for-byte", out)
        self.assertNotIn("restoration was verified", out)
        self.assertNotIn("Traceback", err)

class EditWhileTheToolRuns(Editing):
    """An edit that lands after the run's first look at the files and before the tool is done is the user's, wherever the tool is."""

    def one_batch(self, other_unused=2):
        self.planned(self.standard_files(mod_a={"unused": 2}, mod_b={"unused": other_unused}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_saved_while_the_tool_fixes_is_kept_and_named_and_the_file_nobody_touched_is_put_back(self):
        self.one_batch()
        self.behaviour(sleep=5)  # the tool is slow: it reads the files after the sleep
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.fix_commands()) == self.fixes_before + 1, "the tool starting to fix")
        self.append("mod_a.py")
        out, err = self.finished(run)
        expected = dict(self.original)
        expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], fixed(self.original["mod_a.py"][2]) + NOTE)  # the fix stays beside the note
        self.assert_kept_and_not_called_verified(run, out, err, expected)  # mod_b.py is its original bytes: it was put back
        self.assertEqual(status_of(self.root), " M mod_a.py\0")
        command = self.recovery_command(out)
        self.assertEqual(command[3:], ["checkout", "HEAD", "--", "mod_a.py"])
        self.assertEqual(command[:3], ["git", "-C", str(Path(self.root).resolve())])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_saved_after_the_tool_wrote_the_file_but_before_it_exited_is_kept_too(self):
        for how in ("a line added at the end", "the whole file saved from the editor's buffer"):
            with self.subTest(how):
                self.one_batch()
                self.behaviour(sleep_after=5)  # the tool has written its fix and has not exited
                run = self.start(self.plan_path, "--no-ledger")
                self.wait_until(lambda: len(self.fix_commands()) == self.fixes_before + 1, "the tool starting to fix")
                time.sleep(1.5)
                if how.startswith("a line"):
                    self.append("mod_a.py")
                    mine = fixed(self.original["mod_a.py"][2]) + NOTE
                else:
                    mine = self.original["mod_a.py"][2] + NOTE  # the buffer never had the fix: saving it puts the sites back
                    Path(self.root, "mod_a.py").write_bytes(mine)
                out, err = self.finished(run)
                expected = dict(self.original)
                expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], mine)
                self.assert_kept_and_not_called_verified(run, out, err, expected)
                self.assertEqual(status_of(self.root), " M mod_a.py\0")
                self.behaviour()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_saved_while_the_tool_reports_the_sites_before_it_fixes_is_kept_too(self):
        self.one_batch()
        # each report is two tool runs: calls 1 and 2 are the check before anything starts, 3 and 4 are this unit's, 5 is the fix
        self.behaviour(report_sleep=5, report_sleep_at_call=self.calls_before + 3)
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.tool_commands()) >= self.calls_before + 3, "the tool reporting for the unit")
        self.assertEqual(self.fix_commands(), [])  # it has not started to fix
        self.append("mod_a.py")
        out, err = self.finished(run)
        expected = dict(self.original)
        expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], fixed(self.original["mod_a.py"][2]) + NOTE)
        self.assert_kept_and_not_called_verified(run, out, err, expected)
        self.assertEqual(status_of(self.root), " M mod_a.py\0")
        self.assertEqual(self.recovery_command(out)[3:], ["checkout", "HEAD", "--", "mod_a.py"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edit_to_a_file_that_is_not_in_the_batch_is_left_exactly_and_named(self):
        self.one_batch(other_unused=0)  # mod_b.py has no site: it is not in the batch
        self.assertEqual([b["files"] for b in self.plan_json["batches"]], [["mod_a.py"]])
        self.behaviour(sleep=5)
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.fix_commands()) == self.fixes_before + 1, "the tool starting to fix")
        self.append("mod_b.py")
        out, err = self.finished(run)
        expected = dict(self.original)
        expected["mod_b.py"] = ("file", self.original["mod_b.py"][1], self.original["mod_b.py"][2] + NOTE)
        self.assert_kept_and_not_called_verified(run, out, err, expected)  # mod_a.py is back to its original bytes
        self.assertEqual(status_of(self.root), " M mod_b.py\0")
        self.assertIn("mod_b.py", out)


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_change_git_does_not_show_as_lines_is_left_and_named_because_it_cannot_be_told_from_the_users(self):
        self.one_batch()
        self.behaviour(append=[["mod_a.py", "\u0000\n"]])  # a NUL byte: git shows the file as binary, with no hunk to compare with the sites
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        expected = dict(self.original)
        expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], fixed(self.original["mod_a.py"][2]) + b"\0\n")
        self.assertEqual(tree_files(self.root), expected)
        self.assertIn("STATE LEFT, NOT VERIFIED", done.stdout)
        self.assertNotIn("restoration was verified", done.stdout)
        self.assertEqual(self.recovery_command(done.stdout)[3:], ["checkout", "HEAD", "--", "mod_a.py"])
        self.assertEqual(log_lines(self.root), self.log_before)


class ALineAddedBesideASite(Editing):
    """git merges a line the user adds right beside a site line with the tool's own deletion into one hunk: it is still the user's."""

    MINE = b"import sys\n"

    def planned_with_one_site(self, red_after_the_fix=False):
        files = self.standard_files(mod_a={"values": 1, "unused": 0}, mod_b={"unused": 0})  # one safe site: line 5 of mod_a.py
        if red_after_the_fix:  # the tests of mod_a fail once the site is gone, so a step after the fix fails
            files["tests/test_mod_a.py"] = test_module("mod_a", None, "        self.assertIn('unused_value_mod_a_0', open('mod_a.py').read())\n")
        self.planned(files)
        self.assertEqual([s["line"] for b in self.plan_json["batches"] for s in b["sites"]], [5])
        self.lines = self.original["mod_a.py"][2].splitlines(keepends=True)  # the oracle: the planted lines, with the site on line 5
        self.assertEqual(self.lines[4], b"unused_value_mod_a_0 = 0\n")

    def saved_while_the_tool_fixes(self, where):
        self.behaviour(sleep=5)  # the tool is slow; it has reported the plan's sites already and reads the file after the sleep
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.fix_commands()) == self.fixes_before + 1, "the tool starting to fix")
        at = 5 if where == "below" else 4  # a new line directly below the site line, or directly above it
        Path(self.root, "mod_a.py").write_bytes(b"".join(self.lines[:at] + [self.MINE] + self.lines[at:]))
        return run, run.communicate(timeout=120)

    def expected_with_the_site_gone_and_the_line_kept(self):
        expected = dict(self.original)
        expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], b"".join(self.lines[:4] + [self.MINE] + self.lines[5:]))
        return expected

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_beside_a_site_line_survives_a_later_failing_step_and_the_run_exits_with_five(self):
        for where, self.MINE in (("below", b"import sys\n"), ("above", b"import sys\n"), ("below", b"\n"), ("above", b"\n")):
            with self.subTest(f"{where}: {self.MINE!r}"):
                self.planned_with_one_site(red_after_the_fix=True)
                run, (out, err) = self.saved_while_the_tool_fixes(where)
                self.assertEqual(run.returncode, 5, out + err)
                self.assertEqual(tree_files(self.root), self.expected_with_the_site_gone_and_the_line_kept())
                self.assertEqual(log_lines(self.root), self.log_before)
                self.assertIn("STATE LEFT, NOT VERIFIED", out)
                self.assertNotIn("restoration was verified", out)
                self.assertEqual(self.recovery_command(out)[3:], ["checkout", "HEAD", "--", "mod_a.py"])
                self.behaviour()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_beside_a_site_line_stops_a_run_in_which_every_other_step_passes_and_is_not_committed(self):
        for where, self.MINE in (("below", b"import sys\n"), ("above", b"import sys\n"), ("below", b"\n"), ("above", b"\n")):
            with self.subTest(f"{where}: {self.MINE!r}"):
                self.planned_with_one_site()
                run, (out, err) = self.saved_while_the_tool_fixes(where)
                self.assertEqual(run.returncode, 5, out + err)
                self.assertIn("step changed-lines", out)
                self.assertEqual(tree_files(self.root), self.expected_with_the_site_gone_and_the_line_kept())
                self.assertEqual(log_lines(self.root), self.log_before)  # the user's line is not in a commit under the fix's message
                self.assertEqual(self.recovery_command(out)[3:], ["checkout", "HEAD", "--", "mod_a.py"])
                self.behaviour()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_above_a_site_line_before_the_fix_moves_the_site_and_the_run_stops_before_it_touches_anything(self):
        self.planned_with_one_site()
        self.behaviour(report_sleep=5, report_sleep_at_call=self.calls_before + 3)  # the unit's own report, after its first look at the files
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.tool_commands()) >= self.calls_before + 3, "the tool reporting for the unit")
        mine = b"".join(self.lines[:4] + [self.MINE] + self.lines[4:])
        Path(self.root, "mod_a.py").write_bytes(mine)
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 4, out + err)
        self.assertIn("step sites-reported", out)
        self.assertEqual(Path(self.root, "mod_a.py").read_bytes(), mine)  # the user's file is exactly as they saved it
        self.assertEqual(log_lines(self.root), self.log_before)
        self.assertEqual(self.fix_commands(), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_adjacent_site_edits_made_by_the_tool_itself_still_pass_and_are_committed(self):
        self.planned(self.standard_files(mod_a={"unused": 2, "values": 2}, mod_b={"unused": 0}))  # four adjacent safe lines: one hunk
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)
        self.assertEqual(tree_files(self.root)["mod_a.py"][2], fixed(self.original["mod_a.py"][2]))


class APureInsertionAroundASite(Editing):
    """A line the user saves on its own, with nothing of the file replaced, is never taken for the tool's fix.

    Oracle: the lines the test planted and the whole tree compared byte for byte, plain git for the log. The stand-in tool is told to
    report an edit that adds a line (`report_content`), so the plan's edit predicts one new line: the case in which a lone hunk of one
    new line looked like the fix's. The user's line is saved at each position around the one site (line 5 of 8): at the top, two lines
    above, directly above, directly below, two below. With `report_rows` the edit spans two lines, so the line saved right after the
    span's first line, or after its last, lies inside or against the span. The tool either has not reached the file when the line is
    saved (it changes nothing, or it exits with a failure before it fixes) or fixes it afterwards. A later failing step cannot be
    tried in the fixing case: the changed-lines check stops the batch first, which is what keeps it from ever being committed.
    """

    MINE = b"import sys\n"
    REPLACED = "fixed_value = 0\n"

    def planned_with_one_site(self, rows=1):
        self.behaviour(report_content=self.REPLACED, report_rows=rows)
        self.planned(self.standard_files(mod_a={"values": 1, "unused": 0}, mod_b={"unused": 0}))
        self.assertEqual([(s["line"], s["edits"]) for b in self.plan_json["batches"] for s in b["sites"]], [(5, [[5, 4 + rows, 1]])])
        self.lines = self.original["mod_a.py"][2].splitlines(keepends=True)
        self.assertEqual((len(self.lines), self.lines[4]), (8, b"unused_value_mod_a_0 = 0\n"))

    def saved_while_the_tool_runs(self, at, **tool):
        self.behaviour(report_content=self.REPLACED, report_rows=self.rows, rewrite=self.REPLACED, sleep=2, **tool)
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_until(lambda: len(self.fix_commands()) == self.fixes_before + 1, "the tool starting to fix")
        Path(self.root, "mod_a.py").write_bytes(b"".join(self.lines[:at] + [self.MINE] + self.lines[at:]))
        return run, run.communicate(timeout=120)

    def assert_kept(self, run, out, err, lines):
        expected = dict(self.original)
        expected["mod_a.py"] = ("file", self.original["mod_a.py"][1], b"".join(lines[:self.at] + [self.MINE] + lines[self.at:]))
        self.assertEqual(run.returncode, 5, out + err)
        self.assertEqual(tree_files(self.root), expected)  # the user's line, and the file as the tool left it
        self.assertEqual(log_lines(self.root), self.log_before)  # nothing is committed, the user's line included
        self.assertIn("STATE LEFT, NOT VERIFIED", out)
        self.assertNotIn("restoration was verified", out)
        self.assertEqual(self.recovery_command(out)[3:], ["checkout", "HEAD", "--", "mod_a.py"])

    def each_position(self, positions, what, rows=1):
        for self.at in positions:
            with self.subTest(f"{what}, a line saved before line {self.at + 1}, an edit of {rows} line(s)"):
                self.rows = rows
                self.planned_with_one_site(rows)
                yield
                self.behaviour()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_alone_before_the_tool_reaches_the_site_survives_the_failing_rule_check_and_is_not_committed(self):
        for _ in self.each_position((0, 3, 4, 5, 6, 7), "the tool changes nothing"):
            run, (out, err) = self.saved_while_the_tool_runs(self.at, noop=True)
            self.assert_kept(run, out, err, self.lines)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_inside_or_against_a_two_line_edit_before_the_tool_reaches_the_site_survives_too(self):
        for _ in self.each_position((5, 6), "the tool changes nothing", rows=2):
            run, (out, err) = self.saved_while_the_tool_runs(self.at, noop=True)
            self.assert_kept(run, out, err, self.lines)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_alone_survives_a_tool_that_exits_with_a_failure_before_it_fixes(self):
        for _ in self.each_position((4, 5), "the tool exits with 2 before it fixes"):
            run, (out, err) = self.saved_while_the_tool_runs(self.at, noop=True, exit=2)
            self.assertIn("step apply", out)
            self.assert_kept(run, out, err, self.lines)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_saved_at_any_position_around_a_site_the_tool_then_fixes_is_never_committed_and_survives(self):
        for _ in self.each_position((0, 3, 4, 5, 7), "the tool fixes the site"):
            run, (out, err) = self.saved_while_the_tool_runs(self.at)
            self.assertIn("step changed-lines", out)
            self.assert_kept(run, out, err, self.lines[:4] + [self.REPLACED.encode()] + self.lines[5:])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_adjacent_site_edits_that_each_add_a_line_and_are_made_by_the_tool_itself_still_pass_and_are_committed(self):
        self.behaviour(report_content=self.REPLACED, rewrite=self.REPLACED)
        self.planned(self.standard_files(mod_a={"values": 2, "unused": 0}, mod_b={"unused": 0}))  # sites on lines 5 and 6: one hunk
        self.assertEqual([s["edits"] for b in self.plan_json["batches"] for s in b["sites"]], [[[5, 5, 1]], [[6, 6, 1]]])
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)
        lines = self.original["mod_a.py"][2].splitlines(keepends=True)
        self.assertEqual(tree_files(self.root)["mod_a.py"][2], b"".join(lines[:4] + [self.REPLACED.encode()] * 2 + lines[6:]))


class AHunkThatMixesDeletedAndCutLines(unittest.TestCase):
    """What the tool's own edits explain of one hunk git draws around adjacent changes.

    Oracle: lines written out here, as git would show them for the tool's edit and for a line somebody saved beside it. An edit is
    (first line, last line, lines it adds); a whole-line delete adds none and a partial cut (`sys, ` out of a line) adds none either.
    """

    OS, SYS_JSON, RE, JSON = b"import os", b"import sys, json", b"import re", b"import json"

    def explained(self, edits, old, new, first=5):
        from _applycheck import explained
        return explained(edits, first, len(old), len(new), old, new)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_whole_line_deleted_next_to_a_line_cut_short_is_the_tools_own_in_either_order_and_among_three(self):
        both = [(5, 5, 0), (6, 6, 0)]
        self.assertTrue(self.explained(both, [self.OS, self.SYS_JSON], [self.JSON]))
        self.assertTrue(self.explained(both, [self.SYS_JSON, self.OS], [self.JSON]))
        self.assertTrue(self.explained(both + [(7, 7, 0)], [self.OS, self.SYS_JSON, self.RE], [self.JSON]))
        self.assertTrue(self.explained(both + [(7, 7, 0)], [self.SYS_JSON, self.OS, self.RE], [self.JSON]))
        self.assertTrue(self.explained([(5, 5, 0), (6, 6, 0)], [b"import a, b", b"import c, d"], [b"import b", b"import d"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_somebody_saved_beside_such_a_hunk_is_never_the_tools_own(self):
        both = [(5, 5, 0), (6, 6, 0)]
        self.assertFalse(self.explained([(5, 5, 0)], [self.OS], [b"import sys"]))  # beside a deleted line
        self.assertFalse(self.explained(both, [self.OS, self.SYS_JSON], [self.JSON, b"x = 1"]))  # after the cut line
        self.assertFalse(self.explained(both, [self.OS, self.SYS_JSON], [b"x = 1", self.JSON]))  # before it
        self.assertFalse(self.explained(both, [self.OS, self.SYS_JSON], [self.JSON, b""]))  # a blank line
        printed = b'print(("hi"))'  # ruff's UP034: an edit that adds one line, whose new line is the old one with text cut out
        self.assertTrue(self.explained([(5, 5, 1)], [printed], [b'print("hi")']))
        self.assertFalse(self.explained([(5, 5, 1)], [printed], [b'print("hi")', b"import evil"]))  # saved below it
        self.assertFalse(self.explained([(5, 5, 1)], [printed], [b"import evil", b'print("hi")']))  # saved above it
        self.assertFalse(self.explained([(5, 5, 1), (6, 6, 0)], [printed, self.OS], [b'print("hi")', b"import evil"]))  # beside a replaced line above a deleted one
        self.assertFalse(self.explained([(5, 5, 0)], [self.OS], [b""]))  # a blank line where a line was deleted
        self.assertFalse(self.explained([(6, 6, 0)], [self.SYS_JSON], [self.SYS_JSON]))  # a line that was not cut at all
        self.assertFalse(self.explained([(6, 6, 0)], [self.SYS_JSON], [b"import json!"]))  # shorter, but not the old line with text removed

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_lines_a_multi_row_edit_adds_count_only_for_a_hunk_that_covers_the_whole_edit(self):
        edit = [(5, 7, 3)]  # three rows rewritten as three lines, as ruff does for a parenthesised import
        self.assertTrue(self.explained(edit, [b"a = 1", b"b = 2", b"c = 3"], [b"x = 1", b"y = 2", b"z = 3"], first=5))  # the whole edit is in the hunk
        self.assertTrue(self.explained(edit, [b" y,"], [], first=6))  # a line removed is never more than the edit predicts
        self.assertFalse(self.explained(edit, [b" y,"], [b" z,", b"import evil"], first=6))  # only one row of it is in the hunk
        self.assertFalse(self.explained(edit, [b" y,"], [b"import evil"], first=6))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_an_edit_adds_is_still_explained_and_one_more_is_not(self):
        self.assertTrue(self.explained([(5, 5, 1)], [b"a = 1"], [b"b = 2"]))
        self.assertTrue(self.explained([(5, 5, 1), (6, 6, 0)], [b"a = 1", self.SYS_JSON], [b"b = 2", self.JSON]))
        self.assertFalse(self.explained([(5, 5, 1)], [b"a = 1"], [b"b = 2", b"c = 3"]))
        self.assertFalse(self.explained([(5, 5, 1), (6, 6, 0)], [b"a = 1", self.SYS_JSON], [b"b = 2", self.JSON, b"c = 3"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_very_large_hunk_is_decided_at_once_and_one_that_cannot_be_decided_is_refused(self):
        many = [(n, n, 0) for n in range(5, 505)]
        lines = [b"import m%d" % n for n in range(500)]
        self.assertTrue(self.explained(many, lines, []))  # five hundred lines deleted outright
        self.assertTrue(self.explained(many, lines + [self.SYS_JSON], [self.JSON]))
        self.assertFalse(self.explained(many, lines, [b"x = %d" % n for n in range(500)]))  # five hundred lines nobody's edit explains


class AFixThatOnlyInsertsIsNeverAppliedByTheRun(Editing):
    """A site whose recorded fix only inserts text is planned as manual, and the run leaves its file exactly as it is.

    Oracle: the lines the test planted. mod_a.py has one public-name site whose reported fix is a pure insertion, mod_b.py has an
    ordinary deleting site. The batch holds only mod_b's site; mod_a.py is never given to the tool, never changed, never committed.
    """

    def test_the_insertion_site_is_manual_and_only_the_deleting_site_is_fixed_and_committed(self):
        self.behaviour(report_insert=True)
        self.planned(self.standard_files(mod_a={"values": 1, "unused": 0}, mod_b={"unused": 1}))
        self.assertEqual([[(s["file"], s["line"]) for s in b["sites"]] for b in self.plan_json["batches"]], [[("mod_b.py", 5)]])
        self.assertEqual([(s["file"], s["line"]) for s in self.plan_json["manual"]], [("mod_a.py", 5)])
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        expected = dict(self.original)
        expected["mod_b.py"] = ("file", self.original["mod_b.py"][1], fixed(self.original["mod_b.py"][2]))
        self.assertEqual(tree_files(self.root), expected)  # mod_a.py keeps its site, byte for byte
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)

    def test_a_file_with_an_insertion_site_and_a_deleting_site_is_left_whole_because_the_tool_would_apply_both(self):
        self.behaviour(report_insert=True)
        self.planned(self.standard_files(mod_a={"values": 1, "unused": 1}, mod_b={"unused": 0}))
        self.assertEqual(self.plan_json["batches"], [])
        self.assertEqual(sorted(s["line"] for s in self.plan_json["manual"]), [5, 6])
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(tree_files(self.root), self.original)
        self.assertEqual(log_lines(self.root), self.log_before)

    def test_a_plan_with_only_insertion_sites_has_nothing_to_apply_and_changes_nothing(self):
        self.behaviour(report_insert=True)
        self.planned(self.standard_files(mod_a={"values": 1, "unused": 0}, mod_b={"unused": 0}))
        self.assertEqual(self.plan_json["batches"], [])
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(tree_files(self.root), self.original)
        self.assertEqual(log_lines(self.root), self.log_before)
        self.assertEqual(self.fix_commands(), [])


class AStopSignalWhileTheVerdictOnTheFilesIsBeingMade(Editing):
    """A second stop signal, or a closing terminal, in the moment after the tool ends cannot make the restore run without its verdict.

    The verdict (which files hold a change that may be the user's) is read from git's diff right after the tool ends. A git shim
    makes that first diff take three seconds and says when it has started, so the signal lands inside it every time: there is no
    guess about timing. The user saved a line outside the sites while the tool worked. Whatever the signal, the line is still in the
    file afterwards and the run never says it restored and verified.
    """

    SLOW_DIFF = """#!/bin/sh
for word in "$@"; do
  case "$word" in
    --unified=0) slow=yes ;;
  esac
done
if [ "$slow" = yes ] && [ ! -e "{started}" ]; then
  : > "{started}"
  sleep 3
fi
exec "{real}" "$@"
"""

    def test_the_users_line_survives_a_stop_signal_that_arrives_while_the_diff_against_head_is_read(self):
        for name in ("SIGTERM", "SIGHUP"):
            with self.subTest(name):
                self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={"unused": 2}))
                self.plan_path, _ = self.plan(self.root)
                original, log_before = tree_files(self.root), log_lines(self.root)
                fixes_before = len(self.fix_commands())
                started = self.scratch / f"diff-started-{name}"
                folder = self.scratch / f"slowgit-{name}"
                folder.mkdir()
                real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
                (folder / "git").write_text(self.SLOW_DIFF.format(started=started, real=real))
                (folder / "git").chmod(0o755)
                env = self.apply_env()
                env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
                self.behaviour(sleep=2)
                run = self.start(self.plan_path, "--no-ledger", env=env)
                self.wait_until(lambda: len(self.fix_commands()) == fixes_before + 1, "the tool starting to fix")
                self.append("mod_a.py")  # saved while the tool works, on no site's line
                self.wait_until(started.exists, "the diff against HEAD starting", seconds=60)
                run.send_signal(getattr(signal, name))
                out, err = run.communicate(timeout=120)
                expected = dict(original)
                expected["mod_a.py"] = ("file", original["mod_a.py"][1], fixed(original["mod_a.py"][2]) + NOTE)
                self.assertEqual(tree_files(self.root), expected, out + err)  # the user's line is in the file; mod_b.py was put back
                self.assertEqual(log_lines(self.root), log_before)
                self.assertNotIn("restoration was verified", out)
                self.assertNotIn("Traceback", err)
                self.assertEqual(self.recovery_command(out)[3:], ["checkout", "HEAD", "--", "mod_a.py"])
                self.behaviour()


class ACommitThatLandsWhileGitReportsFailure(Running):
    def shim(self, on_commit):
        folder = self.scratch / "gitshim"
        folder.mkdir(exist_ok=True)
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(COMMIT_FAILS_SHIM.format(real=real, flag=self.scratch / "failed-once", on_commit=on_commit))
        (folder / "git").chmod(0o755)
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        return env

    def two_batches(self):
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={"unused": 2}))
        self.plan_path, self.plan_json = self.plan(self.root, "--max-sites", "2")
        self.assertEqual(len(self.plan_json["batches"]), 2)
        self.original = tree_files(self.root)
        self.log_before = log_lines(self.root)
        self.digest = self.digest_of(self.plan_path)

    def assert_the_commit_is_found_and_undone(self, out):
        self.assertEqual(len(log_lines(self.root)), len(self.log_before) + 1)  # the commit exists, and the second batch never started
        committed = log_lines(self.root)[0].split(" ")[0]
        state = self.state_of(self.root, self.plan_path)
        self.assertEqual([c["commit"] for c in state["commits"]], [committed])  # the state file knows it
        self.assertIsNone(state["intent"])
        self.assertNotIn("Nothing was committed, so there is nothing to undo", out)
        self.assertIn(f" undo {self.digest} --repo ", out)
        self.assertIn("1 commit made", out)
        dry = self.undo(self.digest, self.root, "--dry-run")
        self.assertEqual((dry.returncode, dry.stderr), (0, ""), dry.stdout)
        self.assertIn(committed[:12], dry.stdout)
        undone = self.undo(self.digest, self.root)
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        self.assertEqual(tree_files(self.root), self.original)  # whole-tree bytes are the plan's start again
        self.assertEqual(tree_of(self.root), tree_of(self.root, self.log_before[0].split(" ")[0]))
        self.assertEqual(status_of(self.root), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_is_made_while_git_exits_with_failure_is_recorded_so_undo_finds_it(self):
        self.two_batches()
        done = self.apply(self.plan_path, "--no-ledger", env=self.shim(COMMITS_THEN_FAILS))
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("git commit", done.stdout)
        self.assert_the_commit_is_found_and_undone(done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_is_made_while_git_runs_out_of_time_is_recorded_so_undo_finds_it(self):
        self.two_batches()
        run = subprocess.run([sys.executable, "-B", "-c", SHORT_GIT_TIMEOUT, str(FIXAPPLY), "apply", self.plan_path, "--yes-apply", "--run-tests",
                              "--no-ledger"], capture_output=True, text=True, env=self.shim(COMMITS_THEN_STALLS), timeout=120)
        self.assertEqual(run.returncode, 5, run.stdout + run.stderr)
        self.assertIn("did not finish within", run.stdout)
        self.assert_the_commit_is_found_and_undone(run.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_head_that_moved_to_somebody_elses_commit_keeps_the_marker_so_no_later_run_guesses(self):
        self.two_batches()
        foreign = f'"$real" -C "{self.root}" commit -q --allow-empty -m "somebody else committed"; exit 1'
        done = self.apply(self.plan_path, "--no-ledger", env=self.shim(foreign))
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertEqual(log_lines(self.root)[0].split(" ", 1)[1], "somebody else committed")
        state = self.state_of(self.root, self.plan_path)
        self.assertEqual(state["commits"], [])
        self.assertIsNotNone(state["intent"], "the marker was cleared while HEAD is not the commit the run started from")
        self.assertEqual(state["intent"]["parent"], self.log_before[0].split(" ")[0])
        before = self.snapshot(self.root)
        for done in (self.apply(self.plan_path, "--no-ledger"), self.undo(self.digest, self.root)):
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.snapshot(self.root), before)


class UndoLedgerNoteInACopy(ApplyCase):
    def applied(self, prefix):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        files = {f"{prefix}{name}": text for name, text in files.items()}
        files["README.md"] = "top\n"
        top = self.committed_repo(files)
        plan_path, plan = self.plan(str(Path(top, prefix.rstrip("/"))) if prefix else top, "--max-sites", "2")
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        return top, plan_path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_undo_with_a_ledger_note_in_a_copy_writes_into_the_copy_and_never_into_the_original(self):
        for prefix in ("", "pkg/"):
            with self.subTest(prefix or "top"):
                top, plan_path = self.applied(prefix)
                copy = self.scratch / f"copy{self.counter}"
                shutil.copytree(top, copy, symlinks=True)
                original = self.snapshot(top)  # every byte of the original, its log and its status, after the apply and before the undo
                done = self.undo(self.digest_of(plan_path), str(copy), "--ledger-note")
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
                self.assertIn("committed", done.stdout)
                self.assertNotIn("NOT updated", done.stdout)
                self.assertEqual(self.snapshot(top), original)  # not one byte of the original changed
                ledger = Path(copy, prefix, LEDGER_FILE).read_bytes()
                self.assertIn(b"fixes undone by fixapply.py", ledger)  # the note is in the copy's ledger
                self.assertNotIn(b"fixes undone by fixapply.py", Path(top, prefix, LEDGER_FILE).read_bytes())
                self.assertEqual(status_of(copy), "")  # and was committed there
                self.assertEqual(git(copy, "log", "-1", "--format=%s").stdout.decode().count("ledger"), 1)
                self.assertEqual(len(log_lines(copy)), len(original["log"]) + 3)  # two reverts and the note


REVERT_DRIFTS_SHIM = """#!/bin/sh
real="{real}"
for word in "$@"; do
  case "$word" in
    revert) sub=revert ;;
  esac
done
"$real" "$@"
code=$?
if [ "$sub" = revert ]; then
  echo "# drift after the revert" >> "{root}/mod_a.py"
  "$real" -C "{root}" commit -q -a --amend --no-edit
fi
exit $code
"""


class UndoIsChecked(Running):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_undo_whose_files_do_not_hold_their_earlier_contents_afterwards_says_so_and_exits_with_five(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        folder = self.scratch / "gitshim"
        folder.mkdir()
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(REVERT_DRIFTS_SHIM.format(real=real, root=root))
        (folder / "git").chmod(0o755)
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        done = self.undo(self.digest_of(plan_path), root, env=env)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("NOT VERIFIED", done.stdout)
        self.assertIn("mod_a.py", done.stdout)
        self.assertNotIn("Verified: every file", done.stdout)
        self.assertEqual(Path(root, "mod_a.py").read_bytes()[-len(b"# drift after the revert\n"):], b"# drift after the revert\n")  # the oracle: it does drift

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_undone_plan_is_used_up_and_applying_it_again_changes_nothing(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        self.assertEqual(self.undo(self.digest_of(plan_path), root).returncode, 0)
        before = self.snapshot(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("used up", done.stderr)
        self.assertEqual(self.snapshot(root), before)


class AnInterruptedUnitThatWasRestored(Running):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_unit_interrupted_by_a_signal_and_restored_still_makes_the_plan_unusable(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        run.terminate()
        out, err = run.communicate(timeout=120)
        self.assertEqual(run.returncode, 4, out + err)
        self.assertIn("restoration was verified", out)
        self.assertEqual(tree_files(self.root), self.original)
        self.go.write_text("x")  # the tests no longer wait
        again = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("not run past a failed batch", again.stderr)
        self.assertEqual(tree_files(self.root), self.original)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_unit_that_failed_for_its_own_reasons_still_makes_the_plan_unusable(self):
        self.two_modules()
        self.behaviour(exit=2)  # the tool fails: not an interruption
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.behaviour()
        again = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual(again.returncode, 2, again.stdout + again.stderr)
        self.assertIn("not run past a failed batch", again.stderr)


class AClosedStandardOutput(Running):
    def closed_after(self, prefix):
        self.two_modules()
        self.go.write_text("x")
        run = self.start(self.plan_path, "--no-ledger")
        for line in run.stdout:
            if line.startswith(prefix):
                break
        run.stdout.close()  # nobody is reading any more; the exit code is not part of what is promised
        run.wait(timeout=120)
        run.stderr.read()
        state = self.state_of(self.root, self.plan_path)
        self.assertIsNone(state["intent"])
        self.assertEqual(len(state["commits"]), len(log_lines(self.root)) - len(self.log_before))  # no commit is missing from the state file
        for name in ("mod_a.py", "mod_b.py"):
            self.assertNotIn(name, status_of(self.root))  # nothing is left half done in the tree
        return state

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_terminal_that_goes_away_before_the_first_unit_does_not_stop_the_run_and_it_ends_whole(self):
        """A progress line nobody reads no longer ends the run: it finishes its batch, commits it, and the state file has it."""
        state = self.closed_after("Baseline:")
        self.assertEqual(len(state["commits"]), 1)
        after = tree_files(self.root)
        for name in ("mod_a.py", "mod_b.py"):
            self.assertEqual(after[name][2], fixed(self.original[name][2]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_terminal_that_goes_away_after_a_commit_loses_no_commit_and_the_undo_command_still_reverts_it(self):
        state = self.closed_after("  committed ")
        self.assertEqual(len(state["commits"]), 1)
        done = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(tree_files(self.root), self.original)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_confirmation_does_not_promise_a_ledger_commit_for_a_ledger_git_does_not_track(self):
        files = self.standard_files(mod_a={"unused": 2})
        files[".gitignore"] = f"{LEDGER_DIR}/\n"
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        done = self.apply(plan_path, flags=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not track", done.stdout)  # the ledger may be ignored: then the note is written and nothing is committed for it


class TheLimitIsSaidBeforeAnythingRuns(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_apply_command_says_the_check_is_best_effort_before_the_baseline_and_before_the_tool_runs(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        lines = done.stdout.splitlines()
        sentence = 'Do not edit the batch files while the fixes run: the check for an edit to the lines a fix changes is best effort, not a guarantee.'
        self.assertEqual(lines.count(sentence), 1)
        self.assertLess(lines.index(sentence), next(i for i, line in enumerate(lines) if line.startswith("Baseline:")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_refusal_to_run_without_consent_also_shows_it(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}))
        plan_path, _ = self.plan(root)
        done = self.apply(plan_path, flags=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn('Do not edit the batch files while the fixes run: the check for an edit to the lines a fix changes is best effort, not a guarantee.', done.stdout.splitlines())


class ACraftedMarker(Running):
    """A marker is a file inside .git, so this is no boundary; it is a clean message, not a traceback, for whatever it holds."""

    def killed_run(self):
        self.two_modules()
        run = self.start(self.plan_path, "--no-ledger")
        self.wait_for(self.signalled)
        os.kill(run.pid, signal.SIGKILL)
        run.communicate(timeout=30)
        self.go.write_text("x")
        self.assertTrue(self.wait_gone(int(self.signalled.read_text())))
        self.state_path = git_dir_of(self.root) / STATE_FOLDER / f"{self.digest_of(self.plan_path)}.json"
        self.pristine = json.loads(self.state_path.read_text())

    def craft(self, change):
        """The state the killed run left, with its marker replaced by `change` (a function of a copy of the marker, or a value)."""
        state = json.loads(json.dumps(self.pristine))
        state["intent"] = change(state["intent"]) if callable(change) else change
        self.state_path.write_text(json.dumps(state))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_marker_with_a_huge_process_group_or_fields_of_the_wrong_type_is_refused_cleanly_by_apply_and_undo(self):
        def set_(**fields):
            def change(intent):
                intent.update(fields)
                return intent
            return change
        cases = {"a huge process group": set_(pgid=2 ** 80), "a negative process group": set_(pgid=-5), "a text process group": set_(pgid="1"),
                 "a marker that is a list": ["x"], "a marker that is text": "x", "files that are not a list": set_(files=5),
                 "files that are not text": set_(files=[1, 2]), "before a list": set_(before=[1]), "written a number": set_(written=7),
                 "a label that is a number": set_(label=3), "a stage that is a list": set_(stage=[]), "a subject that is a number": set_(subject=9),
                 "sites that are not a list": set_(sites="a:1"), "tested_by a list": set_(tested_by=[])}
        self.killed_run()
        for label, change in cases.items():
            with self.subTest(label):
                self.craft(change)
                before = self.snapshot(self.root)
                for done in (self.apply(self.plan_path, "--no-ledger"), self.undo(self.digest_of(self.plan_path), self.root),
                             self.undo(self.digest_of(self.plan_path), self.root, "--dry-run")):
                    self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
                    self.assertIn("marker", done.stderr)
                self.assertEqual(self.snapshot(self.root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_label_with_escape_sequences_reaches_the_terminal_spelled_out_not_as_it_is(self):
        self.killed_run()

        def change(intent):
            intent["label"] = "batch \x1b[2J\x1b]0;owned\x07"
            return intent
        self.craft(change)
        for done in (self.apply(self.plan_path, "--no-ledger"), self.undo(self.digest_of(self.plan_path), self.root)):
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertNotIn("\x1b", done.stderr + done.stdout)
            self.assertNotIn("\x07", done.stderr + done.stdout)
            self.assertIn("was killed", done.stderr)


if __name__ == "__main__":
    unittest.main()
