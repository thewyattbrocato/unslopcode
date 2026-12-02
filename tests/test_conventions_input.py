"""What conventions.py says to a bad option value, a missing git and a scope that holds wildcard characters.

Every fixture is a real repository or a real command line; each expected message or number is stated here.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import json
import subprocess
import sys
import unittest

from convrepo import CONVENTIONS, ConventionCase, module, run_conventions

FN = "py-conv-function-case-001"
GIT_LIMIT = 2_000_000_000  # `git log -n` takes a C int; the script adds one and the shallow boundary to the cap


class TodayOption(ConventionCase):
    def history_repo(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        return repo

    def test_a_calendar_date_is_taken_and_stamps_the_rule_draft(self):
        repo = self.history_repo()
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--emit-rule", FN,
                               "--today", "2030-02-28"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('last_verified: "2030-02-28"', done.stdout)

    def test_a_value_that_is_not_a_date_is_refused_by_name_before_any_work(self):
        repo = self.history_repo()
        for value in ("garbage", "2026-13-45", "2026-02-30", "2025-02-29", "26-1-1", "20261202", "2026-W01-1", "2026-12-02T10:00",
                      "0000-01-01", "", " 2026-12-02", "２０２６-12-02"):
            with self.subTest(value=value):
                code, data, error = run_conventions(repo.dir, "--today", value)
                self.assertEqual(code, 2, error)
                self.assertEqual(data, {})
                self.assertIn("--today", error)
                self.assertIn("YYYY-MM-DD", error)
                self.assertNotIn("Traceback", error)

    def test_a_leap_day_is_a_date(self):
        repo = self.history_repo()
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--emit-rule", FN,
                               "--today", "2028-02-29"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('last_verified: "2028-02-29"', done.stdout)


class CommitCapOption(ConventionCase):
    def small_repo(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"a/m{index}.py": module(2, 0, f"m{index}")})
        return repo

    def test_a_cap_past_what_git_can_count_is_refused_with_the_largest_value(self):
        repo = self.small_repo()
        for value in (str(GIT_LIMIT + 1), "2147483648", "9223372036854775808", "99999999999999999999"):
            with self.subTest(value=value):
                code, data, error = run_conventions(repo.dir, "--max-commits", value)
                self.assertEqual(code, 2, error)
                self.assertEqual(data, {})
                self.assertIn("--max-commits", error)
                self.assertIn(str(GIT_LIMIT), error)
                self.assertNotIn("Traceback", error)

    def test_the_largest_accepted_cap_reads_the_history(self):
        data = self.conv(self.small_repo().dir, "--max-commits", str(GIT_LIMIT))
        self.assertTrue(data["history"]["available"])
        self.assertEqual(data["history"]["commits_scanned"], 3)
        self.assertNotEqual(data["history"]["note"], "git log failed")

    def test_a_cap_of_zero_is_still_refused_as_before(self):
        code, _, error = run_conventions(self.small_repo().dir, "--max-commits", "0")
        self.assertEqual(code, 2)
        self.assertIn("at least 1", error)


class GitMissing(ConventionCase):
    def run_without_git(self, root):
        empty = self.tmp() / "no-programs"
        empty.mkdir()
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(root)], capture_output=True, text=True,
                              env={"PATH": str(empty)})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_a_repository_read_with_no_git_program_says_git_could_not_be_run(self):
        repo = self.repo()
        repo.commit("ann", {"a/m.py": module(3, 0, "m")})
        data = self.run_without_git(repo.dir)
        self.assertEqual(data["mode"], "walk")
        self.assertFalse(data["history"]["available"])
        self.assertEqual(data["history"]["note"], "git could not be run")
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 3)

    def test_a_folder_that_is_no_repository_still_says_so_when_git_runs(self):
        folder = self.tmp() / "plain"
        folder.mkdir()
        (folder / "m.py").write_text(module(3, 0, "m"))
        data = self.conv(folder)
        self.assertEqual(data["history"]["note"], "no git repository here")
        self.assertEqual(self.run_without_git(folder)["history"]["note"], "git could not be run")


class ScopeWithWildcards(ConventionCase):
    def wildcard_repo(self):
        """Two directories whose names differ only where a path glob's `?` would match: `we?rd` and `weXrd`."""
        repo = self.repo()
        for index in range(11):
            repo.commit("ann" if index % 2 else "bo", {f"we?rd/m{index}.py": module(2, 0, f"a{index}"),
                                                       f"weXrd/m{index}.py": module(2, 0, f"b{index}")})
        return repo

    def draft(self, repo, scope):
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--scope", scope, "--emit-rule", FN],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_the_measure_of_a_wildcard_named_directory_counts_that_directory_only(self):
        data = self.conv(self.wildcard_repo().dir, "--scope", "we?rd")
        self.assertEqual(self.practice(data, FN)["sites"]["total"], 22)

    def test_a_draft_for_such_a_scope_says_its_path_may_match_other_directories(self):
        text = self.draft(self.wildcard_repo(), "we?rd")
        self.assertIn('- "we?rd/**"', text)
        self.assertIn("wildcard", text)
        self.assertIn("other directories", text)

    def test_a_draft_for_a_bracket_scope_says_its_path_may_match_other_directories(self):
        repo = self.repo()
        for index in range(11):
            repo.commit("ann" if index % 2 else "bo", {f"we[ab]rd/m{index}.py": module(2, 0, f"a{index}")})
        text = self.draft(repo, "we[ab]rd")
        self.assertIn('- "we[ab]rd/**"', text)
        self.assertIn("wildcard", text)
        self.assertIn("other directories", text)

    def test_a_draft_for_an_ordinary_scope_carries_no_such_note(self):
        repo = self.repo()
        for index in range(11):
            repo.commit("ann" if index % 2 else "bo", {f"app/m{index}.py": module(2, 0, f"a{index}")})
        text = self.draft(repo, "app")
        self.assertIn('- "app/**"', text)
        self.assertNotIn("wildcard", text)


if __name__ == "__main__":
    unittest.main()
