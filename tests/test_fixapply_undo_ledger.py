"""The ledger note is a record, not a fix: undo reverts the plan's code commits only, so the ledger's later life never stops it.

Oracles: plain git (the log, `git show`, the revert commits' own "This reverts commit" lines, git's status) and the files themselves.
The tests never read fixapply.py's state to decide what was right.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import re
import shutil
import unittest
from pathlib import Path

from fixapply_support import LEDGER_DIR, LEDGER_FILE
from fixapply_support import ApplyCase, RULE, git, log_lines, status_of, tree_files
from test_fixapply_places import GIT_SHIM
import ledger


def files_of(root, sha):
    return git(root, "show", "--name-only", "--format=", sha).stdout.decode().split()


class Applied(ApplyCase):
    def applied(self):
        self.root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        self.plan_path, _ = self.plan(self.root, "--max-sites", "2")
        self.original = tree_files(self.root)
        self.before_log = log_lines(self.root)
        done = self.apply(self.plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.ledger_path = Path(self.root, LEDGER_DIR, "rules.yaml")
        made = log_lines(self.root)[: len(log_lines(self.root)) - len(self.before_log)]
        self.assertEqual(len(made), 3, made)  # two batches and the note
        return made

    def later_ledger_commit(self, summary="the next rule was decided"):
        ledger.save(self.ledger_path, ledger.note_event(ledger.load_valid(self.ledger_path), RULE, "2030-01-02", summary))
        git(self.root, "commit", "-q", "-am", "ledger: record the next decision")


class UndoAfterLedgerWork(Applied):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_later_commit_that_edits_the_ledger_does_not_stop_the_undo_and_the_ledger_keeps_its_edit(self):
        self.applied()
        self.later_ledger_commit()
        kept = self.ledger_path.read_bytes()
        done = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("Verified", done.stdout)
        after = tree_files(self.root)
        for name, value in self.original.items():
            if name != LEDGER_FILE:
                self.assertEqual(after[name], value, name)  # every code file is back byte for byte
        self.assertEqual(self.ledger_path.read_bytes(), kept)  # the ledger holds the note and the later decision, untouched by the undo
        self.assertIn(b"the next rule was decided", kept)
        self.assertEqual(status_of(self.root), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_undo_reverts_exactly_the_code_commits_and_never_the_note_commit(self):
        made = self.applied()
        note_sha = next(sha for sha, subject in map(lambda line: line.split(" ", 1), made) if "ledger note" in subject)
        batch_shas = [sha for sha, subject in map(lambda line: line.split(" ", 1), made) if "ledger note" not in subject]
        self.assertEqual(len(batch_shas), 2)
        self.assertEqual(files_of(self.root, note_sha), [LEDGER_FILE])
        done = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        log = log_lines(self.root)
        new = log[: len(log) - len(self.before_log) - len(made)]
        self.assertEqual(len(new), 2, new)
        reverted = []
        for line in new:
            sha = line.split(" ", 1)[0]
            self.assertIn("Revert", line)
            reverted += re.findall(r"This reverts commit ([0-9a-f]{40})", git(self.root, "show", "-s", "--format=%B", sha).stdout.decode())
        self.assertEqual(reverted, list(reversed(batch_shas)))  # exactly the two batches; the log lists the revert made last first
        self.assertNotIn(note_sha, reverted)
        self.assertIn(note_sha, [line.split(" ", 1)[0] for line in log])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_later_commit_that_edits_a_code_file_still_refuses_and_names_that_file_and_not_the_ledger(self):
        self.applied()
        self.later_ledger_commit()
        Path(self.root, "mod_a.py").write_text(Path(self.root, "mod_a.py").read_text() + "# later work\n")
        git(self.root, "commit", "-q", "-am", "later work on a batch file")
        before = self.snapshot(self.root)
        done = self.undo(self.digest_of(self.plan_path), self.root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("later commits changed mod_a.py", done.stderr)
        self.assertNotIn(LEDGER_FILE, done.stderr)
        self.assertIn("revert by hand", done.stderr)
        self.assertEqual(self.snapshot(self.root), before)
        self.assertEqual(status_of(self.root), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dry_run_lists_the_batches_and_not_the_note(self):
        self.applied()
        self.later_ledger_commit()
        before = self.snapshot(self.root)
        done = self.undo(self.digest_of(self.plan_path), self.root, "--dry-run")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("would revert 2 commits", done.stdout)
        self.assertNotIn("ledger note", done.stdout)
        self.assertEqual(self.snapshot(self.root), before)


class ConflictingRevert(Applied):
    def shim_dir(self, on_revert):
        folder = self.scratch / "gitshim"
        folder.mkdir(exist_ok=True)
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(GIT_SHIM.format(real=real, on_commit=":", on_revert=on_revert))
        (folder / "git").chmod(0o755)
        return folder


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_revert_that_conflicts_is_aborted_cleanly_and_the_batch_and_the_file_are_named(self):
        made = self.applied()
        newest_batch = next(sha for sha, subject in map(lambda line: line.split(" ", 1), made) if "ledger note" not in subject)
        name = files_of(self.root, newest_batch)[0]
        marker = self.scratch / "conflicted-once"
        sneak = (f'[ -e "{marker}" ] || {{ touch "{marker}"; echo "something else entirely" > "{self.root}/{name}"; '
                 f'"$real" -C "{self.root}" -c user.name=t -c user.email=t@example.com commit -q --no-verify -am "edit that conflicts"; }}')
        folder = self.shim_dir(sneak)
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        done = self.undo(self.digest_of(self.plan_path), self.root, env=env)
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("STOPPED after 0 of 2 reverts", done.stdout)
        self.assertIn(name, done.stdout)
        self.assertIn("batch 2 of 2", done.stdout)
        self.assertIn("git revert ", done.stdout.split("To revert the rest by hand")[-1])
        self.assertEqual(status_of(self.root), "")  # nothing half merged is left in the tree
        self.assertEqual(git(self.root, "rev-parse", "-q", "--verify", "REVERT_HEAD", check=False).returncode, 1)
        self.assertEqual(Path(self.root, name).read_text(), "something else entirely\n")  # the conflicting edit is the user's own and is untouched


if __name__ == "__main__":
    unittest.main()
