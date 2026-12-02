"""When conventions.py may propose a practice, and what counts as evidence: thin history, who is counted, spread over files.

Expected numbers are planted by each test in a real repository; none comes from the script's own output.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import unittest

from convrepo import ConventionCase, module

FN = "py-conv-function-case-001"
CATCH = "ts-conv-catch-name-001"


class ThinHistory(ConventionCase):
    def alternating(self, commits: int, extra=None):
        repo = self.repo()
        for index in range(commits):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        return repo

    def test_two_commits_whose_second_author_adds_one_line_are_not_a_convention(self):
        repo = self.repo()
        repo.commit("ann", {f"a/m{i}.py": module(4, 0, f"m{i}") for i in range(3)})
        repo.commit("bo", {"a/m3.py": module(1, 0, "m3")})
        data = self.conv(repo.dir)
        result = self.practice(data, FN)
        self.assertEqual(result["verdict"], "consistent")
        self.assertEqual(result["authors"]["following"], 2)
        self.assertFalse(result["proposed"])
        self.assertEqual(data["proposals"], [])
        self.assertIn("2 commits", result["reason"])

    def test_ten_commits_is_the_shortest_window_that_is_proposed(self):
        nine = self.practice(self.conv(self.alternating(9).dir), FN)
        ten = self.practice(self.conv(self.alternating(10).dir), FN)
        self.assertFalse(nine["proposed"])
        self.assertIn("9 commits", nine["reason"])
        self.assertTrue(ten["proposed"])

    def test_a_cap_that_shortens_the_window_below_ten_commits_is_said_on_the_reason(self):
        repo = self.alternating(14)
        result = self.practice(self.conv(repo.dir, "--max-commits", "9"), FN)
        self.assertFalse(result["proposed"])
        self.assertIn("9 commits", result["reason"])

    def test_an_author_needs_three_following_sites_to_count_towards_two_authors(self):
        def build(bo_sites: int):
            repo = self.repo()
            for index in range(8):
                repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
            repo.commit("bo", {"a/b1.py": module(1, 0, "b1")})
            repo.commit("bo", {"a/b2.py": module(bo_sites - 1, 0, "b2")})
            return repo

        two = self.practice(self.conv(build(2).dir), FN)
        three = self.practice(self.conv(build(3).dir), FN)
        self.assertEqual((two["authors"]["following"], two["authors"]["substantial"]), (2, 1))
        self.assertFalse(two["proposed"])
        self.assertIn("3 sites", two["reason"])
        self.assertEqual((three["authors"]["following"], three["authors"]["substantial"]), (2, 2))
        self.assertTrue(three["proposed"])

    def test_an_author_counts_the_sites_added_across_commits_not_per_commit(self):
        repo = self.repo()
        for index in range(8):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        for index in range(3):
            repo.commit("bo", {f"a/b{index}.py": module(1, 0, f"b{index}")})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["authors"]["substantial"], 2)
        self.assertTrue(result["proposed"])


class WhoIsCounted(ConventionCase):
    def test_authors_who_only_vendored_or_generated_code_are_not_counted(self):
        repo = self.repo()
        repo.commit("ann", {".gitattributes": "third/** linguist-vendored\n", **{f"app/a{i}.py": module(3, 0, f"a{i}") for i in range(4)}})
        repo.commit("bo", {"third/v.py": module(8, 0, "v"), "app/gen.py": "# @generated\n" + module(8, 0, "g"),
                           "node_modules/x/y.py": module(8, 0, "n"), "dist/out.py": module(8, 0, "d")})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["sites"]["total"], 12)
        self.assertEqual(result["authors"]["following"], 1)
        self.assertEqual((result["trend"]["older"]["sites"], result["trend"]["newer"]["sites"]), (12, 0))
        self.assertFalse(result["proposed"])

    def test_authors_of_files_that_are_gone_or_renamed_away_are_not_counted(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        repo.commit("bo", {"a/temp.py": module(8, 0, "t")})
        repo.commit("cy", {"a/old.py": module(8, 0, "o")})
        repo.git("mv", "a/old.py", "a/new.py")
        repo.commit("dee", {"a/temp.py": None})
        result = self.practice(self.conv(repo.dir), FN)
        # bo's file is deleted, cy's lines were added under a name that is gone, and dee only moved and deleted
        self.assertEqual(result["sites"]["total"], 20)
        self.assertEqual(result["authors"], {"following": 1, "breaking": 0, "in_window": 4, "substantial": 1, "practice_commits": 4})

    def test_two_emails_of_one_person_are_one_author_through_the_mailmap(self):
        repo = self.repo()
        repo.commit("ann", {".mailmap": "Ann <ann@example.test> <ann.work@example.test>\n", "a/m0.py": module(3, 0, "m0")})
        repo.commit("ann", {"a/m1.py": module(3, 0, "m1")}, email="ann.work@example.test")
        repo.commit("bo", {"a/m2.py": module(3, 0, "m2")})
        data = self.conv(repo.dir)
        self.assertEqual(data["history"]["authors_in_window"], 2)
        self.assertEqual(self.practice(data, FN)["authors"]["following"], 2)

    def test_without_a_mailmap_two_emails_are_two_authors_and_case_does_not_matter(self):
        repo = self.repo()
        repo.commit("ann", {"a/m0.py": module(3, 0, "m0")}, email="Ann@Example.Test")
        repo.commit("ann", {"a/m1.py": module(3, 0, "m1")}, email="ann@example.test")
        repo.commit("ann", {"a/m2.py": module(3, 0, "m2")}, email="ann.work@example.test")
        data = self.conv(repo.dir)
        self.assertEqual(data["history"]["authors_in_window"], 2)
        self.assertEqual(self.practice(data, FN)["authors"]["following"], 2)


class SpreadOverFiles(ConventionCase):
    def test_followers_in_one_file_are_not_a_convention_when_other_files_break_it(self):
        repo = self.repo()
        repo.commit("ann", {"a/big.py": module(40, 0, "big")})
        repo.commit("bo", {"a/x.py": module(0, 1, "x"), "a/y.py": module(0, 1, "y")})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["sites"], {"total": 42, "follow": 40, "break": 2, "files_follow": 1, "files_break": 2})
        self.assertEqual(result["verdict"], "too-few-files")
        self.assertFalse(result["proposed"])

    def test_followers_in_a_minority_of_the_files_are_split(self):
        repo = self.repo()
        repo.commit("ann", {f"a/big{i}.py": module(10, 0, f"big{i}") for i in range(3)})
        repo.commit("bo", {f"a/odd{i}.py": module(0, 1, f"odd{i}") for i in range(7)})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((result["sites"]["follow"], result["sites"]["break"]), (30, 7))
        self.assertGreaterEqual(result["share_percent"], 80)
        self.assertEqual(result["verdict"], "split")
        self.assertIn("3 of 10 files", result["reason"])

    def test_followers_in_exactly_eighty_percent_of_the_files_are_consistent(self):
        repo = self.repo()
        repo.commit("ann", {f"a/f{i}.py": module(4, 0, f"f{i}") for i in range(8)})
        repo.commit("bo", {f"a/odd{i}.py": module(0, 1, f"odd{i}") for i in range(2)})
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((result["sites"]["files_follow"], result["sites"]["files_break"]), (8, 2))
        self.assertEqual(result["verdict"], "consistent")


class Boundaries(ConventionCase):
    """One fixture on each side of every threshold, so that moving a threshold by one is noticed."""

    def counted(self, **files):
        repo = self.repo()
        for index, (name, text) in enumerate(files.items()):
            repo.commit("ann" if index % 2 else "bo", {f"a/{name}.py": text})
        return self.practice(self.conv(repo.dir), FN)

    def test_exactly_ten_sites_in_three_files_is_a_practice_and_nine_is_not(self):
        ten = self.counted(a=module(3, 0, "a"), b=module(3, 0, "b"), c=module(4, 0, "c"))
        nine = self.counted(a=module(3, 0, "a"), b=module(3, 0, "b"), c=module(3, 0, "c"))
        self.assertEqual((ten["sites"]["total"], ten["verdict"]), (10, "consistent"))
        self.assertEqual((nine["sites"]["total"], nine["verdict"]), (9, "too-few-sites"))

    def test_exactly_three_files_is_enough_and_two_is_not(self):
        three = self.counted(a=module(4, 0, "a"), b=module(4, 0, "b"), c=module(4, 0, "c"))
        two = self.counted(a=module(6, 0, "a"), b=module(6, 0, "b"))
        self.assertEqual(three["verdict"], "consistent")
        self.assertEqual(two["verdict"], "too-few-files")

    def test_exactly_eighty_percent_of_the_sites_is_consistent_and_seventy_five_is_split(self):
        eighty = self.counted(a=module(4, 1, "a"), b=module(4, 1, "b"), c=module(4, 1, "c"), d=module(4, 1, "d"))
        seventy_five = self.counted(a=module(4, 1, "a"), b=module(4, 1, "b"), c=module(3, 2, "c"), d=module(4, 1, "d"))
        self.assertEqual((eighty["share_percent"], eighty["verdict"]), (80, "consistent"))
        self.assertEqual((seventy_five["share_percent"], seventy_five["verdict"]), (75, "split"))


class TrendBoundaries(ConventionCase):
    def trend(self, older, newer, commits=5):
        return self.practice(self.conv(self.two_author_repo(older=older, newer=newer, commits=commits).dir), FN)["trend"]

    def test_a_rise_of_exactly_ten_points_is_rising_and_nine_is_steady(self):
        rising = self.trend(older=(4, 1), newer=(9, 1))  # 80% then 90%
        steady = self.trend(older=(9, 1), newer=(19, 1))  # 90% then 95%
        self.assertEqual((rising["older"]["percent"], rising["newer"]["percent"], rising["direction"]), (80, 90, "rising"))
        self.assertEqual(steady["direction"], "steady")

    def test_a_fall_of_exactly_ten_points_is_falling(self):
        falling = self.trend(older=(9, 1), newer=(4, 1))
        self.assertEqual((falling["older"]["percent"], falling["newer"]["percent"], falling["direction"]), (90, 80, "falling"))

    def test_exactly_five_sites_in_each_half_is_enough_and_four_is_not(self):
        five = self.trend(older=(1, 0), newer=(1, 0), commits=5)
        four = self.trend(older=(1, 0), newer=(1, 0), commits=4)
        self.assertEqual((five["older"]["sites"], five["newer"]["sites"], five["direction"]), (5, 5, "steady"))
        self.assertEqual((four["older"]["sites"], four["newer"]["sites"], four["direction"]), (4, 4, "unknown"))

    def test_with_an_odd_number_of_commits_the_middle_one_is_in_neither_half(self):
        repo = self.repo()
        for index in range(11):
            files = {f"a/m{index}.py": module(0, 7, f"m{index}") if index == 5 else module(3, 0, f"m{index}")}
            repo.commit("ann" if index % 2 else "bo", files)
        trend = self.practice(self.conv(repo.dir), FN)["trend"]
        self.assertEqual((trend["older"]["commits"], trend["older"]["sites"]), (5, 15))
        self.assertEqual((trend["newer"]["commits"], trend["newer"]["sites"]), (5, 15))


class RenamesAndSampling(ConventionCase):
    def test_a_renamed_file_counts_as_added_under_its_new_name_by_the_renamer(self):
        repo = self.repo()
        repo.commit("ann", {**{f"tests/test_a{i}.py": "x = 1\n" for i in range(4)}, "tests/old_name.py": "x = 1\nprint(1)\n"})
        repo.commit("bo", {"tests/test_b0.py": "x = 1\n"})
        repo.commit("ann", {"tests/test_a4.py": "x = 1\n"})
        repo.git("mv", "tests/old_name.py", "tests/test_renamed.py")
        repo.commit("cy", {})
        data = self.conv(repo.dir)
        result = self.practice(data, "py-conv-test-names-001")
        self.assertEqual(data["history"]["commits_scanned"], 4)
        # newest half: the rename (1) and test_a4 (1); older half: test_b0 (1) and the first commit's four
        self.assertEqual((result["trend"]["newer"]["sites"], result["trend"]["older"]["sites"]), (2, 5))
        self.assertEqual(result["authors"]["following"], 3)

    def test_the_file_cap_reads_files_spread_over_the_whole_list_not_the_first_ones(self):
        repo = self.repo()
        for index in range(12):
            body = module(3, 0, f"a{index}") if index < 6 else module(0, 3, f"a{index}")
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index:02d}.py": body})
        data = self.conv(repo.dir, "--max-files", "6")
        result = self.practice(data, FN)
        # every second file of twelve is read: three snake_case files and three camelCase files, three defs each
        self.assertEqual((result["sites"]["follow"], result["sites"]["break"]), (9, 9))
        self.assertEqual(data["scan"]["files_read"], 6)


class CatchBinding(ConventionCase):
    def test_only_a_catch_clause_binds_a_caught_error_not_a_promise_handler(self):
        repo = self.repo()
        for index in range(5):
            repo.commit("ann" if index % 2 else "bo", {f"src/c{index}.ts": "try { go(); } catch (err) {\n  log(err);\n}\n"})
        repo.commit("ann", {
            "src/p1.ts": "go().catch(handleError);\n",
            "src/p2.ts": "go().catch(console.error);\n",
            "src/p3.ts": "go().catch(error => log(error));\n",
            "src/p4.ts": "go().then(ok).catch(function (failure) { log(failure); });\n",
            "src/t1.ts": "try { go(); } catch (e: unknown) {\n  log(e);\n}\n",
            "src/t2.ts": "try { go(); }\ncatch {\n  log(1);\n}\n",
        })
        result = self.practice(self.conv(repo.dir), CATCH)
        self.assertEqual([(v["name"], v["sites"]) for v in result["variants"]], [("err", 5), ("e", 1)])
        self.assertEqual(result["sites"]["total"], 6)


if __name__ == "__main__":
    unittest.main()
