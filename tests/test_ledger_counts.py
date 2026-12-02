"""Decision counts, deliberate deviations and the waiver key (ledger format 3).

Every test here is agent-written. Each plants the problem its name describes, so
it fails if the behaviour is undone.
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import export
import ledger
import miniyaml
import samples
from samples import counts, counts_of, ledger as make_ledger, mutated, rule

TODAY = "2026-12-01"
RULE_FIELDS = {
    k: v for k, v in rule().items() if k not in ("id", "version", "decision", "history", "status", "counts")
}


def decide(data, status, **kw):
    """One decision on py-err-001 (added from RULE_FIELDS when the ledger lacks it)."""
    fresh = ledger.find_rule(data, "py-err-001") is None
    return ledger.record(data, "py-err-001", status, kw.pop("today", TODAY), rule=RULE_FIELDS if fresh else None, **kw)


def run_cli(path, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ledger.main(["--file", str(path), *argv])
    return code, out.getvalue(), err.getvalue()


class Counting(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_new_rule_counts_its_first_decision(self):
        for status, expected in (
            ("accepted", counts(accepted=1)),
            ("skipped", counts(skipped=1)),
            ("deferred", counts(deferred=1)),
            ("proposed", counts()),
            ("retired", counts()),
        ):
            with self.subTest(status=status):
                extra = {"revisit_after": "2027-02-01"} if status == "deferred" else {}
                updated = decide(make_ledger(), status, **extra)
                self.assertEqual(counts_of(updated, "py-err-001"), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_after_a_sequence_of_decisions(self):
        data = decide(make_ledger(), "deferred", revisit_after="2027-01-01", today="2026-12-01")
        for status, day in (("accepted", "02"), ("skipped", "03"), ("accepted", "04"), ("deferred", "05"), ("accepted", "06")):
            extra = {"revisit_after": "2027-03-01"} if status == "deferred" else {}
            data = decide(data, status, today=f"2026-12-{day}", **extra)
        self.assertEqual(counts_of(data, "py-err-001"), counts(accepted=3, skipped=1, deferred=2))
        self.assertEqual(ledger.validate(data), [])
        self.assertEqual(len(ledger.find_rule(data, "py-err-001")["history"]), 6)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_are_cumulative_and_not_the_current_status(self):
        data = decide(make_ledger(), "accepted")
        data = decide(data, "skipped")
        self.assertEqual(counts_of(data, "py-err-001"), counts(accepted=1, skipped=1))
        self.assertEqual(ledger.find_rule(data, "py-err-001")["status"], "skipped")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_writing_the_same_status_again_counts_nothing(self):
        for status in ("accepted", "skipped", "deferred"):
            with self.subTest(status=status):
                extra = {"revisit_after": "2027-02-01"} if status == "deferred" else {}
                first = decide(make_ledger(), status, note="first", **extra)
                again = decide(first, status, note="second words", today="2026-12-09", **extra)
                entry = ledger.find_rule(again, "py-err-001")
                self.assertEqual(entry["counts"], ledger.find_rule(first, "py-err-001")["counts"])
                self.assertEqual(entry["history"], ledger.find_rule(first, "py-err-001")["history"])
                self.assertEqual(entry["decision"]["note"], "second words")
                self.assertEqual(entry["decision"]["date"], "2026-12-09")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_deferring_again_with_a_new_date_counts_nothing(self):
        data = decide(make_ledger(), "deferred", revisit_after="2027-01-01")
        data = decide(data, "deferred", revisit_after="2027-06-01", today="2026-12-09")
        self.assertEqual(counts_of(data, "py-err-001"), counts(deferred=1))
        self.assertEqual(ledger.find_rule(data, "py-err-001")["decision"]["revisit_after"], "2027-06-01")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_moving_to_proposed_or_retired_is_history_but_no_count(self):
        data = decide(make_ledger(), "accepted")
        data = decide(data, "retired", today="2026-12-02")
        self.assertEqual(counts_of(data, "py-err-001"), counts(accepted=1))
        self.assertEqual(ledger.find_rule(data, "py-err-001")["history"][-1]["summary"], "status accepted -> retired")
        self.assertEqual(ledger.validate(data), [])
        data = decide(data, "accepted", today="2026-12-03")
        self.assertEqual(counts_of(data, "py-err-001"), counts(accepted=2))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_cannot_bring_its_own_counts(self):
        inflated = {**RULE_FIELDS, "counts": counts(accepted=40, skipped=40, deferred=40, deviations=9)}
        updated = ledger.record(make_ledger(), "py-err-001", "accepted", TODAY, rule=inflated)
        self.assertEqual(counts_of(updated, "py-err-001"), counts(accepted=1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_record_leaves_the_ledger_it_was_given_alone(self):
        data = decide(make_ledger(), "accepted")
        before = ledger.dumps(data)
        decide(data, "skipped")
        self.assertEqual(ledger.dumps(data), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_proposed_rule_in_a_ledger_gets_counts_when_decided(self):
        proposed = {k: v for k, v in rule(status="proposed").items() if k not in ("decision", "counts", "history")}
        data = make_ledger(proposed)
        self.assertEqual(ledger.validate(data), [])
        updated = ledger.record(data, "py-err-001", "skipped", TODAY)
        self.assertEqual(counts_of(updated, "py-err-001"), counts(skipped=1))
        self.assertEqual(ledger.validate(updated), [])


class CountsOnTheCommandLine(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.rule_file = self.dir / "rule.yaml"
        self.rule_file.write_text(miniyaml.dumps(RULE_FIELDS), encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_set_updates_the_counts_in_the_file_and_validate_stays_ok(self):
        steps = (
            ("accepted", [], "--rule", str(self.rule_file)),
            ("accepted", ["--note", "still yes"]),
            ("skipped", []),
            ("deferred", ["--revisit-after", "2027-02-01"]),
            ("deferred", ["--revisit-after", "2027-04-01"]),
            ("accepted", []),
        )
        for step in steps:
            status, extra, *rule_args = step
            code, _, err = run_cli(self.path, "set", "py-err-001", status, *extra, *rule_args)
            self.assertEqual((code, err), (0, ""))
        self.assertEqual(run_cli(self.path, "validate")[:2], (0, "ok: 1 rules\n"))
        self.assertEqual(
            miniyaml.loads(run_cli(self.path, "get", "py-err-001", "counts")[1]),
            counts(accepted=2, skipped=1, deferred=1),
        )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_are_plain_integers_with_no_text_from_the_repository(self):
        run_cli(self.path, "set", "py-err-001", "skipped", "--rule", str(self.rule_file),
                "--deviation", "payments-team-secret-convention", "--note", "see src/payments/private.py")
        summary = miniyaml.loads(run_cli(self.path, "get", "py-err-001", "counts")[1])
        self.assertEqual(set(summary), {"accepted", "skipped", "deferred", "deviations"})
        for value in summary.values():
            self.assertIs(type(value), int)
        self.assertNotIn("payments", run_cli(self.path, "get", "py-err-001", "counts")[1])


class DeliberateDeviation(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.rule_file = self.dir / "rule.yaml"
        self.rule_file.write_text(miniyaml.dumps(RULE_FIELDS), encoding="utf-8")
        run_cli(self.path, "set", "py-err-001", "accepted", "--rule", str(self.rule_file))

    def cli(self, *argv):
        return run_cli(self.path, *argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_is_a_skipped_decision_that_carries_its_reason(self):
        code, out, err = self.cli("set", "py-err-001", "skipped", "--deviation", "we log and continue by design",
                                  "--note", "agreed in review")
        self.assertEqual((code, out, err), (0, "recorded py-err-001: skipped (deviation)\n", ""))
        entry = ledger.load(self.path)["rules"][0]
        self.assertEqual(entry["status"], "skipped")
        self.assertEqual(entry["decision"]["deviation"], {"reason": "we log and continue by design"})
        self.assertEqual(entry["decision"]["note"], "agreed in review")
        self.assertEqual(entry["counts"], counts(accepted=1, skipped=1, deviations=1))
        self.assertEqual(entry["history"][-1]["summary"], "status accepted -> skipped (deviation)")
        self.assertEqual(self.cli("validate")[0], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_is_refused_without_a_reason_and_nothing_is_written(self):
        before = self.path.read_bytes()
        for argv in (
            ("set", "py-err-001", "skipped", "--deviation"),
            ("set", "py-err-001", "skipped", "--deviation", ""),
            ("set", "py-err-001", "skipped", "--deviation", "   "),
        ):
            with self.subTest(argv=argv):
                code, out, err = self.cli(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("a deviation needs a reason", err)
                self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_only_goes_with_a_skip(self):
        before = self.path.read_bytes()
        for status in ("accepted", "deferred", "retired", "proposed"):
            with self.subTest(status=status):
                code, out, err = self.cli("set", "py-err-001", status, "--deviation", "our own convention",
                                          "--revisit-after", "2027-02-01")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("--deviation records a skipped decision", err)
                self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plain_skip_has_no_deviation_and_the_two_read_differently(self):
        self.cli("set", "py-err-001", "skipped", "--note", "too noisy")
        plain = ledger.load(self.path)["rules"][0]
        self.assertNotIn("deviation", plain["decision"])
        self.assertEqual(plain["counts"], counts(accepted=1, skipped=1))
        self.assertEqual(self.cli("set", "py-err-001", "skipped", "--note", "still noisy")[1], "recorded py-err-001: skipped\n")
        self.cli("set", "py-err-001", "skipped", "--deviation", "our own convention")
        deviated = ledger.load(self.path)["rules"][0]
        self.assertEqual(deviated["counts"], counts(accepted=1, skipped=1, deviations=1))
        self.assertEqual(deviated["history"][-1]["summary"], "status skipped -> skipped (deviation)")
        self.assertIn("deviation:", self.cli("get", "py-err-001", "decision")[1])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_deviation_again_counts_nothing_but_keeps_the_newest_reason(self):
        self.cli("set", "py-err-001", "skipped", "--deviation", "first reason")
        before = ledger.load(self.path)["rules"][0]
        self.cli("set", "py-err-001", "skipped", "--deviation", "better reason", "--date", "2026-12-20")
        after = ledger.load(self.path)["rules"][0]
        self.assertEqual(after["counts"], before["counts"])
        self.assertEqual(after["history"], before["history"])
        self.assertEqual(after["decision"]["deviation"], {"reason": "better reason"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_leaving_a_deviation_drops_it_and_the_history_says_so(self):
        self.cli("set", "py-err-001", "skipped", "--deviation", "our convention")
        self.cli("set", "py-err-001", "skipped", "--note", "plain skip now")
        entry = ledger.load(self.path)["rules"][0]
        self.assertNotIn("deviation", entry["decision"])
        self.assertEqual(entry["history"][-1]["summary"], "status skipped (deviation) -> skipped")
        self.assertEqual(entry["counts"], counts(accepted=1, skipped=1, deviations=1))
        self.cli("set", "py-err-001", "accepted")
        self.assertNotIn("deviation", ledger.load(self.path)["rules"][0]["decision"])
        self.assertEqual(ledger.load(self.path)["rules"][0]["counts"], counts(accepted=2, skipped=1, deviations=1))
        self.assertEqual(self.cli("validate")[0], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_stays_a_skipped_rule_that_the_ledger_holds_and_export_leaves_out(self):
        self.cli("set", "py-err-001", "skipped", "--deviation", "our convention")
        data = ledger.load_valid(self.path)
        entry = ledger.find_rule(data, "py-err-001")
        self.assertEqual(entry["status"], "skipped")
        held = {r["id"] for r in data["rules"]}
        self.assertIn("py-err-001", held)
        self.assertEqual(export.exported_rules(data), [])
        self.assertEqual(export.body_lines(data), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_reason_stays_out_of_the_agents_file(self):
        self.cli("set", "py-err-001", "skipped", "--deviation", "reason-text-that-must-not-leak")
        root = self.dir / "repo"
        root.mkdir()
        ledger.save(root / ledger.DEFAULT_FILE, ledger.load(self.path))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = export.main(["--repo", str(root), "--write"])
        self.assertEqual(status, 0)
        self.assertNotIn("reason-text", out.getvalue() + err.getvalue())
        self.assertFalse((root / "AGENTS.md").exists())


class DeviationValidation(unittest.TestCase):
    def deviated(self, **decision):
        return rule(
            status="skipped",
            counts=counts(accepted=1, skipped=1, deviations=1),
            decision={"date": "2026-11-09", "deviation": {"reason": "our own convention"}, **decision},
            history=[
                {"date": "2026-11-08", "summary": "added as accepted"},
                {"date": "2026-11-09", "summary": "status accepted -> skipped (deviation)"},
            ],
        )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_well_formed_deviation_validates(self):
        self.assertEqual(ledger.validate(make_ledger(self.deviated())), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hand_edited_deviation_without_a_real_reason_is_refused(self):
        for name, edit, expected in (
            ("empty", lambda d: d["rules"][0]["decision"]["deviation"].update(reason=""), "deviation.reason: must not be empty"),
            ("blank", lambda d: d["rules"][0]["decision"]["deviation"].update(reason="  \t"), "deviation.reason: a deviation needs a reason"),
            ("absent", lambda d: d["rules"][0]["decision"]["deviation"].pop("reason"), "deviation.reason: required field is missing"),
            ("not text", lambda d: d["rules"][0]["decision"].update(deviation="because"), "decision.deviation: expected object, got str"),
            ("extra key", lambda d: d["rules"][0]["decision"]["deviation"].update(by="me"), "deviation.by: unknown field"),
            ("too long", lambda d: d["rules"][0]["decision"]["deviation"].update(reason="r" * 601), "601 characters, limit is 600"),
        ):
            with self.subTest(case=name):
                problems = ledger.validate(mutated(make_ledger(self.deviated()), edit))
                self.assertTrue(any(expected in p for p in problems), problems)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_deviation_on_a_rule_that_is_not_skipped_is_refused(self):
        for status in ("accepted", "deferred", "retired"):
            with self.subTest(status=status):
                data = mutated(make_ledger(self.deviated()), lambda d: d["rules"][0].update(status=status))
                data["rules"][0]["decision"]["revisit_after"] = "2027-01-01"
                data["rules"][0]["counts"] = counts(accepted=1, skipped=1, deferred=1, deviations=1)
                data["rules"][0]["history"].append({"date": "2026-11-10", "summary": "retired by hand"})
                problems = ledger.validate(data)
                self.assertTrue(any("only a skipped rule carries a deviation" in p for p in problems), problems)


class CountValidation(unittest.TestCase):
    def check(self, edit, expected, base=None):
        problems = ledger.validate(mutated(make_ledger(base or rule()), edit))
        self.assertTrue(any(expected in p for p in problems), problems)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_are_required_once_a_rule_has_a_decision(self):
        for status in ("accepted", "skipped", "deferred", "retired"):
            with self.subTest(status=status):
                self.check(
                    lambda d: (d["rules"][0].update(status=status, decision={"date": "2026-11-08", "revisit_after": "2027-01-01"}),
                               d["rules"][0].pop("counts")),
                    f"counts: required field is missing for status {status!r}",
                    base=rule(history=[{"date": "2026-11-08", "summary": "retired by hand"}]),
                )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_proposed_rule_may_have_no_counts_and_zero_counts_are_fine(self):
        proposed = {k: v for k, v in rule(status="proposed", history=[]).items() if k not in ("decision", "counts")}
        self.assertEqual(ledger.validate(make_ledger(proposed)), [])
        self.assertEqual(ledger.validate(make_ledger({**proposed, "counts": counts()})), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_negative_and_non_integer_counts_are_refused(self):
        for name, value, expected in (
            ("negative", -1, "counts.accepted: -1 is outside the range 0 to 1000000"),
            ("text", "2", "counts.accepted: expected integer, got str"),
            ("boolean", True, "counts.accepted: expected integer, got bool"),
        ):
            with self.subTest(case=name):
                self.check(lambda d: d["rules"][0]["counts"].update(accepted=value), expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_count_key_is_required_and_no_other_key_is_allowed(self):
        for key in ("accepted", "skipped", "deferred", "deviations"):
            with self.subTest(missing=key):
                self.check(lambda d: d["rules"][0]["counts"].pop(key), f"counts.{key}: required field is missing")
        self.check(lambda d: d["rules"][0]["counts"].update(retired=1), "counts.retired: unknown field")
        self.check(lambda d: d["rules"][0].update(counts=[1, 2, 3]), "counts: expected object, got list")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_below_what_the_history_shows_are_refused(self):
        history = [
            {"date": "2026-11-01", "summary": "added as accepted"},
            {"date": "2026-11-02", "summary": "status accepted -> skipped"},
            {"date": "2026-11-03", "summary": "status skipped -> accepted"},
        ]
        base = rule(history=history, counts=counts(accepted=2, skipped=1))
        self.assertEqual(ledger.validate(make_ledger(base)), [])
        self.check(lambda d: d["rules"][0]["counts"].update(accepted=1), "counts.accepted: 1, but the history and current status show at least 2", base)
        self.check(lambda d: d["rules"][0]["counts"].update(skipped=0), "counts.skipped: 0, but the history and current status show at least 1", base)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_counts_above_the_history_are_allowed_because_history_can_be_trimmed(self):
        data = mutated(make_ledger(rule()), lambda d: d["rules"][0]["counts"].update(accepted=5, skipped=2, deferred=3))
        self.assertEqual(ledger.validate(data), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_current_status_must_be_counted_even_with_no_history(self):
        for status in ("accepted", "skipped", "deferred"):
            with self.subTest(status=status):
                self.check(
                    lambda d: (d["rules"][0].update(status=status, history=[], counts=counts(),
                                                     decision={"date": "2026-11-08", "revisit_after": "2027-01-01"})),
                    f"counts.{status}: 0, but the history and current status show at least 1",
                )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_deviations_cannot_outnumber_skips_or_be_missing_for_a_current_deviation(self):
        self.check(lambda d: d["rules"][0]["counts"].update(deviations=1), "counts.deviations: 1 is more than counts.skipped, 0")
        deviated = rule(status="skipped", counts=counts(accepted=1, skipped=1),
                        decision={"date": "2026-11-09", "deviation": {"reason": "ours"}},
                        history=[{"date": "2026-11-09", "summary": "status accepted -> skipped (deviation)"}])
        self.check(lambda d: None, "counts.deviations: 0, but the history and current status show at least 1", deviated)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_the_wording_record_writes_counts_as_a_decision(self):
        history = [
            {"date": "2026-11-01", "summary": "tier enforced -> instructed"},
            {"date": "2026-11-02", "summary": "status accepted -> skipped but not really"},
            {"date": "2026-11-03", "summary": "retired in favour of py-new-001"},
        ]
        self.assertEqual(ledger.history_counts(history), counts())
        self.assertEqual(ledger.history_counts("not a list"), counts())
        self.assertEqual(ledger.history_counts([None, {"summary": 5}]), counts())


class WaiverKey(unittest.TestCase):
    WAIVER = {"owner": "platform team", "reason": "migration in flight", "expiry": "2027-06-30"}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_waiver_records_an_owner_a_reason_and_an_expiry(self):
        data = make_ledger(rule(waiver=self.WAIVER))
        self.assertEqual(ledger.validate(data), [])
        for key in self.WAIVER:
            broken = mutated(data, lambda d: d["rules"][0]["waiver"].pop(key))
            self.assertIn(f"waiver.{key}: required field is missing", " ".join(ledger.validate(broken)))
        empty = mutated(data, lambda d: d["rules"][0]["waiver"].update(owner=""))
        self.assertIn("waiver.owner: must not be empty", " ".join(ledger.validate(empty)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_old_who_key_is_refused_with_a_message_that_says_to_migrate(self):
        old = {"who": "platform team", "reason": "migration in flight", "expiry": "2027-06-30"}
        problems = ledger.validate(make_ledger(rule(waiver=old)))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("rules[0] (py-err-001).waiver.who: renamed to owner in rules@3", problems[0])
        self.assertIn("`ledger.py migrate`", problems[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_who_and_owner_together_are_still_one_clear_problem(self):
        both = {**self.WAIVER, "who": "someone"}
        problems = ledger.validate(make_ledger(rule(waiver=both)))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("waiver.who: this waiver already has an owner, so remove who", problems[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_hint_names_the_right_rule_when_only_one_has_the_old_key(self):
        data = make_ledger(rule(waiver=self.WAIVER), samples.skipped_contested())
        data["rules"][1]["waiver"] = {"who": "a", "reason": "b", "expiry": "2027-01-01"}
        problems = ledger.validate(data)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("rules[1] (ts-fn-001).waiver.who", problems[0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_set_refuses_to_edit_a_ledger_that_still_has_the_old_key(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = Path(scratch.name) / "rules.yaml"
        path.write_text(miniyaml.dumps(make_ledger(rule(waiver={"who": "a", "reason": "b", "expiry": "2027-01-01"}))), encoding="utf-8")
        before = path.read_bytes()
        code, _, err = run_cli(path, "set", "py-err-001", "skipped", "--deviation", "ours")
        self.assertEqual(code, 1)
        self.assertIn("waiver.who: renamed to owner", err)
        self.assertEqual(path.read_bytes(), before)


class RuleFileCarriesNoDecision(unittest.TestCase):
    """A rule file for a new rule holds the rule's fields. `history` and `decision` are the ledger's own: `set` writes them.

    `counts` is the third such field, but the ledger guide says `set` resets the counts a file carries, so a file with
    them is still taken (test_a_rule_file_cannot_bring_its_own_counts above).
    """

    CARRIED = {
        "history": [{"date": "2026-11-01", "summary": "added as accepted"}],
        "decision": {"date": "2026-11-01"},
    }

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_with_history_or_a_decision_is_refused_for_what_it_is(self):
        for field, value in self.CARRIED.items():
            rule_file = self.dir / f"{field}.yaml"
            rule_file.write_text(miniyaml.dumps({**RULE_FIELDS, field: value}), encoding="utf-8")
            with self.subTest(field):
                code, out, err = run_cli(self.path, "set", "py-err-001", "accepted", "--rule", str(rule_file), "--date", TODAY)
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"py-err-001: a rule file carries no history or decision (this one has {field}); "
                                      "`ledger.py set` writes them\n")
                self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_field_the_file_carries_is_named(self):
        rule_file = self.dir / "all.yaml"
        rule_file.write_text(miniyaml.dumps({**RULE_FIELDS, **self.CARRIED}), encoding="utf-8")
        code, _, err = run_cli(self.path, "set", "py-err-001", "accepted", "--rule", str(rule_file), "--date", TODAY)
        self.assertEqual(code, 1)
        self.assertIn("(this one has history, decision)", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_catalog_entry_carrying_history_is_refused_the_same_way(self):
        catalog = self.dir / "catalog.yaml"
        catalog.write_text(miniyaml.dumps([{**RULE_FIELDS, "id": "py-err-001", "history": self.CARRIED["history"]}]), encoding="utf-8")
        code, out, err = run_cli(self.path, "set", "py-err-001", "accepted", "--from-catalog", str(catalog), "--date", TODAY)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("a rule file carries no history or decision (this one has history)", err)
        self.assertFalse(self.path.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_of_fields_only_is_still_added(self):
        rule_file = self.dir / "fields.yaml"
        rule_file.write_text(miniyaml.dumps(RULE_FIELDS), encoding="utf-8")
        code, out, err = run_cli(self.path, "set", "py-err-001", "accepted", "--rule", str(rule_file), "--date", TODAY)
        self.assertEqual((code, out, err), (0, "recorded py-err-001: accepted\n", ""))


if __name__ == "__main__":
    unittest.main()
