"""Sites the plan lists one at a time, the ledger note, and the lock that keeps two runs apart."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import subprocess
import sys
import time
import unittest
from pathlib import Path

from fixapply_support import LEDGER_DIR, LEDGER_FILE
from _config import NAME
from fixapply_support import (ApplyCase, FIXAPPLY, RULE, fixed, git, log_lines, module_text, test_module, tree_files)
import ledger


class OneAtATime(ApplyCase):
    def build(self, **extra):
        files = self.standard_files(mod_a={"unused": 2})
        files["solo.py"] = module_text("solo")  # no test names or imports it: its two sites are one at a time
        files.update(extra)
        self.root = self.committed_repo(files)
        self.plan_path, self.plan_json = self.plan(self.root)
        self.solo = sorted(s["line"] for s in self.plan_json["one_at_a_time"] if s["file"] == "solo.py")
        self.original = tree_files(self.root)
        return self.root

    def sites(self, *lines):
        return [f"--site=solo.py:{line}" for line in lines]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_named_with_every_safe_site_of_its_file_gets_its_own_commit_and_runs_the_tests_before_and_after(self):
        self.build()
        self.assertEqual(len(self.solo), 2)
        done = self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.runs_logged(), 2)  # the baseline and the run after
        self.assertEqual(log_lines(self.root)[0].split(" ", 1)[1], f"{NAME}({RULE}): one-at-a-time fix, 2 sites in 1 file")
        self.assertEqual(tree_files(self.root)["solo.py"][2], fixed(self.original["solo.py"][2]))
        self.assertEqual(tree_files(self.root)["mod_a.py"], self.original["mod_a.py"])
        self.assertIn("fixed on their own because no test is known to run them", done.stdout)
        self.assertNotIn("only by the plan's file-name and import hint", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_naming_only_some_of_a_files_safe_sites_is_refused_because_the_tool_fixes_the_whole_file(self):
        self.build()
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, *self.sites(self.solo[0]), "--no-ledger")
        self.assertEqual(done.returncode, 2)
        self.assertIn("name all of them", done.stderr)
        self.assertIn(f"solo.py:{self.solo[1]}", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assert_untouched(self.root, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_batched_site_an_unknown_site_and_a_malformed_site_are_refused(self):
        self.build()
        batched = next(s for b in self.plan_json["batches"] for s in b["sites"])
        for text in (f"--site={batched['file']}:{batched['line']}", "--site=nofile.py:1", "--site=solo.py", "--site=solo.py:x", "--site=:3", "--site=solo.py:0"):
            with self.subTest(text):
                before = self.snapshot(self.root)
                done = self.apply(self.plan_path, text, "--no-ledger")
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertEqual(self.fix_commands(), [])
                self.assert_untouched(self.root, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_batches_then_a_site_then_one_undo_for_all_of_it(self):
        self.build()
        commits_before = len(log_lines(self.root))
        self.assertEqual(self.apply(self.plan_path, "--no-ledger").returncode, 0)
        done = self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(log_lines(self.root)), commits_before + 2)  # one commit for the batch, one for the site
        state = self.state_of(self.root, self.plan_path)
        self.assertEqual([c["kind"] for c in state["commits"]], ["batch", "site"])
        undone = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        self.assertEqual(tree_files(self.root), self.original)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_first_then_the_batches_applies_both(self):
        self.build()
        self.assertEqual(self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger").returncode, 0)
        done = self.apply(self.plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        after = tree_files(self.root)
        self.assertEqual(after["solo.py"][2], fixed(self.original["solo.py"][2]))
        self.assertEqual(after["mod_a.py"][2], fixed(self.original["mod_a.py"][2]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_that_was_already_fixed_by_an_earlier_call_is_refused(self):
        self.build()
        self.assertEqual(self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger").returncode, 0)
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger")
        self.assertEqual(done.returncode, 2)
        self.assertIn("already fixed", done.stderr)
        self.assert_untouched(self.root, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_note_is_committed_by_the_call_itself_so_the_next_call_and_the_undo_need_nothing_from_the_user(self):
        self.build()
        ledger_path = Path(self.root, LEDGER_DIR, "rules.yaml")
        summaries = lambda: [h["summary"] for h in ledger.find_rule(ledger.load_valid(ledger_path), RULE)["history"]]
        fixture_history = summaries()
        first = self.apply(self.plan_path)
        self.assertEqual((first.returncode, first.stderr), (0, ""), first.stdout)
        self.assertEqual(git(self.root, "status", "--porcelain").stdout, b"")  # the note is in a commit, not left in the tree
        self.assertEqual(len(log_lines(self.root)), 3)  # the fixture, the batch and the note
        second = self.apply(self.plan_path, *self.sites(*self.solo))  # nothing was committed by hand in between
        self.assertEqual((second.returncode, second.stderr), (0, ""), second.stdout)
        self.assertEqual(git(self.root, "status", "--porcelain").stdout, b"")
        self.assertEqual(len(log_lines(self.root)), 5)
        self.assertEqual(sum(n.startswith("fixes applied by fixapply.py") for n in summaries()), 2, summaries())
        with_notes = summaries()
        undone = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        after = tree_files(self.root)
        self.assertEqual({k: v for k, v in after.items() if k != LEDGER_FILE}, {k: v for k, v in self.original.items() if k != LEDGER_FILE})
        self.assertEqual(summaries(), with_notes)  # both applied notes are records and stay; the undo adds none unless asked
        self.assertEqual(with_notes[: len(fixture_history)], fixture_history)
        self.assertEqual(git(self.root, "status", "--porcelain").stdout, b"")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_sites_in_two_files_in_one_call_are_refused_with_a_message_that_says_one_file_per_call(self):
        self.build(**{"duo.py": module_text("duo")})
        names = {s["file"] for s in self.plan_json["one_at_a_time"]}
        self.assertEqual(names, {"solo.py", "duo.py"})
        args = [f"--site={s['file']}:{s['line']}" for s in self.plan_json["one_at_a_time"]]
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path, *args, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("one file", done.stderr)
        self.assertNotIn("does not match the tool", done.stderr)
        self.assertEqual(self.fix_commands(), [])
        self.assert_untouched(self.root, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_named_twice_counts_once_in_the_commit_the_state_and_the_summary(self):
        self.build()
        args = self.sites(self.solo[0], self.solo[0], self.solo[1])
        done = self.apply(self.plan_path, *args, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(log_lines(self.root)[0].split(" ", 1)[1], f"{NAME}({RULE}): one-at-a-time fix, 2 sites in 1 file")
        self.assertEqual(self.state_of(self.root, self.plan_path)["commits"][-1]["sites"], [f"solo.py:{n}" for n in self.solo])
        self.assertEqual(done.stdout.count(f"solo.py:{self.solo[0]}: "), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_one_at_a_time_fix_is_not_reported_as_covered_by_the_tests(self):
        self.build()
        done = self.apply(self.plan_path, *self.sites(*self.solo), "--no-ledger")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        row = next(line for line in done.stdout.splitlines() if line.strip().startswith("one-at-a-time ") and "committed" in line)
        self.assertIn("pass*", row)
        self.assertIn("* ", done.stdout)
        message = git(self.root, "log", "-1", "--format=%B").stdout.decode()
        self.assertNotIn("The tests passed before and after", message)
        self.assertIn("no test is known to run", message)


class LedgerNote(ApplyCase):
    def setUp(self):
        super().setUp()
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        self.plan_path, _ = self.plan(self.root, "--max-sites", "2")
        self.ledger_path = Path(self.root, LEDGER_DIR, "rules.yaml")
        self.before = ledger.load_valid(self.ledger_path)

    def rule(self, data):
        return ledger.find_rule(data, RULE)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dated_note_is_added_to_the_rules_history_and_no_decision_or_count_moves(self):
        done = self.apply(self.plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        after = ledger.load_valid(self.ledger_path)
        before_rule, after_rule = self.rule(self.before), self.rule(after)
        self.assertEqual(len(after_rule["history"]), len(before_rule["history"]) + 1)
        note = after_rule["history"][-1]["summary"]
        self.assertTrue(note.startswith("fixes applied by fixapply.py: 2 commits, 4 sites"), note)
        for field in ("status", "decision", "counts", "version", "tier"):
            self.assertEqual(after_rule[field], before_rule[field], field)
        self.assertEqual({k: v for k, v in after.items() if k != "rules"}, {k: v for k, v in self.before.items() if k != "rules"})
        checked = subprocess.run([sys.executable, "-B", str(FIXAPPLY.with_name("ledger.py")), "--file", str(self.ledger_path), "validate"],
                                 capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_ledger_leaves_the_ledger_file_byte_for_byte_alone(self):
        original = self.ledger_path.read_bytes()
        self.assertEqual(self.apply(self.plan_path, "--no-ledger").returncode, 0)
        self.assertEqual(self.ledger_path.read_bytes(), original)
        self.assertEqual(git(self.root, "status", "--porcelain").stdout, b"")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_committed_means_no_note(self):
        Path(self.root, "tests", "test_mod_a.py").write_text(test_module("mod_a", None, "        self.assertIn('# UNUSED mod_a 0', open('mod_a.py').read())\n"))
        git(self.root, "commit", "-q", "-am", "tests that break after the fix")
        plan_path, _ = self.plan(self.root, name="red.json")
        original = self.ledger_path.read_bytes()
        done = self.apply(plan_path)
        self.assertEqual(done.returncode, 4)
        self.assertEqual(self.ledger_path.read_bytes(), original)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_adds_its_own_note(self):
        self.assertEqual(self.apply(self.plan_path).returncode, 0)
        done = self.undo(self.digest_of(self.plan_path), self.root, "--ledger-note")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        notes = [h["summary"] for h in self.rule(ledger.load_valid(self.ledger_path))["history"]]
        self.assertTrue(notes[-1].startswith("fixes undone by fixapply.py: 2 commits reverted"), notes)  # the two batches; the note's own commit is not reverted
        self.assertTrue(any(n.startswith("fixes applied by fixapply.py") for n in notes), notes)  # the applied note is a record and stays


class LedgerEdges(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_git_does_not_track_gets_the_note_and_no_commit(self):
        files = self.standard_files(mod_a={"unused": 2})
        files[".gitignore"] = f"{LEDGER_DIR}/\n"
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        ledger_path = Path(root, LEDGER_DIR, "rules.yaml")
        before = len(ledger.find_rule(ledger.load_valid(ledger_path), RULE)["history"])
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(ledger.find_rule(ledger.load_valid(ledger_path), RULE)["history"]), before + 1)
        self.assertEqual(len(log_lines(root)), 1 + 1)  # the batch only
        self.assertIn("not tracked by git", done.stdout)
        self.assertEqual(git(root, "status", "--porcelain").stdout, b"")


class LedgerRewrite(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_the_note_would_rewrite_beyond_adding_lines_gets_no_note_and_is_put_back_exactly(self):
        files = self.standard_files(mod_a={"unused": 2})
        files[LEDGER_FILE] = files[LEDGER_FILE].replace("      note: x\n", '      note: "x"\n')  # valid, but not the form the ledger writes
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        original = Path(root, LEDGER_FILE).read_bytes()
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)  # the fixes stand
        self.assertIn("Ledger: NOT updated", done.stdout)
        self.assertIn("a note only adds lines", done.stdout)
        self.assertEqual(Path(root, LEDGER_FILE).read_bytes(), original)
        self.assertEqual(len(log_lines(root)), 1 + 1)
        self.assertEqual(git(root, "status", "--porcelain").stdout, b"")


class Lock(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_run_on_the_same_repository_is_refused_while_the_first_holds_the_lock_and_changes_nothing(self):
        signal = self.scratch / "first-is-testing"
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        slow = (f"        if '# UNUSED mod_a 0' in open('mod_a.py').read():\n            import time\n"
                f"            open({str(signal)!r}, 'w').write('x')\n            time.sleep(6)\n")
        files["tests/test_mod_b.py"] = test_module("mod_b", None, slow)
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        first = subprocess.Popen([sys.executable, "-B", str(FIXAPPLY), "apply", plan_path, "--yes-apply", "--run-tests", "--no-ledger"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.apply_env())
        try:
            for _ in range(200):
                if signal.exists():
                    break
                time.sleep(0.1)
            self.assertTrue(signal.exists(), "the first run never reached its baseline tests")
            before = self.snapshot(root)
            second = self.apply(plan_path, "--no-ledger")
            self.assertEqual(second.returncode, 2, second.stdout + second.stderr)
            self.assertIn("another fixapply.py is running", second.stderr)
            self.assertEqual(self.snapshot(root), before)
            undo = self.undo(self.digest_of(plan_path), root)
            self.assertEqual(undo.returncode, 2)
        finally:
            out, err = first.communicate(timeout=120)
        self.assertEqual((first.returncode, err), (0, ""), out)
        self.assertEqual(len(log_lines(root)), 2)


if __name__ == "__main__":
    unittest.main()
