"""The pull-request scan, run as a command against real scratch git repositories.

scripts/scan_pull_request.py reads a pull request's changed files, its commit messages and (from the environment) its
title and body, and runs scripts/release_scan.py over them with the built-in patterns only (home and temporary folders,
email addresses). Each case builds a pull request with plain git and plants what those patterns look for, written in
pieces (tests/guardkit.py) so this folder holds none of it. Naming shapes of internal tooling are not built in: a made-up
patterns file stands in for the owner's private one, and the cases show they are found only through it. What must be
found and what must not comes from how the scenario was built.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import unittest

import guardkit
from guardkit import (BRANCH, CASEY, HOME_PATH, OWNER, OWNER_LOGIN, PERSONAL_EMAIL, PRIVATE_PATTERNS, TASK_ID, TEMP_PATH,
                      PullRequest, owner_private_address, run_pr_scan)
from releasekit import ScratchCase

PLANTS = {"a home folder": HOME_PATH, "a personal address": PERSONAL_EMAIL}
PRIVATE = {"a task id": TASK_ID, "a branch name": BRANCH}
ALLOWLIST = "release/scan-allowlist.txt"
# Where the scan reads a commit message, the title and the body from, so a report can say which one held a hit.
TEXT_DIR = ".pull-request-text"


class Base(ScratchCase):
    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name)

    def assertFound(self, done, *planted: str) -> None:
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for text in planted:
            self.assertNotIn(text, done.stdout + done.stderr, "a report never prints what it found")

    def assertClean(self, done) -> None:
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertIn("0 hits", done.stdout)


class ChangedFiles(Base):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_change_passes(self):
        pull = self.pull()
        pull.commit("add a note", files={"docs/note.md": "nothing private here\n"}, signoff=True)
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_kind_of_built_in_hit_planted_in_a_changed_file_fails_the_scan(self):
        for label, plant in PLANTS.items():
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-"))
                pull.commit("add a note", files={"docs/note.md": f"see {plant} for more\n"})
                self.assertFound(run_pr_scan(pull), plant)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_a_file_name_fails_the_scan(self):
        pull = self.pull()
        pull.commit("add a file", files={f"docs/{PERSONAL_EMAIL}.md": "plain text\n"})
        self.assertFound(run_pr_scan(pull), PERSONAL_EMAIL)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_the_pull_request_did_not_touch_is_not_scanned(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", f"an old note naming {HOME_PATH}\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.commit("an unrelated change", files={"docs/other.md": "fine\n"})
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_the_pull_request_adds_to_a_touched_file_fails_and_removing_it_passes(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", "an old note\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.commit("touch it", files={"docs/old.md": f"an old note naming {HOME_PATH}\nand more\n"})
        self.assertFound(run_pr_scan(pull), HOME_PATH)
        pull.commit("fix it", files={"docs/old.md": "an old note\nand more\n"})
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_the_pull_request_deletes_is_not_scanned(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", f"an old note naming {HOME_PATH}\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.repo.remove("docs/old.md")
        pull.commit("remove the old note", files={"docs/other.md": "fine\n"})
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_renamed_file_is_scanned_at_its_new_path(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", f"an old note naming {HOME_PATH}\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.repo.git("mv", "docs/old.md", "docs/moved.md")
        pull.commit("rename it", files={})
        done = run_pr_scan(pull)
        self.assertFound(done, HOME_PATH)
        self.assertIn("docs/moved.md", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_what_the_final_state_of_the_branch_holds_is_what_is_judged_for_files(self):
        pull = self.pull()
        pull.commit("add it", files={"docs/note.md": f"naming {HOME_PATH}\n"})
        pull.commit("take it out again", files={"docs/note.md": "clean now\n"})
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_ignore_rule_the_pull_request_adds_does_not_hide_a_file_from_the_scan(self):
        pull = self.pull()
        pull.repo.write(".gitignore", "*.md\n")
        pull.repo.write("docs/note.md", f"naming {HOME_PATH}\n")
        pull.repo.git("add", "--force", ".gitignore", "docs/note.md")  # the ignored file is committed anyway, as a contributor can
        pull.commit("ignore and add", files={})
        self.assertIn("docs/note.md", pull.repo.git("ls-tree", "-r", "--name-only", "HEAD"))
        self.assertFound(run_pr_scan(pull), HOME_PATH)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_binary_file_is_scanned_too(self):
        pull = self.pull()
        pull.repo.write("data.bin", b"\x00\x01\x02" + HOME_PATH.encode() + b"\x00")
        pull.commit("add a binary file", files={})
        self.assertFound(run_pr_scan(pull), HOME_PATH)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_report_says_that_only_the_built_in_patterns_ran(self):
        pull = self.pull()
        pull.commit("add a note", files={"docs/note.md": "plain\n"})
        done = run_pr_scan(pull)
        self.assertIn("private terms were not checked", done.stdout)


class CommitMessages(Base):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_kind_of_built_in_hit_in_a_commit_message_fails_the_scan(self):
        for label, plant in PLANTS.items():
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-"))
                sha = pull.commit(f"add a note\n\nWorked out in {plant} first.")
                done = run_pr_scan(pull)
                self.assertFound(done, plant)
                self.assertIn(f"{TEXT_DIR}/commit-{sha[:12]}.txt", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_hit_in_any_commit_of_the_pull_request_fails_it_not_only_the_last(self):
        pull = self.pull()
        pull.commit(f"first, naming {HOME_PATH}")
        pull.commit("second, clean")
        self.assertFound(run_pr_scan(pull), HOME_PATH)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_sign_off_line_of_a_contributor_with_a_real_address_is_not_a_hit(self):
        pull = self.pull()
        author = ("Pat Person", PERSONAL_EMAIL)
        pull.commit("add a note", author=author, signoff=True)
        pull.commit("add another note\n\nCo-authored-by: Sam Second <" + PERSONAL_EMAIL + ">", author=author, signoff=True)
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pasted_trailer_with_more_on_the_line_is_still_scanned_and_a_whole_trailer_is_not(self):
        for label, line in {
            "a sign-off with a path after the name": f"Signed-off-by: Casey {HOME_PATH}",
            "a co-author with a path after the address": f"Co-authored-by: Dana <dana@example.test> see {HOME_PATH}",
            "a lower-case sign-off with a path after the address": f"signed-off-by: Casey <{CASEY[1]}> {HOME_PATH}",
        }.items():
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-"))
                sha = pull.commit(f"add a note\n\n{line}")
                done = run_pr_scan(pull)
                self.assertFound(done, HOME_PATH)
                self.assertIn(f"{TEXT_DIR}/commit-{sha[:12]}.txt", done.stdout)
        whole = self.pull("pr-whole")
        whole.commit(f"add a note\n\nSigned-off-by: Pat Person <{PERSONAL_EMAIL}>\r\nCo-authored-by: Sam Second <{PERSONAL_EMAIL}>  ")
        self.assertClean(run_pr_scan(whole))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_address_in_the_body_of_a_message_is_still_a_hit(self):
        pull = self.pull()
        pull.commit(f"add a note\n\nask {PERSONAL_EMAIL} about it", author=CASEY, signoff=True)
        self.assertFound(run_pr_scan(pull), PERSONAL_EMAIL)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_was_on_the_base_already_is_not_scanned(self):
        pull = self.pull()
        pull.repo.write("x.txt", "x\n")
        pull.base = pull.repo.commit(f"older commit naming {HOME_PATH}", author=OWNER, committer=OWNER)
        pull.commit("a clean change", signoff=True)
        self.assertClean(run_pr_scan(pull))


class PullRequestText(Base):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_title_and_body_pass(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        self.assertClean(run_pr_scan(pull, title="Add a note", body="What changed: one note.\n- [x] tests run\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_each_kind_of_built_in_hit_in_the_title_or_the_body_fails_the_scan(self):
        for label, plant in PLANTS.items():
            for field in ("title", "body"):
                with self.subTest(label=label, field=field):
                    pull = self.pull(f"pr-{field}-" + label.replace(" ", "-"))
                    pull.commit("add a note", signoff=True)
                    text = f"as discussed in {plant}"
                    done = run_pr_scan(pull, **{field: text})
                    self.assertFound(done, plant)
                    self.assertIn(f"{TEXT_DIR}/{field}.txt", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_or_empty_title_and_body_are_fine(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        self.assertClean(run_pr_scan(pull))
        self.assertClean(run_pr_scan(pull, title="", body=""))


def line_hash(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


class Allowlist(Base):
    """Only the hash-bound `approved-line` entries of the list the target branch already holds are honoured, and only on the
    lines a pull request adds. A path entry never hides a hit, and an entry the pull request brings is never read."""

    def listed_base(self, name: str, allowlist: str, files=None) -> PullRequest:
        pull = self.pull(name)
        for path, text in (files or {}).items():
            pull.repo.write(path, text)
        pull.repo.write(ALLOWLIST, allowlist)
        pull.base = pull.repo.commit("a reviewed list", author=OWNER, committer=OWNER)
        return pull

    def patterns(self) -> str:
        return str(self.outside("patterns.txt", PRIVATE_PATTERNS))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_entry_for_the_email_category_does_not_hide_an_address_the_pull_request_adds(self):
        pull = self.listed_base("pr", "email README.md\n")
        pull.commit("edit the readme", files={"README.md": f"the base\nwrite to {PERSONAL_EMAIL}\n"})
        self.assertFound(run_pr_scan(pull), PERSONAL_EMAIL)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_entry_for_the_home_path_category_does_not_hide_a_path_the_pull_request_adds(self):
        pull = self.listed_base("pr", "home-path tests/test_*.py\n", {"tests/test_a.py": "x = 1\n"})
        pull.commit("edit the test", files={"tests/test_a.py": f"x = 1\ny = '{HOME_PATH}'\n"})
        self.assertFound(run_pr_scan(pull), HOME_PATH)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_entry_never_hides_a_hit_the_pull_request_adds_in_any_category(self):
        for category, plant in (("home-path", HOME_PATH), ("temp-path", TEMP_PATH), ("email", PERSONAL_EMAIL)):
            with self.subTest(category):
                pull = self.listed_base("pr-" + category, f"{category} docs/*.md\n", {"docs/new.md": "old line\n"})
                pull.commit("add a line and a file", files={"docs/new.md": f"old line\nsee {plant}\n", "docs/added.md": f"see {plant}\n"})
                done = run_pr_scan(pull)
                self.assertFound(done, plant)
                self.assertNotIn("suppressed", done.stdout)
                self.assertIn("docs/new.md", done.stdout)
                self.assertIn("docs/added.md", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_already_holds_a_hit_passes_when_the_pull_request_adds_only_a_clean_line(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", f"an old note naming {HOME_PATH}\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.commit("add a clean line", files={"docs/old.md": f"an old note naming {HOME_PATH}\na clean line\n"})
        self.assertClean(run_pr_scan(pull))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_hit_line_is_reported_once_for_the_added_line_and_not_for_the_old_one(self):
        pull = self.pull()
        pull.repo.write("docs/old.md", f"first {HOME_PATH}\nmiddle\n")
        pull.base = pull.repo.commit("old note", author=OWNER, committer=OWNER)
        pull.commit("add a hit line", files={"docs/old.md": f"first {HOME_PATH}\nmiddle\nthird {HOME_PATH}\n"})
        done = run_pr_scan(pull)
        self.assertFound(done, HOME_PATH)
        self.assertEqual(done.stdout.count("hit category="), 1, done.stdout)
        self.assertIn("path=docs/old.md line=3", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_modified_binary_file_is_still_scanned_whole(self):
        pull = self.pull()
        pull.repo.write("data.bin", b"\x00\x01old")
        pull.base = pull.repo.commit("a binary file", author=OWNER, committer=OWNER)
        pull.repo.write("data.bin", b"\x00\x01new " + HOME_PATH.encode() + b"\x00")
        pull.commit("change the binary file", files={})
        self.assertFound(run_pr_scan(pull), HOME_PATH)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_approved_by_hash_in_the_base_list_passes_and_nothing_else_does(self):
        approved = f"Copyright {TASK_ID} and others"
        pull = self.listed_base("pr", f"approved-line NOTICE {line_hash(approved)}\n", {"NOTICE": "a notice\n"})
        pull.commit("edit the notice", files={"NOTICE": f"a notice\n{approved}\n"})
        self.assertClean(run_pr_scan(pull, "--patterns-file", self.patterns()))
        pull.commit("same term on another line", files={"NOTICE": f"a notice\n{approved}\nalso {TASK_ID}\n"})
        self.assertFound(run_pr_scan(pull, "--patterns-file", self.patterns()), TASK_ID)
        other = self.listed_base("other", f"approved-line NOTICE {line_hash(approved)}\n", {"NOTICE": "a notice\n"})
        other.commit("the approved line in another file", files={"NOTICE.txt": f"{approved}\n"})
        self.assertFound(run_pr_scan(other, "--patterns-file", self.patterns()), TASK_ID)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_approved_line_that_the_pull_request_changes_by_one_character_is_reported(self):
        approved = f"Copyright {TASK_ID} and others"
        pull = self.listed_base("pr", f"approved-line NOTICE {line_hash(approved)}\n", {"NOTICE": f"{approved}\n"})
        pull.commit("change the line", files={"NOTICE": f"{approved}.\n"})
        self.assertFound(run_pr_scan(pull, "--patterns-file", self.patterns()), TASK_ID)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_approved_line_entry_the_pull_request_adds_for_its_own_hit_is_not_honoured(self):
        own = f"owned {TASK_ID}"
        pull = self.listed_base("pr", "home-path docs/other.md\n", {"docs/other.md": "fine\n"})
        pull.commit("a new line and its own entry", files={
            "docs/new.md": f"{own}\n", ALLOWLIST: f"approved-line docs/new.md {line_hash(own)}\n"})
        self.assertFound(run_pr_scan(pull, "--patterns-file", self.patterns()), TASK_ID)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_approved_line_entry_in_the_base_list_is_a_usage_error(self):
        pull = self.listed_base("pr", "approved-line NOTICE not-a-hash\n", {"NOTICE": "a notice\n"})
        pull.commit("edit the notice", files={"NOTICE": "a notice\nmore\n"})
        done = run_pr_scan(pull)
        self.assertEqual((done.returncode, done.stdout.count("hits")), (2, 0), done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_no_list_on_the_target_branch_nothing_is_let_through(self):
        pull = self.pull()
        pull.commit("a fixture", files={"docs/fixture.md": f"names {HOME_PATH}\n", ALLOWLIST: "home-path docs/fixture.md\n"})
        self.assertFound(run_pr_scan(pull), HOME_PATH)


class Plumbing(Base):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_writes_nothing_to_the_repository(self):
        pull = self.pull()
        pull.commit("add a note", files={"docs/note.md": f"naming {HOME_PATH}\n"})
        before, refs = pull.untouched(), pull.repo.refs()
        run_pr_scan(pull)
        self.assertEqual((pull.untouched(), pull.repo.refs()), (before, refs))
        self.assertEqual(pull.repo.git("status", "--porcelain"), "")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_changed_file_at_the_place_the_commit_texts_are_read_from_is_refused(self):
        pull = self.pull()
        pull.commit("add a note", files={TEXT_DIR + "/title.txt": f"naming {HOME_PATH}\n"})
        done = run_pr_scan(pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_allow_email_option_lets_the_named_address_through_in_a_file_and_no_other(self):
        pull = self.pull()
        pull.commit("add notes", files={"docs/a.md": f"write to {PERSONAL_EMAIL}\n"})
        self.assertFound(run_pr_scan(pull), PERSONAL_EMAIL)
        self.assertClean(run_pr_scan(pull, "--allow-email", PERSONAL_EMAIL))
        pull.commit("add another", files={"docs/b.md": "write to " + "else" + "@" + "gmail" + ".com\n"})
        self.assertFound(run_pr_scan(pull, "--allow-email", PERSONAL_EMAIL))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bad_call_exits_two(self):
        pull = self.pull()
        pull.commit("add a note")
        calls = {
            "an unknown base": ("--repo", str(pull.dir), "--base", "0" * 40, "--head", pull.head()),
            "an unknown head": ("--repo", str(pull.dir), "--base", pull.base, "--head", "no-such-branch"),
            "no head": ("--repo", str(pull.dir), "--base", pull.base),
            "a base that is an option": ("--repo", str(pull.dir), "--base=--all", "--head", pull.head()),
            "a folder that is no repository": ("--repo", str(self.tmp), "--base", pull.base, "--head", pull.head()),
        }
        for label, args in calls.items():
            with self.subTest(label):
                done = guardkit.run_script(guardkit.PR_SCAN, *args)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)


class PrivateTerms(Base):
    """The scan job has no patterns file, so it is a first filter: the owner's own run with one finds what it cannot."""

    def patterns(self) -> str:
        return str(self.outside("patterns.txt", PRIVATE_PATTERNS))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_naming_shape_of_internal_tooling_is_not_built_in_so_the_scan_without_a_patterns_file_passes_it(self):
        pull = self.pull()
        pull.commit(f"work on {BRANCH}", files={"docs/note.md": f"task {TASK_ID}\n"}, signoff=True)
        self.assertClean(run_pr_scan(pull, title=f"about {TASK_ID}", body=f"branch {BRANCH}"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_a_patterns_file_each_naming_shape_is_found_in_a_file_a_message_the_title_and_the_body(self):
        for label, plant in PRIVATE.items():
            for place in ("file", "message", "title", "body"):
                with self.subTest(label=label, place=place):
                    pull = self.pull(f"pr-{place}-" + label.replace(" ", "-"))
                    text = f"see {plant} here"
                    kwargs = {"title": text} if place == "title" else {"body": text} if place == "body" else {}
                    if place == "file":
                        sha = pull.commit("add a note", files={"docs/note.md": text + "\n"})
                    elif place == "message":
                        sha = pull.commit(f"add a note\n\n{text}")
                    else:
                        sha = pull.commit("add a note")
                    done = run_pr_scan(pull, "--patterns-file", self.patterns(), **kwargs)
                    self.assertFound(done, plant)
                    where = {"file": "docs/note.md", "message": f"{TEXT_DIR}/commit-{sha[:12]}.txt", "title": f"{TEXT_DIR}/title.txt",
                             "body": f"{TEXT_DIR}/body.txt"}[place]
                    self.assertIn(where, done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_clean_pull_request_passes_with_a_patterns_file_too(self):
        pull = self.pull()
        pull.commit("add a note", files={"docs/note.md": "nothing private\n"}, signoff=True)
        self.assertClean(run_pr_scan(pull, "--patterns-file", self.patterns()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_patterns_file_inside_the_repository_is_refused(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        inside = pull.dir / "patterns.txt"
        inside.write_text(PRIVATE_PATTERNS, encoding="utf-8")
        done = run_pr_scan(pull, "--patterns-file", str(inside))
        self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)


class OwnerAddress(Base):
    """The owner's own private address is let through in a changed file, by the account's login and no other."""

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_private_address_of_the_named_account_is_let_through_in_either_shape_and_nobody_elses(self):
        for label, address in (("with a number", owner_private_address()), ("without one", owner_private_address(number="").lstrip("+"))):
            with self.subTest(label):
                pull = self.pull("pr-" + label.replace(" ", "-"))
                pull.commit("name the owner", files={"docs/owner.md": f"owner: {address}\n"}, signoff=True)
                self.assertFound(run_pr_scan(pull), address)
                self.assertClean(run_pr_scan(pull, "--owner-login", OWNER_LOGIN))
        other = self.pull("other")
        other.commit("name someone else", files={"docs/other.md": f"someone: {owner_private_address('mallory-mal')}\n"}, signoff=True)
        self.assertFound(run_pr_scan(other, "--owner-login", OWNER_LOGIN))
        lookalike = self.pull("lookalike")
        lookalike.commit("name a lookalike", files={"docs/other.md": f"someone: {owner_private_address('evil-' + OWNER_LOGIN)}\n"}, signoff=True)
        self.assertFound(run_pr_scan(lookalike, "--owner-login", OWNER_LOGIN))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_login_that_is_not_an_account_name_is_a_usage_error(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        for login in ("two words", "-lead", "trail-", ""):
            with self.subTest(login):
                done = run_pr_scan(pull, "--owner-login", login)
                self.assertEqual((done.returncode, done.stdout), (2, ""), done.stderr)


if __name__ == "__main__":
    unittest.main()
