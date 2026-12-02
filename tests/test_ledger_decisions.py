"""What counts as one decision, and the checks that keep the counts honest.

Every test drives the real ledger.py command line as a subprocess on a ledger file in a temporary
directory, and compares with expectations written out by hand in this file.
"""
import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SKILL
import _config
import ledger
import miniyaml
import samples
from samples import counts, ledger as make_ledger, rule

SCRIPT = SKILL / "scripts" / "ledger.py"
FIELDS = {k: v for k, v in rule().items() if k not in ("id", "version", "decision", "history", "status", "counts")}


class Workspace(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.rule_file = self.dir / "rule.yaml"
        self.rule_file.write_text(miniyaml.dumps(FIELDS), encoding="utf-8")

    def cli(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--file", str(self.path), *argv], capture_output=True, text=True,
        )

    def set(self, status, *flags, date="2026-12-01"):
        first = not self.path.exists()
        extra = ["--rule", str(self.rule_file)] if first else []
        result = self.cli("set", "py-err-001", status, "--date", date, *flags, *extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def entry(self):
        return ledger.load(self.path)["rules"][0]

    def plant(self, **overrides):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(ledger.dumps(make_ledger(rule(**overrides))), encoding="utf-8")


class ReclassifyingASkipIsNotANewDecision(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_review_sequence_counts_each_decision_once(self):
        steps = [
            # (status, flags, accepted, skipped, deferred, deviations)
            ("accepted", [], 1, 0, 0, 0),
            ("skipped", [], 1, 1, 0, 0),
            ("accepted", [], 2, 1, 0, 0),
            ("accepted", ["--note", "again"], 2, 1, 0, 0),
            ("deferred", ["--revisit-after", "2027-01-01"], 2, 1, 1, 0),
            ("deferred", ["--revisit-after", "2027-02-01"], 2, 1, 1, 0),
            ("proposed", [], 2, 1, 1, 0),
            ("accepted", [], 3, 1, 1, 0),
            ("skipped", ["--deviation", "x"], 3, 2, 1, 1),
            ("skipped", [], 3, 2, 1, 1),
            ("skipped", ["--deviation", "y"], 3, 2, 1, 1),
            ("skipped", ["--deviation", "z"], 3, 2, 1, 1),
            ("accepted", [], 4, 2, 1, 1),
            ("skipped", [], 4, 3, 1, 1),
            ("skipped", ["--deviation", "w"], 4, 3, 1, 2),
        ]
        for number, (status, flags, accepted, skipped, deferred, deviations) in enumerate(steps, 1):
            self.set(status, *flags, date=f"2026-12-{number:02d}")
            with self.subTest(step=number, status=status, flags=flags):
                self.assertEqual(self.entry()["counts"], counts(accepted, skipped, deferred, deviations))
        self.assertEqual(self.cli("validate").returncode, 0)
        self.assertEqual(
            [item["summary"] for item in self.entry()["history"]],
            [
                "added as accepted",
                "status accepted -> skipped",
                "status skipped -> accepted",
                "status accepted -> deferred",
                "status deferred -> proposed",
                "status proposed -> accepted",
                "status accepted -> skipped (deviation)",
                "status skipped (deviation) -> skipped",
                "status skipped -> skipped (deviation)",
                "status skipped (deviation) -> accepted",
                "status accepted -> skipped",
                "status skipped -> skipped (deviation)",
            ],
        )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plain_skip_then_a_deviation_then_a_plain_skip_is_one_skip_and_one_deviation(self):
        self.set("skipped")
        for flags in (["--deviation", "our own wrapper"], ["--note", "plain again"]):
            self.set("skipped", *flags)
            self.assertEqual(self.entry()["counts"], counts(skipped=1, deviations=1))
            self.assertEqual(self.cli("validate").returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_floor_for_skipped_ignores_a_change_that_only_adds_or_drops_the_reason(self):
        self.plant(
            status="skipped", decision={"date": "2026-12-03"}, counts=counts(skipped=1, deviations=1),
            history=[
                {"date": "2026-12-01", "summary": "added as skipped"},
                {"date": "2026-12-02", "summary": "status skipped -> skipped (deviation)"},
                {"date": "2026-12-03", "summary": "status skipped (deviation) -> skipped"},
            ],
        )
        self.assertEqual(self.cli("validate").returncode, 0)
        self.plant(
            status="skipped", decision={"date": "2026-12-03"}, counts=counts(skipped=0, deviations=1),
            history=[
                {"date": "2026-12-01", "summary": "added as skipped"},
                {"date": "2026-12-02", "summary": "status skipped -> skipped (deviation)"},
            ],
        )
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("counts.skipped: 0, but the history and current status show at least 1", result.stderr)


class TheHistoryFloorUnderDeviations(Workspace):
    DECISION = {"date": "2026-12-01", "note": "kept"}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_history_that_shows_a_deviation_needs_a_deviation_count_even_when_the_decision_no_longer_has_one(self):
        history = [{"date": "2026-12-01", "summary": "added as skipped (deviation)"}]
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(skipped=1, deviations=0))
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("counts.deviations: 0, but the history and current status show at least 1", result.stderr)
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(skipped=1, deviations=1))
        self.assertEqual(self.cli("validate").returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_that_was_added_after_a_plain_skip_also_needs_its_count(self):
        history = [
            {"date": "2026-12-01", "summary": "added as skipped"},
            {"date": "2026-12-02", "summary": "status skipped -> skipped (deviation)"},
        ]
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(skipped=1, deviations=0))
        self.assertEqual(self.cli("validate").returncode, 1)
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(skipped=1, deviations=1))
        self.assertEqual(self.cli("validate").returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_deviations_on_two_separate_skips_need_two(self):
        history = [
            {"date": "2026-12-01", "summary": "added as skipped (deviation)"},
            {"date": "2026-12-02", "summary": "status skipped (deviation) -> accepted"},
            {"date": "2026-12-03", "summary": "status accepted -> skipped (deviation)"},
        ]
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(accepted=1, skipped=2, deviations=1))
        self.assertEqual(self.cli("validate").returncode, 1)
        self.plant(status="skipped", decision=self.DECISION, history=history, counts=counts(accepted=1, skipped=2, deviations=2))
        self.assertEqual(self.cli("validate").returncode, 0)


class TheReason(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_reason_is_stored_without_the_spaces_around_it(self):
        self.set("skipped", "--deviation", "  we keep our wrapper  ")
        result = self.cli("get", "py-err-001", "decision.deviation.reason")
        self.assertEqual((result.returncode, result.stdout), (0, "we keep our wrapper\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_reason_made_only_of_invisible_characters_is_refused_by_set_and_by_validate(self):
        self.set("accepted")
        before = self.path.read_bytes()
        for invisible in ("​", " ​⁠ ", "﻿", "­"):
            with self.subTest(reason=invisible):
                result = self.cli("set", "py-err-001", "skipped", "--deviation", invisible)
                self.assertEqual(result.returncode, 1)
                self.assertIn("a deviation needs a reason", result.stderr)
                self.assertEqual(self.path.read_bytes(), before)
        self.plant(
            status="skipped", decision={"date": "2026-12-01", "deviation": {"reason": "​"}},
            counts=counts(skipped=1, deviations=1),
        )
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a deviation needs a reason", result.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_reason_made_only_of_letters_that_render_blank_is_refused_by_set_and_by_validate(self):
        # Hangul fillers and the blank braille pattern are letters or symbols, yet draw nothing a reader can see.
        self.set("accepted")
        before = self.path.read_bytes()
        for blank in ("\u3164", "\u2800", "\u115f", "\u1160", "\uffa0", " \u3164\u2800 \u115f ", "\u3164 \u200b"):
            with self.subTest(reason=ascii(blank)):
                result = self.cli("set", "py-err-001", "skipped", "--deviation", blank)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertIn("a deviation needs a reason", result.stderr)
                self.assertEqual(self.path.read_bytes(), before)
        self.plant(
            status="skipped", decision={"date": "2026-12-01", "deviation": {"reason": "\u3164\u2800"}},
            counts=counts(skipped=1, deviations=1),
        )
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a deviation needs a reason", result.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_reason_with_a_blank_rendering_letter_beside_real_text_is_kept(self):
        self.set("skipped", "--deviation", "\u3164we keep our wrapper\u2800")
        result = self.cli("get", "py-err-001", "decision.deviation.reason")
        self.assertEqual((result.returncode, result.stdout), (0, "\u3164we keep our wrapper\u2800\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_replacing_or_dropping_a_reason_says_so_and_the_same_reason_again_does_not(self):
        self.set("skipped", "--deviation", "reason one")
        again = self.set("skipped", "--deviation", "reason one")
        self.assertNotIn("notice", again.stderr)
        replaced = self.set("skipped", "--deviation", "reason two")
        self.assertIn("notice: this replaces the deviation reason 'reason one'", replaced.stderr)
        dropped = self.set("skipped", "--note", "plain")
        self.assertIn("notice: this drops the deviation reason 'reason two'", dropped.stderr)
        for later in (self.set("skipped", "--note", "plain again"), self.set("accepted")):
            self.assertNotIn("notice", later.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_leaving_skipped_for_another_status_also_says_the_reason_is_dropped(self):
        self.set("skipped", "--deviation", "reason one")
        left = self.set("accepted")
        self.assertIn("notice: this drops the deviation reason 'reason one'", left.stderr)


class Messages(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_count_error_says_to_use_set_instead_of_editing_the_file(self):
        self.plant(counts=counts())
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("counts.accepted: 0, but the history and current status show at least 1", result.stderr)
        self.assertIn("record decisions with `ledger.py set`", result.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_waiver_with_both_keys_is_told_to_remove_who_not_to_rename_it(self):
        both = {"owner": "platform team", "who": "someone", "reason": "r", "expiry": "2027-06-30"}
        self.plant(waiver=both)
        result = self.cli("validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("this waiver already has an owner, so remove who", result.stderr)
        self.assertNotIn("rename the key", result.stderr)


class RetiredRuleMigration(Workspace):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_retired_rule_with_a_trimmed_history_migrates_with_one_accepted(self):
        data = samples.downgrade_to_v2(make_ledger(rule(), *samples.deferred_and_retired()))
        retired = next(entry for entry in data["rules"] if entry["id"] == "py-old-001")
        self.assertEqual((retired["status"], retired["history"][0]["summary"]), ("retired", "retired in favour of py-err-001"))
        self.path.parent.mkdir(parents=True)
        self.path.write_text(ledger.dumps(data), encoding="utf-8")
        self.assertEqual(self.cli("migrate").returncode, 0)
        migrated = next(entry for entry in ledger.load(self.path)["rules"] if entry["id"] == "py-old-001")
        self.assertEqual(migrated["counts"], counts(accepted=1))
        self.assertEqual(self.cli("validate").returncode, 0)


class ReadOnlyRepository(Workspace):
    """A directory the user cannot write to: a clear message and exit 1, never a traceback."""

    def lock(self, directory):
        directory.chmod(0o555)
        self.addCleanup(directory.chmod, 0o755)
        if os.access(directory, os.W_OK):
            self.skipTest("this account can write to a read-only directory (running as root?)")

    def tree(self):
        return {
            str(path.relative_to(self.dir)): hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "dir"
            for path in sorted(self.dir.rglob("*"))
        }

    def refused(self, *argv):
        before = self.tree()
        result = self.cli(*argv)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn(str(self.path), result.stderr)
        self.assertIn("cannot write the ledger", result.stderr)
        self.assertIn("ermission denied", result.stderr)
        self.assertEqual(self.tree(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_set_in_a_read_only_repository_root_says_so(self):
        self.lock(self.dir)
        self.refused("set", "py-err-001", "accepted", "--rule", str(self.rule_file))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_set_with_a_read_only_ledger_directory_says_so(self):
        self.plant()
        self.lock(self.path.parent)
        self.refused("set", "py-err-001", "skipped", "--note", "n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_migrate_with_a_read_only_ledger_directory_says_so_and_leaves_the_old_ledger_alone(self):
        data = make_ledger(rule())
        samples.downgrade_to_v2(data)
        self.path.parent.mkdir(parents=True)
        self.path.write_text(ledger.dumps(data), encoding="utf-8")
        self.lock(self.path.parent)
        self.refused("migrate")
        self.assertEqual(self.path.read_text(encoding="utf-8"), ledger.dumps(data))


if __name__ == "__main__":
    unittest.main()
