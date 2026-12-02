"""A required rule is never offered for demotion and `demote.py move` refuses it; the undo is left alone.

The rule meets the demote trigger on its own history (accepted, then skipped three times over two days), which can happen
when its decisions were recorded before the pack was installed. The oracle is the whole tree, byte by byte, before and
after a refused move, and the list of ids the offer prints.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

from demotecli import DemoteCase, EARLY_SKIPS, rule_after
import ledger
from packcli import ORG, REASON, PACK_FOLDER, pack_text, stderr_of, stdout_of
from samples import rule


class RequiredAndDemote(DemoteCase):
    def setUp(self):
        super().setUp()
        other = rule(id="py-err-004", tier="instructed", detection={"method": "script"}, instruction="Instruction for py-err-004.")
        self.build([rule_after("py-err-003", EARLY_SKIPS), rule_after("py-sql-001", EARLY_SKIPS), other])

    def require(self, *ids, name=ORG):
        folder = self.root / PACK_FOLDER
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "org.yaml").write_text(pack_text(name, [(i, True, REASON) for i in ids]))

    def test_without_a_pack_both_rules_are_offered(self):
        self.assertEqual(sorted(self.offered()), ["py-err-003", "py-sql-001"])

    def test_a_required_rule_is_not_offered_and_the_one_that_is_not_required_still_is(self):
        self.require("py-err-003")
        self.assertEqual(self.offered(), ["py-sql-001"])

    def test_the_text_offer_says_which_rule_was_left_out_and_why(self):
        self.require("py-err-003")
        done = self.cli("demote.py", "candidates", "--repo", str(self.root))
        self.assertEqual(done.returncode, 0, stderr_of(done))
        text = stdout_of(done)
        self.assertIn("py-sql-001", text)
        for word in ("py-err-003", "required", ORG):
            self.assertIn(word, text)

    def test_a_move_of_a_required_rule_is_refused_naming_the_pack_and_the_reason_and_changes_nothing(self):
        self.require("py-err-003")
        before = self.tree()
        for extra in ((), ("--write",)):
            done = self.move("py-err-003", *extra)
            self.assertEqual(done.returncode, 1, stdout_of(done))
            message = stderr_of(done)
            for word in ("py-err-003", "required", ORG, REASON):
                self.assertIn(word, message)
            self.assertNotIn("Traceback", message)
            self.assert_nothing_changed(before)

    def test_a_rule_whose_requirement_is_waived_is_still_never_moved(self):
        self.require("py-err-003")
        done = self.cli("ledger.py", "--file", str(self.root / ledger.DEFAULT_FILE), "waive", "py-err-003",
                        "--owner", "Dana Lee", "--reason", "Next quarter.", "--expiry", "2099-01-01")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        before = self.tree()
        refused = self.move("py-err-003", "--write")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("required", stderr_of(refused))
        self.assert_nothing_changed(before)
        self.assertNotIn("py-err-003", self.offered())

    def test_the_rule_that_is_not_required_still_moves_and_is_undone_as_before(self):
        self.require("py-err-003")
        done = self.move("py-sql-001", "--write")
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(self.ledger_rule("py-sql-001")["status"], "demoted")

    def test_a_pack_that_cannot_be_read_stops_the_offer_and_the_move_instead_of_being_ignored(self):
        folder = self.root / PACK_FOLDER
        folder.mkdir(parents=True)
        (folder / "bad.yaml").write_bytes(b"\xff\xfe")
        before = self.tree()
        listing = self.cli("demote.py", "candidates", "--repo", str(self.root))
        self.assertEqual(listing.returncode, 1, stdout_of(listing))
        self.assertIn("bad.yaml", stderr_of(listing))
        done = self.move("py-err-003", "--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn("bad.yaml", stderr_of(done))
        self.assert_nothing_changed(before)

    def test_a_user_level_pack_named_by_the_flag_protects_the_rule_too(self):
        user = self.scratch / "user-packs"
        user.mkdir()
        (user / "u.yaml").write_text(pack_text("org/user@1.0.0", [("py-err-003", True, REASON)]))
        self.assertEqual(sorted(self.offered()), ["py-err-003", "py-sql-001"])
        listed = self.candidates("--user-packs", str(user))
        self.assertEqual([c["id"] for c in listed["candidates"]], ["py-sql-001"])
        before = self.tree()
        done = self.move("py-err-003", "--write", "--user-packs", str(user))
        self.assertEqual(done.returncode, 1)
        self.assert_nothing_changed(before)


    def test_the_move_command_the_offer_prints_keeps_the_user_folder_flag_so_it_cannot_be_run_without_it(self):
        user = self.scratch / "user-packs"
        user.mkdir()
        (user / "u.yaml").write_text(pack_text("org/user@1.0.0", [("py-err-003", True, REASON)]))
        done = self.cli("demote.py", "candidates", "--repo", str(self.root), "--user-packs", str(user))
        self.assertEqual(done.returncode, 0, stderr_of(done))
        printed = [line for line in stdout_of(done).splitlines() if "demote.py move py-sql-001" in line]
        self.assertEqual(len(printed), 1, stdout_of(done))
        self.assertIn(f"--user-packs {user}", printed[0])


class UndoingAMoveIsNotBlocked(DemoteCase):
    def test_a_required_rule_that_was_demoted_before_the_pack_came_can_still_be_promoted_back(self):
        self.lived([], EARLY_SKIPS, rule_id="py-err-003")
        moved = self.move("py-err-003", "--write")
        self.assertEqual(moved.returncode, 0, stderr_of(moved))
        folder = self.root / PACK_FOLDER
        folder.mkdir(parents=True)
        (folder / "org.yaml").write_text(pack_text(rules=[("py-err-003", True, REASON)]))
        back = self.promote("py-err-003", "--write")
        self.assertEqual(back.returncode, 0, stderr_of(back))
        self.assertEqual(self.ledger_rule("py-err-003")["status"], "accepted")


if __name__ == "__main__":
    unittest.main()
