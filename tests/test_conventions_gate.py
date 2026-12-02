"""The proposal gate measures the practice, not the window: commits that carried it, and files the tree read.

Each fixture is a real repository; every expected number is counted by the test from what it planted.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import subprocess
import sys
import unittest

from convrepo import CONVENTIONS, ConventionCase, module

FN = "py-conv-function-case-001"
MIN_PRACTICE_COMMITS = 5  # the threshold the reference and the card state


def emit(repo, *args):
    return subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--emit-rule", FN, *args],
                          capture_output=True, text=True)


class CommitsThatCarryThePractice(ConventionCase):
    def carried(self, carrying: int, window: int = 10):
        """`carrying` commits alternate ann and bo adding 3 following defs each; padding commits that edit a Python
        file without adding a def bring the commits touching Python files to `window`."""
        repo = self.repo()
        for index in range(carrying):
            repo.commit("ann" if index % 2 == 0 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        for index in range(window - carrying):
            repo.commit("ann" if index % 2 else "bo", {"a/note.py": f"n = {index}\n"})
        return repo

    def two_commit_repo(self):
        # ann adds 12 defs (in three files) in one commit, bo 3 in the next; eight more commits touch a Python file and add no def
        repo = self.repo()
        repo.commit("ann", {f"a/big{i}.py": module(4, 0, f"big{i}") for i in range(3)})
        repo.commit("bo", {"a/small.py": module(3, 0, "small")})
        for index in range(8):
            repo.commit("ann" if index % 2 else "bo", {"a/note.py": f"n = {index}\n"})
        return repo

    def test_two_commits_in_a_window_of_ten_are_not_a_convention(self):
        data = self.conv(self.two_commit_repo().dir)
        result = self.practice(data, FN)
        self.assertEqual(data["history"]["commits_scanned"], 10)
        self.assertEqual(result["verdict"], "consistent")
        self.assertEqual(result["authors"]["substantial"], 2)
        self.assertEqual(result["authors"]["practice_commits"], 2)
        self.assertFalse(result["proposed"])
        self.assertEqual(data["proposals"], [])
        self.assertIn("2 commits", result["reason"])
        self.assertEqual(result["corroboration"]["level"], "none")

    def test_the_rule_file_flag_refuses_it_too(self):
        done = emit(self.two_commit_repo())
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, "")
        self.assertIn("is not proposed", done.stderr)

    def test_one_author_importing_everything_in_one_commit_is_not_a_convention(self):
        repo = self.repo()
        repo.commit("ann", {f"a/m{i}.py": module(5, 0, f"m{i}") for i in range(4)})
        repo.commit("bo", {"a/b.py": module(3, 0, "b")})
        for index in range(8):
            repo.commit("bo" if index % 2 else "ann", {"a/note.py": f"n = {index}\n"})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["authors"]["substantial"], 2)
        self.assertEqual(result["authors"]["practice_commits"], 2)
        self.assertFalse(result["proposed"])

    def test_five_commits_that_carry_the_practice_are_the_fewest_that_are_proposed(self):
        four = self.practice(self.conv(self.carried(MIN_PRACTICE_COMMITS - 1).dir), FN)
        five = self.practice(self.conv(self.carried(MIN_PRACTICE_COMMITS).dir), FN)
        self.assertEqual((four["authors"]["practice_commits"], five["authors"]["practice_commits"]), (4, 5))
        self.assertEqual((four["authors"]["substantial"], five["authors"]["substantial"]), (2, 2))
        self.assertFalse(four["proposed"])
        self.assertIn("4 commits", four["reason"])
        self.assertTrue(five["proposed"])

    def test_only_commits_of_authors_who_reached_three_sites_carry_the_practice(self):
        repo = self.repo()
        for index in range(5):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        for index in range(4):  # bo: four commits of one def each, four sites: substantial
            repo.commit("bo", {f"b/s{index}.py": module(1, 0, f"s{index}")})
        repo.commit("cy", {"c/stray.py": module(1, 0, "stray")})  # one stray def: cy is not substantial
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["authors"]["following"], 3)
        self.assertEqual(result["authors"]["substantial"], 2)
        self.assertEqual(result["authors"]["practice_commits"], 9)

    def test_the_rule_says_how_many_commits_carried_the_practice(self):
        done = emit(self.carried(6, window=12))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("in 6 of the last 12 commits", done.stdout)


class FilesTheTreeRead(ConventionCase):
    """An author is credited only for files the tree scan opened and counted; a file it could not or did not read is not evidence."""

    def ten_by_ann(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        return repo

    def test_an_author_who_only_added_a_file_over_two_mib_is_not_counted(self):
        repo = self.ten_by_ann()
        huge = module(5, 0, "huge") + "# " + "y" * (2_700_000) + "\n"
        repo.commit("bo", {"a/big.py": huge})
        data = self.conv(repo.dir)
        result = self.practice(data, FN)
        self.assertEqual(data["scan"]["not_read"], {"over_2_mib": 1})
        self.assertEqual(result["sites"]["total"], 30)
        self.assertEqual(result["authors"]["following"], 1)
        self.assertEqual(result["authors"]["substantial"], 1)
        self.assertFalse(result["proposed"])

    def test_an_author_whose_only_file_the_file_cap_left_out_is_not_counted(self):
        repo = self.ten_by_ann()
        repo.commit("bo", {"a/zgen.py": "# @generated\n" + module(5, 0, "z")})
        # eleven eligible files; a cap of five reads files 0, 2, 4, 6 and 8 of the sorted list, never the last
        data = self.conv(repo.dir, "--max-files", "5")
        result = self.practice(data, FN)
        self.assertEqual((data["scan"]["files_to_read"], data["scan"]["files_read"], data["scan"]["sampled"]), (11, 5, True))
        self.assertNotIn("generated_by_header", data["scan"]["not_read"])  # the file was never opened
        self.assertEqual(result["authors"]["following"], 1)
        self.assertFalse(result["proposed"])
        self.assertEqual(data["proposals"], [])

    def test_the_same_file_is_not_counted_when_it_is_read_and_found_generated(self):
        repo = self.ten_by_ann()
        repo.commit("bo", {"a/zgen.py": "# @generated\n" + module(5, 0, "z")})
        data = self.conv(repo.dir)
        self.assertEqual(data["scan"]["not_read"], {"generated_by_header": 1})
        self.assertEqual(self.practice(data, FN)["authors"]["following"], 1)

    def test_an_author_whose_file_is_gone_from_the_working_tree_is_not_counted(self):
        repo = self.ten_by_ann()
        repo.commit("bo", {"a/gone.py": module(5, 0, "gone")})
        (repo.dir / "a" / "gone.py").unlink()  # tracked, committed, and no longer on disk
        data = self.conv(repo.dir)
        self.assertEqual(data["scan"]["not_read"], {"missing_or_unreadable": 1})
        self.assertEqual(self.practice(data, FN)["authors"]["following"], 1)

    def test_a_file_the_tree_did_read_still_credits_its_author(self):
        repo = self.ten_by_ann()
        repo.commit("bo", {"a/ok.py": module(5, 0, "ok")})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((result["authors"]["following"], result["authors"]["substantial"]), (2, 2))
        self.assertTrue(result["proposed"])


if __name__ == "__main__":
    unittest.main()
