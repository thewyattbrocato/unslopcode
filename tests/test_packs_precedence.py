"""The precedence of a required rule over a skip, a deviation and a waiver, through `ledger.py` and `packs.py`.

Every test runs the commands on a real repository folder. The oracles are the ledger file's bytes (unchanged after a
refusal), the ledger's recorded fields written out here by hand, and calendar dates written out as literals, so the
boundary day of a waiver is never computed by the code under test.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import ledger
from packcli import ORG, OTHER, PackCase, REASON, accepted_instructed, make_ledger, pack_text, stderr_of, stdout_of
from samples import counts

CATALOG_PYTHON = str(__import__("helpers").SKILL / "assets" / "catalog" / "python.yaml")
OWNER, WHY, UNTIL = "Dana Lee", "The migration lands next quarter.", "2026-12-01"


class WhatARequiredRuleRefuses(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text())
        self.put_rules(accepted_instructed("py-err-003"), accepted_instructed("py-err-004"))
        self.before = self.ledger_bytes()

    def refused(self, done, *words):
        self.assertEqual(done.returncode, 1, stdout_of(done) + stderr_of(done))
        message = stderr_of(done)
        self.assertNotIn("Traceback", message)
        for word in ("py-err-003", ORG, REASON, "accept", "waive"):
            self.assertIn(word, message)
        for word in words:
            self.assertIn(word, message)
        self.assertEqual(self.ledger_bytes(), self.before, "a refusal changes nothing")

    def test_a_skip_is_refused_and_the_message_names_the_only_two_ways(self):
        self.refused(self.set_status("py-err-003", "skipped", "--note", "not for us"))

    def test_a_deliberate_deviation_is_refused_the_same_way(self):
        self.refused(self.set_status("py-err-003", "skipped", "--deviation", "We keep our own convention."))

    def test_every_other_way_to_set_the_rule_aside_is_refused_too(self):
        for status, extra in (("deferred", ["--revisit-after", "2027-01-01"]), ("retired", []), ("demoted", []), ("proposed", [])):
            with self.subTest(status):
                self.refused(self.set_status("py-err-003", status, *extra))

    def test_a_rule_the_ledger_does_not_hold_yet_cannot_be_skipped_as_it_is_added(self):
        self.put_rules(accepted_instructed("py-err-004"))
        self.before = self.ledger_bytes()
        done = self.set_status("py-err-003", "skipped", "--from-catalog", CATALOG_PYTHON)
        self.refused(done)

    def test_a_rule_that_was_skipped_before_the_pack_came_cannot_be_deferred_either(self):
        self.put_rules(accepted_instructed("py-err-004"), accepted_instructed("py-err-003") | {
            "status": "skipped", "decision": {"date": "2026-10-01"}, "counts": counts(accepted=1, skipped=1),
            "history": [{"date": "2026-10-01", "summary": "added as accepted"}, {"date": "2026-10-01", "summary": "status accepted -> skipped"}]})
        self.before = self.ledger_bytes()
        self.refused(self.set_status("py-err-003", "deferred", "--revisit-after", "2027-01-01"))

    def test_accepting_the_rule_is_allowed_and_the_ledger_records_the_pack_name_only(self):
        self.put_rules(accepted_instructed("py-err-004"))
        done = self.set_status("py-err-003", "accepted", "--from-catalog", CATALOG_PYTHON, "--tier", "instructed")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-err-003")["status"], "accepted")
        data = ledger.load_valid(self.ledger_path())
        self.assertEqual(data["packs"], [ORG])
        raw = self.ledger_bytes().decode()
        for text in ("Acme Platform Team", REASON):
            self.assertNotIn(text, raw, "only the pack's name is recorded")

    def test_a_rule_of_the_same_pack_that_is_not_required_is_still_free_to_skip(self):
        self.put_pack(pack_text(rules=[("py-err-003", True, REASON), ("py-err-004", False, "Optional here.")]))
        done = self.set_status("py-err-004", "skipped", "--deviation", "We keep our own convention.")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-err-004")["status"], "skipped")

    def test_the_pack_names_seen_accumulate_sorted_without_repeats(self):
        self.put_pack(pack_text(OTHER, [("py-err-001", False, "Optional.")]), "second.yaml")
        self.put_rules(accepted_instructed("py-err-004"), accepted_instructed("py-err-003"), packs=["org/aaa@0.1.0"])
        self.assertEqual(self.set_status("py-err-004", "accepted", "--note", "again").returncode, 0)
        self.assertEqual(ledger.load_valid(self.ledger_path())["packs"], ["org/aaa@0.1.0", ORG, OTHER])
        self.assertEqual(self.set_status("py-err-004", "accepted", "--note", "once more").returncode, 0)
        self.assertEqual(ledger.load_valid(self.ledger_path())["packs"], ["org/aaa@0.1.0", ORG, OTHER])


class AWaiver(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text())
        self.put_rules(accepted_instructed("py-err-003"))

    def waive_ok(self, *extra, rule_id="py-err-003", date=None):
        done = self.waive(rule_id, "--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, *extra, date=date)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        return done

    def test_recording_a_waiver_sets_the_rule_aside_with_an_owner_a_reason_and_an_expiry(self):
        self.waive_ok()
        saved = self.ledger_rule("py-err-003")
        self.assertEqual(saved["waiver"], {"owner": OWNER, "reason": WHY, "expiry": UNTIL})
        self.assertEqual(saved["status"], "skipped")
        self.assertEqual(ledger.load_valid(self.ledger_path())["packs"], [ORG])

    def test_a_waiver_is_shown_and_stands_through_its_expiry_day_and_ends_the_day_after(self):
        self.waive_ok()
        for day, standing in (("2026-11-19", "waived"), ("2026-11-30", "waived"), ("2026-12-01", "waived"),
                              ("2026-12-02", "pending"), ("2027-06-01", "pending")):
            with self.subTest(day):
                done = self.run_packs("--json", "--date", day)
                self.assertEqual(done.returncode, 0, stderr_of(done))
                found = json.loads(done.stdout)["required"][0]
                self.assertEqual(found["standing"], standing)
                self.assertEqual(found["waiver"], {"owner": OWNER, "reason": WHY, "expiry": UNTIL})

    def test_an_expired_waiver_makes_the_rule_required_again_and_the_run_says_so(self):
        self.waive_ok()
        done = self.run_packs("--date", "2026-12-02")
        text = stdout_of(done)
        for word in ("py-err-003", "required again", UNTIL, OWNER):
            self.assertIn(word, text)
        still = self.run_packs("--date", UNTIL)
        self.assertNotIn("required again", stdout_of(still))

    def test_after_the_expiry_day_the_rule_can_no_longer_be_skipped_but_on_it_it_still_can(self):
        self.waive_ok()
        before = self.ledger_bytes()
        refused = self.set_status("py-err-003", "skipped", "--note", "still not doing it", date="2026-12-02")
        self.assertEqual(refused.returncode, 1, stderr_of(refused))
        for word in ("required again", UNTIL, "accept", "waive"):
            self.assertIn(word, stderr_of(refused))
        self.assertEqual(self.ledger_bytes(), before)
        allowed = self.set_status("py-err-003", "skipped", "--note", "still waived today", date=UNTIL)
        self.assertEqual(allowed.returncode, 0, stderr_of(allowed))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_waiver_can_be_recorded_on_its_own_expiry_day_and_not_the_day_after(self):
        done = self.waive("py-err-003", "--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, date=UNTIL)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-err-003")["waiver"]["expiry"], UNTIL)
        self.put_rules(accepted_instructed("py-err-003"))
        before = self.ledger_bytes()
        late = self.waive("py-err-003", "--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, date="2026-12-02")
        self.assertEqual(late.returncode, 1, stdout_of(late))
        self.assertIn("already past", stderr_of(late))
        self.assertEqual(self.ledger_bytes(), before)

    def test_a_waiver_can_be_renewed_with_a_later_expiry(self):
        self.waive_ok()
        done = self.waive("py-err-003", "--owner", "Sam Roe", "--reason", "Extended once.", "--expiry", "2027-01-31", date="2026-12-01")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-err-003")["waiver"], {"owner": "Sam Roe", "reason": "Extended once.", "expiry": "2027-01-31"})
        self.assertEqual(self.shown()["required"][0]["standing"], "waived")

    def test_accepting_a_waived_rule_is_allowed_and_ends_its_standing_as_waived(self):
        self.waive_ok()
        done = self.set_status("py-err-003", "accepted", "--note", "we did the work")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-err-003")["status"], "accepted")
        self.assertEqual(self.shown()["required"][0]["standing"], "accepted")

    def test_a_rule_accepted_after_a_waiver_cannot_then_be_set_aside_without_a_new_waiver(self):
        self.waive_ok()
        self.assertEqual(self.set_status("py-err-003", "accepted", "--note", "we did the work").returncode, 0)
        before = self.ledger_bytes()
        for status in ("skipped", "proposed"):
            with self.subTest(status):
                refused = self.set_status("py-err-003", status, "--note", "changed our minds")
                self.assertEqual(refused.returncode, 1, stdout_of(refused))
                for word in ("required by", "accept", "waive"):
                    self.assertIn(word, stderr_of(refused))
                self.assertEqual(self.ledger_bytes(), before)
        self.waive_ok()
        self.assertEqual(self.shown()["required"][0]["standing"], "waived")

    def test_a_waiver_for_a_rule_the_ledger_does_not_hold_adds_it_from_the_catalog(self):
        self.put_rules(accepted_instructed("py-err-004"))
        done = self.waive("py-err-003", "--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, "--from-catalog", CATALOG_PYTHON)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        saved = self.ledger_rule("py-err-003")
        self.assertEqual((saved["status"], saved["waiver"]["expiry"]), ("skipped", UNTIL))


class AWaiverThatIsRefused(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text(rules=[("py-err-003", True, REASON), ("py-err-004", False, "Optional here.")]))
        self.put_rules(accepted_instructed("py-err-003"), accepted_instructed("py-err-004"))
        self.before = self.ledger_bytes()

    def refuses(self, *args, rule_id="py-err-003", words=()):
        done = self.waive(rule_id, *args)
        self.assertNotEqual(done.returncode, 0, stdout_of(done))
        self.assertNotIn("Traceback", stderr_of(done))
        for word in words:
            self.assertIn(word, stderr_of(done))
        self.assertEqual(self.ledger_bytes(), self.before, "a refused waiver changes nothing")

    def test_without_an_owner(self):
        self.refuses("--reason", WHY, "--expiry", UNTIL, words=["--owner"])

    def test_without_a_reason(self):
        self.refuses("--owner", OWNER, "--expiry", UNTIL, words=["--reason"])

    def test_without_an_expiry(self):
        self.refuses("--owner", OWNER, "--reason", WHY, words=["--expiry"])

    def test_with_an_owner_or_a_reason_that_shows_nothing(self):
        for blank in ("", "   ", "ㅤ", "⠀⠀"):
            with self.subTest(repr(blank)):
                self.refuses("--owner", blank, "--reason", WHY, "--expiry", UNTIL, words=["owner"])
                self.refuses("--owner", OWNER, "--reason", blank, "--expiry", UNTIL, words=["reason"])

    def test_with_an_expiry_that_is_not_a_date_or_is_already_past(self):
        for bad in ("soon", "2026-13-01", "2026-02-30", "2026-11-18"):
            with self.subTest(bad):
                self.refuses("--owner", OWNER, "--reason", WHY, "--expiry", bad, words=["expiry"])

    def test_for_a_rule_no_pack_requires(self):
        self.refuses("--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, rule_id="py-err-004", words=["py-err-004", "no pack"])

    def test_for_a_rule_that_is_in_no_ledger_and_no_catalog(self):
        self.refuses("--owner", OWNER, "--reason", WHY, "--expiry", UNTIL, rule_id="py-nope-001", words=["py-nope-001"])

    def test_a_ledger_whose_waiver_has_a_blank_owner_or_reason_does_not_validate(self):
        for field in ("owner", "reason"):
            with self.subTest(field):
                waiver = {"owner": OWNER, "reason": WHY, "expiry": UNTIL, field: "ㅤ"}
                self.ledger_path().write_text(ledger.dumps(make_ledger(accepted_instructed("py-err-003") | {"waiver": waiver})))
                done = self.cli("ledger.py", "--file", str(self.ledger_path()), "validate")
                self.assertEqual(done.returncode, 1, stdout_of(done))
                self.assertIn(field, stderr_of(done))


class SeveralPacks(PackCase):
    def setUp(self):
        super().setUp()
        self.put_rules(accepted_instructed("py-err-003"))

    def test_one_pack_requiring_and_another_not_means_required_whichever_is_read_first(self):
        for required_file, optional_file in (("a.yaml", "b.yaml"), ("b.yaml", "a.yaml")):
            with self.subTest(required_file):
                for name in ("a.yaml", "b.yaml"):
                    (self.packs / name).unlink(missing_ok=True)
                self.put_pack(pack_text(ORG, [("py-err-003", True, REASON)]), required_file)
                self.put_pack(pack_text(OTHER, [("py-err-003", False, "Not for us.")]), optional_file)
                found = self.shown()["required"]
                self.assertEqual([e["id"] for e in found], ["py-err-003"])
                self.assertEqual({p["name"] for p in found[0]["packs"]}, {ORG})
                done = self.set_status("py-err-003", "skipped")
                self.assertEqual(done.returncode, 1)
                self.assertIn(ORG, stderr_of(done))

    def test_two_packs_that_both_require_it_are_both_named(self):
        self.put_pack(pack_text(ORG, [("py-err-003", True, REASON)]), "a.yaml")
        self.put_pack(pack_text(OTHER, [("py-err-003", True, "Security asks for it.")]), "b.yaml")
        found = self.shown()["required"][0]
        self.assertEqual({(p["name"], p["reason"]) for p in found["packs"]}, {(ORG, REASON), (OTHER, "Security asks for it.")})
        message = stderr_of(self.set_status("py-err-003", "skipped"))
        for word in (ORG, OTHER, REASON, "Security asks for it."):
            self.assertIn(word, message)

    def test_a_user_level_pack_and_a_repository_pack_are_treated_alike(self):
        self.put_pack(pack_text(OTHER, [("py-err-003", True, "Asked for by the user folder.")]), "user.yaml", self.user)
        self.put_pack(pack_text(ORG, [("py-err-003", False, "Optional.")]))
        self.assertEqual(self.required_ids("--user-packs", str(self.user)), ["py-err-003"])
        refused = self.set_status("py-err-003", "skipped", "--user-packs", str(self.user))
        self.assertEqual(refused.returncode, 1)
        self.assertIn(OTHER, stderr_of(refused))
        free = self.set_status("py-err-003", "skipped")
        self.assertEqual(free.returncode, 0, stderr_of(free))


class AnIdNotInTheCatalog(PackCase):
    def setUp(self):
        super().setUp()
        self.put_pack(pack_text(rules=[("py-nope-001", True, "Our own rule."), ("py-err-003", False, "Optional.")]))
        self.put_rules(accepted_instructed("py-nope-001"), accepted_instructed("py-err-003"))

    def test_it_is_reported_and_ignored_and_does_not_fail_the_run(self):
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        shown = json.loads(done.stdout)
        self.assertEqual(shown["required"], [])
        self.assertEqual([(e["id"], e["pack"]) for e in shown["ignored"]], [("py-nope-001", ORG)])
        self.assertIn("py-nope-001", stdout_of(self.run_packs("--date", self.today)))

    def test_it_does_not_stop_a_decision_on_that_rule(self):
        done = self.set_status("py-nope-001", "skipped", "--note", "ours")
        self.assertEqual(done.returncode, 0, stderr_of(done))

    def test_it_does_not_stop_an_export(self):
        done = self.export_on()
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertIn(b"(py-nope-001)", done.stdout)


class ThePackChangesBetweenReadAndUse(PackCase):
    def setUp(self):
        super().setUp()
        self.put_rules(accepted_instructed("py-err-003"))

    def test_each_command_reads_the_file_as_it_is_then_and_keeps_no_copy(self):
        path = self.put_pack(pack_text())
        self.assertEqual(self.set_status("py-err-003", "skipped").returncode, 1)
        path.write_text(pack_text(rules=[("py-err-003", False, "No longer required.")]))
        self.assertEqual(self.required_ids(), [])
        free = self.set_status("py-err-003", "skipped")
        self.assertEqual(free.returncode, 0, stderr_of(free))
        path.write_text(pack_text())
        again = self.set_status("py-err-003", "deferred", "--revisit-after", "2027-01-01")
        self.assertEqual(again.returncode, 1)

    def test_a_pack_that_becomes_unreadable_between_two_commands_refuses_the_decision_instead_of_ignoring_the_pack(self):
        path = self.put_pack(pack_text())
        self.assertEqual(self.set_status("py-err-003", "skipped").returncode, 1)
        path.write_bytes(b"\xff\xfe not a pack")
        before = self.ledger_bytes()
        done = self.set_status("py-err-003", "skipped")
        self.assertEqual(done.returncode, 1, stderr_of(done))
        self.assertIn("org.yaml", stderr_of(done))
        self.assertEqual(self.ledger_bytes(), before)

    def test_a_pack_removed_between_two_commands_stops_requiring_anything(self):
        path = self.put_pack(pack_text())
        self.assertEqual(self.set_status("py-err-003", "skipped").returncode, 1)
        os.remove(path)
        self.assertEqual(self.set_status("py-err-003", "skipped").returncode, 0)


if __name__ == "__main__":
    unittest.main()
