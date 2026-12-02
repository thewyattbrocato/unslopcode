"""Ledger commands that run at the same time do not lose each other's decisions.

`set`, `waive` and `migrate` read the ledger, change it and write it back. Without a lock two of them that overlap both
read the old file, and the one that writes last drops the other's change. The first two tests start many real `ledger.py`
processes at once and check that every decision is in the ledger afterwards; the oracle is the list of ids and statuses
written out by hand here. The rest check what the lock is: held while a command works, released after it, never left
behind, and never a reason for a stuck or a read-only command.

Every test here is agent-written.
"""
import contextlib
import errno
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers
import _config
import ledger
import miniyaml
import samples

SCRIPT = helpers.SKILL / "scripts" / "ledger.py"
PROCESSES = 16
FIELDS = {k: v for k, v in samples.rule().items() if k not in ("id", "version", "decision", "history", "status", "counts")}


# Each child loads the ledger code, says it is ready, waits for the gate file, then runs the command with ledger.main, which is
# what `python3 ledger.py` calls. Nothing starts working before every child is ready, so the commands overlap fully.
CHILD = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
import ledger
open(sys.argv[2] + "." + str(os.getpid()), "w").close()
while not os.path.exists(sys.argv[2]):
    time.sleep(0.0005)
sys.exit(ledger.main(sys.argv[3:]))
"""


def ids(count):
    return [f"py-par-{number:03d}" for number in range(count)]


class Workspace(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"

    def seed(self, *rules):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(ledger.dumps(samples.ledger(*rules)), encoding="utf-8")

    def together(self, commands):
        """Run the commands (argument lists) all at the same moment; return each one's (exit status, stderr), in order."""
        gate = self.dir / "gate"
        running = [subprocess.Popen([sys.executable, "-B", "-c", CHILD, str(SCRIPT.parent), str(gate), "--file", str(self.path), *argv],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for argv in commands]
        deadline = time.monotonic() + 120
        while len(list(self.dir.glob("gate.*"))) < len(running) and time.monotonic() < deadline:
            time.sleep(0.01)
        gate.write_text("", encoding="utf-8")
        return [(process.wait(), process.communicate()[1]) for process in running]

    def run_in_process(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ledger.main(["--file", str(self.path), *argv])
        return code, out.getvalue(), err.getvalue()

    def folder(self):
        return sorted(os.listdir(self.path.parent)) if self.path.parent.exists() else []


class SimultaneousCommands(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_many_sets_at_once_each_keep_their_new_rule(self):
        self.seed(samples.rule())
        files = []
        for rule_id in ids(PROCESSES):
            files.append(self.dir / f"{rule_id}.yaml")
            files[-1].write_text(miniyaml.dumps({**FIELDS, "id": rule_id}), encoding="utf-8")
        results = self.together([["set", rule_id, "accepted", "--rule", str(file)] for rule_id, file in zip(ids(PROCESSES), files)])
        self.assertEqual(results, [(0, "")] * PROCESSES)
        data = ledger.load_valid(self.path)
        self.assertEqual([rule["id"] for rule in data["rules"]], sorted(["py-err-001", *ids(PROCESSES)]))
        for rule in data["rules"]:
            if rule["id"] != "py-err-001":
                self.assertEqual((rule["status"], rule["counts"]["accepted"], len(rule["history"])), ("accepted", 1, 1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_many_sets_at_once_on_rules_already_there_each_keep_their_decision(self):
        self.seed(*[samples.rule(id=rule_id) for rule_id in ids(PROCESSES)])
        results = self.together([["set", rule_id, "skipped", "--date", "2026-12-01"] for rule_id in ids(PROCESSES)])
        self.assertEqual(results, [(0, "")] * PROCESSES)
        data = ledger.load_valid(self.path)
        self.assertEqual([(rule["id"], rule["status"]) for rule in data["rules"]], [(rule_id, "skipped") for rule_id in ids(PROCESSES)])


class TheLock(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_is_left_behind_after_a_command_that_works_or_one_that_is_refused(self):
        self.seed(samples.rule())
        for argv in (("set", "py-err-001", "skipped"), ("set", "py-err-001", "no-such-status"), ("set", "py-new-001", "accepted")):
            with self.subTest(argv):
                self.run_in_process(*argv)
                self.assertEqual(self.folder(), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_lock_file_a_dead_command_left_behind_does_not_block_the_next_one(self):
        self.seed(samples.rule())
        (self.path.parent / "rules.yaml.lock").write_text("", encoding="utf-8")
        code, out, err = self.run_in_process("set", "py-err-001", "skipped")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.folder(), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_writer_waits_for_the_first_and_is_refused_when_the_wait_runs_out(self):
        self.seed(samples.rule())
        with ledger.locked(self.path):
            with self.assertRaises(ledger.LedgerError) as caught:
                with ledger.locked(self.path, wait=0.2):
                    self.fail("the lock was given to a second writer")
            self.assertIn("another ledger command", str(caught.exception))
            with mock.patch.object(ledger, "LOCK_WAIT_SECONDS", 0.2):
                code, out, err = self.run_in_process("set", "py-err-001", "skipped")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("another ledger command", err)
        self.assertEqual(ledger.load_valid(self.path)["rules"][0]["status"], "accepted", "the refused command wrote nothing")
        with ledger.locked(self.path, wait=0.2):
            pass

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_command_that_only_reads_never_waits_for_the_lock(self):
        self.seed(samples.rule())
        with ledger.locked(self.path):
            with mock.patch.object(ledger, "LOCK_WAIT_SECONDS", 0.2):
                for argv in (("validate",), ("get", "py-err-001", "status")):
                    with self.subTest(argv):
                        code, out, err = self.run_in_process(*argv)
                        self.assertEqual((code, err), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_migrate_and_waive_take_the_lock_and_a_dry_run_does_not(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v1_ledger()), encoding="utf-8")
        with ledger.locked(self.path):
            with mock.patch.object(ledger, "LOCK_WAIT_SECONDS", 0.2):
                code, out, err = self.run_in_process("migrate", "--dry-run")
                self.assertEqual((code, err), (0, ""))
                code, out, err = self.run_in_process("migrate")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("another ledger command", err)
                code, out, err = self.run_in_process("waive", "py-err-001", "--owner", "a team", "--reason", "later",
                                                     "--expiry", "2099-01-01")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("another ledger command", err)
        code, out, err = self.run_in_process("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.folder(), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "a superuser can write to a read-only folder")
    def test_migrate_of_a_ledger_already_current_works_in_a_read_only_folder(self):
        self.seed(samples.rule())
        self.path.parent.chmod(0o555)
        self.addCleanup(self.path.parent.chmod, 0o755)
        code, out, err = self.run_in_process("migrate")
        self.assertEqual((code, out, err), (0, f"already at {_config.SCHEMA_FORMAT}; nothing to do\n", ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_system_that_cannot_lock_still_gets_its_decision_recorded(self):
        self.seed(samples.rule())
        with mock.patch.object(ledger, "_WHOLE_FILE_LOCK", side_effect=OSError(errno.ENOLCK, "No locks available")):
            code, out, err = self.run_in_process("set", "py-err-001", "skipped")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(ledger.load_valid(self.path)["rules"][0]["status"], "skipped")
        self.assertEqual(self.folder(), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_first_ledger_is_written_with_no_lock_left(self):
        self.assertFalse(self.path.parent.exists())
        rule_file = self.dir / "rule.yaml"
        rule_file.write_text(miniyaml.dumps({**FIELDS, "id": "py-err-001"}), encoding="utf-8")
        code, out, err = self.run_in_process("set", "py-err-001", "accepted", "--rule", str(rule_file))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.folder(), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refused_first_command_leaves_no_folder_behind(self):
        self.assertFalse(self.path.parent.exists())
        for argv in (("set", "py-new-001", "no-such-status"),
                     ("waive", "py-new-001", "--owner", "a team", "--reason", "later", "--expiry", "2099-01-01")):
            with self.subTest(argv):
                code, out, err = self.run_in_process(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertNotEqual(err, "")
                self.assertFalse(self.path.parent.exists())


class FirstWritersAtOnce(Workspace):
    ROUNDS = 8
    WRITERS = 4

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_first_sets_started_together_in_a_fresh_repo_each_keep_their_decision(self):
        for number in range(self.ROUNDS):
            with self.subTest(round=number):
                scratch = tempfile.TemporaryDirectory()
                self.addCleanup(scratch.cleanup)
                self.dir = Path(scratch.name)
                self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
                files = []
                for rule_id in ids(self.WRITERS):
                    files.append(self.dir / f"{rule_id}.yaml")
                    files[-1].write_text(miniyaml.dumps({**FIELDS, "id": rule_id}), encoding="utf-8")
                self.assertFalse(self.path.parent.exists())
                results = self.together([["set", rule_id, "accepted", "--rule", str(file)]
                                         for rule_id, file in zip(ids(self.WRITERS), files)])
                self.assertEqual(results, [(0, "")] * self.WRITERS)
                self.assertEqual([rule["id"] for rule in ledger.load_valid(self.path)["rules"]], ids(self.WRITERS))
                self.assertEqual(self.folder(), ["rules.yaml"])


if __name__ == "__main__":
    unittest.main()
