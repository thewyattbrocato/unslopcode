"""The rules@2 to rules@3 migration: decision counts and the waiver key rename, run through the full chain to the current format.

Every test here is agent-written. The two golden texts are written by hand, so
the migration is held to the exact file a user should get, not to itself.
"""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import ledger
import miniyaml
import samples

PREFIX = _config.SCHEMA_FORMAT.rsplit("@", 1)[0]

# A rules@2 ledger as a user would have it on disk before this format existed:
# three rules decided over time and a waiver that still says `who`.
GOLDEN_V2 = """\
format: __PREFIX__@2
budget:
  instructed_max: 15
  proposals_per_session: 5
export:
  targets:
    - agents-md
packs: []
rules:
  - id: py-err-001
    title: "Do not swallow errors in except blocks"
    status: accepted
    decision:
      date: "2026-11-08"
    detection:
      method: ruff
      ref: S110
    evidence_grade: E3
    history:
      - date: "2026-10-01"
        summary: "added as deferred"
      - date: "2026-10-05"
        summary: "status deferred -> accepted"
      - date: "2026-10-09"
        summary: "status accepted -> skipped"
      - date: "2026-11-08"
        summary: "status skipped -> accepted"
      - date: "2026-11-08"
        summary: "tier enforced -> instructed"
    instruction: "Never leave an except block empty."
    last_verified: "2026-11-07"
    origin: built-in
    rationale: "Silent failures hide the cause."
    scope:
      paths:
        - "src/**"
    severity: high
    sources:
      - kind: tool-rule
        ref: "ruff S110 try-except-pass"
    tier: enforced
    version: 2
    waiver:
      expiry: "2027-06-30"
      reason: "migration in flight"
      who: "platform team"
  - id: py-new-001
    title: "Use parameterized queries"
    status: proposed
    detection:
      method: ruff
      ref: S608
    evidence_grade: E3
    instruction: "Pass values as parameters."
    last_verified: "2026-11-07"
    origin: built-in
    rationale: "A value in SQL text can change the query."
    scope:
      paths:
        - "src/**"
    severity: high
    sources:
      - kind: tool-rule
        ref: "ruff S608"
    tier: instructed
    version: 1
  - id: ts-fn-001
    title: "Keep functions under 20 lines"
    status: skipped
    decision:
      date: "2026-11-08"
      note: "Not for this repo."
    detection:
      method: eslint
      ref: max-lines-per-function
    evidence_grade: E5
    history: []
    instruction: "Split functions longer than 20 lines."
    last_verified: "2026-11-07"
    origin: repo
    rationale: "The repo prefers fewer, deeper functions."
    scope:
      paths:
        - "src/**"
    severity: low
    sources:
      - kind: doc
        ref: "handlers in src/"
    tier: advisory
    version: 1
school:
  default: neutral
  overrides: {}
""".replace("__PREFIX__", PREFIX)

# The same ledger after `migrate`: counts from history and status, who renamed to owner. The rules@3 to rules@4 step
# changes nothing here (no rule rests only on a repository's practice); test_ledger_migrate4 tests that step.
GOLDEN_V3 = GOLDEN_V2.replace("@2\n", "@5\n", 1)
GOLDEN_V3 = GOLDEN_V3.replace(
    """    status: accepted
    decision:""",
    """    status: accepted
    counts:
      accepted: 2
      deferred: 1
      deviations: 0
      skipped: 1
    decision:""",
).replace(
    """    status: proposed
    detection:""",
    """    status: proposed
    counts:
      accepted: 0
      deferred: 0
      deviations: 0
      skipped: 0
    detection:""",
).replace(
    """    status: skipped
    decision:""",
    """    status: skipped
    counts:
      accepted: 0
      deferred: 0
      deviations: 0
      skipped: 1
    decision:""",
).replace(
    """      reason: "migration in flight"
      who: "platform team\"""",
    """      owner: "platform team"
      reason: "migration in flight\"""",
)


