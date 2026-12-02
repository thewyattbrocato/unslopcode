"""The sign-off check, run as a command against real scratch git repositories.

Each case builds a pull request with plain git (a base commit, then the contributor's commits on a branch, signed with
git's own `-s` or with a written trailer) and runs scripts/check_signoff.py on the range. The expected verdict and the
commits it must name come from how the scenario was built, never from the script.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import unittest

import guardkit
from guardkit import CASEY, DANA, OWNER, OWNER_LOGIN, PullRequest, owner_private_address, run_signoff
from releasekit import ScratchCase

OWNER_FLAG = ("--owner-email", OWNER[1])


class Verdicts(ScratchCase):
    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_signed_off_by_its_author_passes(self):
        pull = self.pull()
        pull.commit("add a rule", signoff=True)
        done = run_signoff(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_with_no_sign_off_fails_and_only_that_commit_is_named(self):
        pull = self.pull()
        good = pull.commit("signed change", signoff=True)
        bad = pull.commit("forgot the sign-off")
        done = run_signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(bad[:12], done.stdout)
        self.assertNotIn(good[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_commit_of_the_pull_request_is_judged_not_only_the_last_one(self):
        for order in ((False, True), (True, False), (False, False)):
            with self.subTest(order=order):
                pull = self.pull(f"pr-{int(order[0])}{int(order[1])}")
                shas = [pull.commit(f"change {i}", signoff=signed) for i, signed in enumerate(order)]
                done = run_signoff(pull)
                self.assertEqual(done.returncode, 1, done.stdout)
                for sha, signed in zip(shas, order):
                    self.assertEqual(sha[:12] in done.stdout, not signed)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sign_off_by_someone_other_than_the_author_does_not_count(self):
        pull = self.pull()
        sha = pull.commit("written by Dana, signed by Casey", author=DANA, committer=CASEY, signoff=True)
        done = run_signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sign_off_that_differs_from_the_author_in_the_name_or_in_the_address_fails(self):
        trailers = {
            "right name, another address": f"Signed-off-by: {CASEY[0]} <other@example.test>",
            "right address, another name": f"Signed-off-by: Somebody Else <{CASEY[1]}>",
            "an address with no name": f"Signed-off-by: <{CASEY[1]}>",
            "no address": f"Signed-off-by: {CASEY[0]}",
        }
        for label, trailer in trailers.items():
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-").replace(",", ""))
                sha = pull.commit(f"a change\n\n{trailer}")
                done = run_signoff(pull)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_case_and_spacing_do_not_matter_and_one_matching_line_among_several_is_enough(self):
        message = (f"a change\n\nSigned-off-by: Pat Reviewer <pat@example.test>\n"
                   f"signed-off-by:   {CASEY[0].upper()}   <{CASEY[1].upper()}>\n")
        pull = self.pull()
        pull.commit(message)
        done = run_signoff(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sign_off_line_that_ends_in_a_windows_line_ending_counts(self):
        pull = self.pull()
        pull.commit(f"a change\r\n\r\nSigned-off-by: {CASEY[0]} <{CASEY[1]}>\r\n", extra=["--cleanup=verbatim"])
        done = run_signoff(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sign_off_only_counts_at_the_start_of_a_line(self):
        pull = self.pull()
        sha = pull.commit(f"a change that quotes it: Signed-off-by: {CASEY[0]} <{CASEY[1]}>")
        done = run_signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_commits_that_were_on_the_base_before_the_pull_request_are_not_judged(self):
        pull = self.pull()
        pull.repo.git("switch", "-q", "main")
        pull.repo.write("earlier.txt", "an earlier, unsigned change by an outsider\n")
        newer_base = pull.repo.commit("an earlier unsigned change", author=DANA, committer=DANA)
        pull.repo.git("switch", "-q", "pr")
        pull.repo.git("rebase", "-q", "main")
        pull.commit("a signed change", signoff=True)
        done = run_signoff(pull, base=newer_base)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_merge_of_the_base_into_the_pull_request_is_not_judged_but_the_commits_around_it_are(self):
        pull = self.pull()
        pull.commit("first, signed", signoff=True)
        new_base = pull.advance_base_and_merge_it_in()
        done = run_signoff(pull, base=new_base)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        late = pull.commit("after the merge, unsigned")
        done = run_signoff(pull, base=new_base)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(late[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pull_request_with_no_commits_of_its_own_passes(self):
        pull = self.pull()
        done = run_signoff(pull, head=pull.base)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_writes_nothing_to_the_repository(self):
        pull = self.pull()
        pull.commit("unsigned")
        before, refs = pull.untouched(), pull.repo.refs()
        run_signoff(pull)
        self.assertEqual((pull.untouched(), pull.repo.refs()), (before, refs))
        self.assertEqual(pull.repo.git("status", "--porcelain"), "")


class OwnerIdentity(ScratchCase):
    """The project owner's own commits are exempt, by the address on the commit's author line, and nobody else's are."""

    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unsigned_commit_by_the_owner_identity_passes_when_that_identity_is_named(self):
        pull = self.pull()
        pull.commit("the owner's own change", author=OWNER)
        done = run_signoff(pull, *OWNER_FLAG)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_commit_fails_when_no_owner_identity_is_named(self):
        pull = self.pull()
        sha = pull.commit("the owner's own change", author=OWNER)
        done = run_signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_exemption_belongs_to_the_owners_commits_alone(self):
        pull = self.pull()
        owner_commit = pull.commit("owner's change", author=OWNER)
        outsider = pull.commit("an outsider's unsigned change", author=CASEY)
        done = run_signoff(pull, *OWNER_FLAG)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(outsider[:12], done.stdout)
        self.assertNotIn(owner_commit[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_owner_is_known_by_the_address_and_not_by_the_name(self):
        pull = self.pull()
        sha = pull.commit("an outsider with the owner's name", author=(OWNER[0], CASEY[1]))
        done = run_signoff(pull, *OWNER_FLAG)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_address_is_compared_without_regard_to_case_and_the_option_can_be_repeated(self):
        pull = self.pull()
        pull.commit("owner, upper case", author=(OWNER[0], OWNER[1].upper()))
        pull.commit("second identity", author=DANA)
        done = run_signoff(pull, "--owner-email", OWNER[1], "--owner-email", DANA[1])
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_owner_commit_that_is_signed_off_anyway_passes_too(self):
        pull = self.pull()
        pull.commit("owner, signed", author=OWNER, signoff=True)
        done = run_signoff(pull, *OWNER_FLAG)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)


class OwnerAccount(ScratchCase):
    """The owner can also be named by GitHub account: the private address of that account, in either of its two shapes."""

    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unsigned_commit_by_the_private_address_of_the_named_account_passes_in_either_shape(self):
        for label, address in (("with a number", owner_private_address()), ("without one", owner_private_address(number="").lstrip("+")),
                               ("in upper case", owner_private_address().upper())):
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-"))
                pull.commit("the owner's own change", author=(OWNER[0], address))
                done = run_signoff(pull, "--owner-login", OWNER_LOGIN)
                self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_commit_fails_without_the_login_and_a_commit_by_another_account_fails_with_it(self):
        pull = self.pull()
        mine = pull.commit("the owner's own change", author=(OWNER[0], owner_private_address()))
        done = run_signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn(mine[:12], done.stdout)
        for label, address in (("another account", owner_private_address("mallory-mal")),
                               ("a login that only ends like the owner's", owner_private_address("evil-" + OWNER_LOGIN)),
                               ("a login that only starts like the owner's", owner_private_address(OWNER_LOGIN + "-two")),
                               ("an address on another host", "1234567+" + OWNER_LOGIN + "@" + "example.test")):
            with self.subTest(label):
                other = self.pull("pr-" + label.replace(" ", "-").replace("'", ""))
                sha = other.commit("an outsider", author=(OWNER[0], address))
                done = run_signoff(other, "--owner-login", OWNER_LOGIN)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_login_that_is_not_an_account_name_is_a_usage_error(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        for login in ("two words", "-lead", "trail-", "", "a*b"):
            with self.subTest(login):
                done = run_signoff(pull, "--owner-login", login)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)


class UsageErrors(ScratchCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bad_call_exits_two_and_says_so_on_the_error_stream_only(self):
        pull = PullRequest(self.tmp / "pr")
        pull.commit("unsigned")
        calls = {
            "an unknown base": ("--repo", str(pull.dir), "--base", "0" * 40, "--head", pull.head()),
            "an unknown head": ("--repo", str(pull.dir), "--base", pull.base, "--head", "no-such-branch"),
            "no head": ("--repo", str(pull.dir), "--base", pull.base),
            "no base": ("--repo", str(pull.dir), "--head", pull.head()),
            "a base that is an option": ("--repo", str(pull.dir), "--base=--all", "--head", pull.head()),
            "a head that is an option": ("--repo", str(pull.dir), "--base", pull.base, "--head=--all"),
            "a folder that is no repository": ("--repo", str(self.tmp), "--base", pull.base, "--head", pull.head()),
        }
        for label, args in calls.items():
            with self.subTest(label):
                done = guardkit.run_script(guardkit.SIGNOFF, *args)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)
                self.assertNotEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