def run_cli(path, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ledger.main(["--file", str(path), *argv])
    return code, out.getvalue(), err.getvalue()


class Migrate3(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / _config.LEDGER_DIR / "rules.yaml"
        self.path.parent.mkdir()
        self.path.write_text(GOLDEN_V2, encoding="utf-8")

    def cli(self, *argv):
        return run_cli(self.path, *argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_hand_written_v2_golden_is_a_real_v2_ledger_and_v3_is_canonical(self):
        old = ledger.parse(GOLDEN_V2)
        self.assertNotEqual(ledger.validate(old), [])
        self.assertEqual(ledger.dumps(old), GOLDEN_V2)
        new = ledger.parse(GOLDEN_V3)
        self.assertEqual(ledger.validate(new), [])
        self.assertEqual(ledger.dumps(new), GOLDEN_V3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_migrating_the_golden_v2_ledger_gives_exactly_the_golden_v3_text(self):
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.path.read_text(encoding="utf-8"), GOLDEN_V3)
        self.assertTrue(out.endswith("migrated: rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5\n"), out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_come_from_history_and_status_and_nothing_is_invented(self):
        migrated, steps = ledger.migrate(ledger.parse(GOLDEN_V2))
        self.assertEqual(steps, ["rules@2 -> rules@3", "rules@3 -> rules@4", "rules@4 -> rules@5"])
        by_id = {r["id"]: r["counts"] for r in migrated["rules"]}
        self.assertEqual(by_id["py-err-001"], samples.counts(accepted=2, skipped=1, deferred=1))
        self.assertEqual(by_id["ts-fn-001"], samples.counts(skipped=1))
        self.assertEqual(by_id["py-new-001"], samples.counts())
        for entry in migrated["rules"]:
            self.assertNotIn("deviation", entry.get("decision", {}))
            self.assertEqual(entry["counts"]["deviations"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_change_is_printed_and_nothing_else_in_a_rule_moves(self):
        code, out, _ = self.cli("migrate")
        self.assertEqual(code, 0)
        self.assertIn("added counts to rules[0] (py-err-001): accepted 2, skipped 1, deferred 1 (from its history and status)", out.splitlines())
        self.assertIn("added counts to rules[1] (py-new-001): accepted 0, skipped 0, deferred 0 (from its history and status)", out.splitlines())
        self.assertIn("added counts to rules[2] (ts-fn-001): accepted 0, skipped 1, deferred 0 (from its history and status)", out.splitlines())
        self.assertIn("changed rules[0] (py-err-001).waiver: key who -> owner; reason and expiry kept", out.splitlines())
        old = ledger.parse(GOLDEN_V2)
        new = ledger.load(self.path)
        for before, after in zip(old["rules"], new["rules"]):
            self.assertEqual({k: v for k, v in after.items() if k not in ("counts", "waiver")},
                             {k: v for k, v in before.items() if k != "waiver"})
        self.assertEqual(new["rules"][0]["waiver"],
                         {"owner": "platform team", "reason": "migration in flight", "expiry": "2027-06-30"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_run_changes_nothing(self):
        self.cli("migrate")
        done = self.path.read_bytes()
        os.utime(self.path, (1, 1))
        code, out, err = self.cli("migrate")
        self.assertEqual((code, out, err), (0, f"already at {_config.SCHEMA_FORMAT}; nothing to do\n", ""))
        self.assertEqual(self.path.read_bytes(), done)
        self.assertEqual(os.stat(self.path).st_mtime, 1)
        self.assertEqual(self.cli("validate")[:2], (0, "ok: 3 rules\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rules_3_file_that_still_has_the_old_waiver_key_is_not_called_nothing_to_do(self):
        edited = GOLDEN_V3.replace('      owner: "platform team"', '      who: "platform team"', 1)
        self.assertNotEqual(edited, GOLDEN_V3)
        self.path.write_text(edited, encoding="utf-8")
        hint = "rules[0] (py-err-001).waiver.who: renamed to owner in rules@3"
        code, out, err = self.cli("validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(hint, err)
        for argv in (("migrate",), ("migrate", "--dry-run")):
            with self.subTest(command=argv):
                code, out, err = self.cli(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(hint, err)
                self.assertNotIn("nothing to do", err)
                self.assertEqual(self.path.read_text(encoding="utf-8"), edited)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_dry_run_prints_the_diff_and_the_would_lines_and_writes_nothing(self):
        before = self.path.read_bytes()
        code, out, _ = self.cli("migrate", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("+    counts:\n", out)
        self.assertIn("+      accepted: 2\n", out)
        self.assertIn("-      who: \"platform team\"\n", out)
        self.assertIn("+      owner: \"platform team\"\n", out)
        self.assertIn("would add counts to rules[0] (py-err-001): accepted 2, skipped 1, deferred 1", out)
        self.assertIn("would change rules[0] (py-err-001).waiver: key who -> owner", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith(("changed ", "added "))])
        self.assertTrue(out.endswith("would migrate: rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_newer_format_is_refused_and_the_file_is_left_alone(self):
        newer = GOLDEN_V3.replace("@5\n", "@6\n", 1)
        self.path.write_text(newer, encoding="utf-8")
        for argv in (("migrate",), ("migrate", "--dry-run")):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("rules@6 is newer than this tool's rules@5", err)
            self.assertEqual(self.path.read_text(encoding="utf-8"), newer)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_waiver_with_both_keys_is_refused_because_one_would_be_lost(self):
        both = GOLDEN_V2.replace('      who: "platform team"', '      owner: "someone else"\n      who: "platform team"')
        self.path.write_text(both, encoding="utf-8")
        for argv in (("migrate",), ("migrate", "--dry-run")):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("rules[0] (py-err-001).waiver has both who and owner", err)
            self.assertEqual(self.path.read_text(encoding="utf-8"), both)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_would_still_be_invalid_after_the_steps_is_not_written(self):
        broken = GOLDEN_V2.replace('    decision:\n      date: "2026-11-08"\n    detection:\n      method: ruff', "    detection:\n      method: ruff", 1)
        self.path.write_text(broken, encoding="utf-8")
        code, out, err = self.cli("migrate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("decision: required field is missing for status 'accepted'", err)
        self.assertEqual(self.path.read_text(encoding="utf-8"), broken)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_old_validation_failure_tells_the_user_to_migrate_and_validate_passes_after(self):
        code, _, err = self.cli("validate")
        self.assertEqual(code, 1)
        self.assertIn("migrate an older version first", err)
        self.assertIn("waiver.who: renamed to owner", err)
        self.cli("migrate")
        self.assertEqual(self.cli("validate")[0], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_already_has_counts_keeps_them(self):
        old = ledger.parse(GOLDEN_V2)
        old["rules"][2]["counts"] = samples.counts(skipped=7)
        migrated, _ = ledger.migrate(old)
        self.assertEqual(migrated["rules"][2]["counts"], samples.counts(skipped=7))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_samples_v2_ledger_migrates_through_the_cli_to_a_valid_current_ledger(self):
        self.path.write_text(miniyaml.dumps(samples.v2_ledger()), encoding="utf-8")
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.cli("validate")[0], 0)
        self.assertEqual(ledger.load(self.path)["rules"][0]["counts"], samples.counts(accepted=2, skipped=1, deferred=1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rules_at_0_ledger_walks_every_step_and_gets_counts(self):
        migrated, steps = ledger.migrate(samples.v0_ledger())
        self.assertEqual(len(steps), 5)
        self.assertEqual(ledger.validate(migrated), [])
        self.assertEqual([r["counts"] for r in migrated["rules"]], [samples.counts(accepted=1), samples.counts(skipped=1)])


if __name__ == "__main__":
    unittest.main()
