"""What conventions.py says about its limits and failures, the edges of its counts, and what it keeps out of git.

Every expected value is planted by the test in a real repository (or read from git's own output); none comes from the
script's own output.

# Assisted-by: Claude Code (agent worker), approved by the project owner
"""
import re
import subprocess
import sys
import unittest

from convrepo import CONVENTIONS, QUIET_GIT, ConventionCase, GitShim, camel_defs, module

import miniyaml  # noqa: E402  (convrepo puts the skill's scripts on sys.path)

FN = "py-conv-function-case-001"


class Limits(ConventionCase):
    def twelve(self):
        repo = self.repo()
        for index in range(12):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index:02d}.py": module(3, 0, f"m{index}")})
        return repo

    def test_nothing_is_listed_when_no_cap_or_gap_applies(self):
        self.assertEqual(self.conv(self.twelve().dir)["limits"], [])

    def test_a_sampled_file_read_is_listed_with_the_numbers(self):
        data = self.conv(self.twelve().dir, "--max-files", "5")
        self.assertIn("only an even sample of 5 of 12 files was read", data["limits"])

    def test_untracked_files_are_listed(self):
        repo = self.twelve()
        repo.write({"a/new1.py": module(3, 0, "n1"), "a/new2.py": module(3, 0, "n2")})
        self.assertIn("2 untracked file(s) were not counted", self.conv(repo.dir)["limits"])

    def test_a_commit_cap_that_is_reached_is_listed(self):
        self.assertIn("the history was capped at 4 commits and is longer", self.conv(self.twelve().dir, "--max-commits", "4")["limits"])

    def test_a_byte_cap_that_is_reached_is_listed(self):
        self.assertIn("the history read stopped at the bytes cap", self.conv(self.twelve().dir, "--max-bytes", "1")["limits"])

    def test_a_shallow_clone_is_listed(self):
        origin = self.twelve()
        target = self.tmp() / "shallow"
        subprocess.run(["git", *QUIET_GIT, "clone", "-q", "--no-local", "--depth=11", f"file://{origin.dir}", str(target)],
                       check=True, capture_output=True)
        self.assertIn("a shallow clone: the history ends at its boundary", self.conv(target)["limits"])

    def test_the_limits_are_in_the_rule_file_too(self):
        repo = self.twelve()
        repo.write({"a/new1.py": module(3, 0, "n1")})
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--max-commits", "11", "--emit-rule", FN],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        rationale = miniyaml.loads(done.stdout)["rationale"]
        self.assertIn("Limits: the history was capped at 11 commits and is longer; 1 untracked file(s) were not counted.", rationale)


class RuleScopeWording(ConventionCase):
    def test_a_scoped_rule_says_the_scope_in_its_text_and_in_its_source(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"app/m{index}.py": module(3, 0, f"m{index}"), f"other/o{index}.py": camel_defs(3, f"o{index}")})
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--scope", "app", "--emit-rule", FN],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        rule = miniyaml.loads(done.stdout)
        self.assertIn("30 of 30 sites under app do this (100%)", rule["rationale"])
        self.assertEqual(rule["sources"][0]["ref"], "30 of 30 sites under app")
        self.assertEqual(rule["scope"]["paths"], ["app/**"])

    def test_the_unscoped_rule_says_the_whole_repository(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"app/m{index}.py": module(3, 0, f"m{index}")})
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--emit-rule", FN], capture_output=True, text=True)
        rule = miniyaml.loads(done.stdout)
        self.assertIn("30 of 30 sites in this repository do this", rule["rationale"])
        self.assertEqual(rule["scope"]["paths"], ["**"])


class WhenGitFails(ConventionCase):
    def test_a_history_git_cannot_read_is_said_and_nothing_is_proposed(self):
        repo = self.repo()
        for index in range(12):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index:02d}.py": module(3, 0, f"m{index}")})
        blob = repo.git("rev-parse", "HEAD~11:a/m00.py").strip()  # the first commit's file, stored as a loose object
        (repo.dir / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        data = self.conv(repo.dir)
        result = self.practice(data, FN)
        self.assertFalse(data["history"]["available"])
        self.assertEqual(data["history"]["note"], "git log failed")
        self.assertEqual(result["sites"]["total"], 36)  # the tree facts are still given: 12 files of 3 defs
        self.assertFalse(result["proposed"])
        self.assertIn("git log failed", result["reason"])
        self.assertEqual(data["proposals"], [])


class Untracked(ConventionCase):
    def test_a_scope_counts_only_the_untracked_files_under_it(self):
        repo = self.repo()
        for index in range(3):
            repo.commit("ann", {f"app/m{index}.py": module(3, 0, f"m{index}"), f"other/o{index}.py": module(3, 0, f"o{index}")})
        repo.write({"app/new.py": "x = 1\n", "other/x.py": "x = 1\n", "other/y.py": "y = 1\n"})
        self.assertEqual(self.conv(repo.dir)["scan"]["untracked_not_counted"], 3)
        self.assertEqual(self.conv(repo.dir, "--scope", "app")["scan"]["untracked_not_counted"], 1)
        self.assertEqual(self.conv(repo.dir, "--scope", "other")["scan"]["untracked_not_counted"], 2)


class SensitiveNamesWithCodeExtensions(ConventionCase):
    def test_env_files_with_a_code_extension_are_never_asked_of_git(self):
        repo = self.repo()
        for index in range(4):
            repo.commit("ann" if index % 2 else "bo", {
                f"app/m{index}.py": module(3, 0, f"m{index}"),
                "app/.env.js": f"var PASSWORD = 'hunter2-{index}';\n",
                "app/.env.production.ts": f"export const TOKEN = 'hunter2-ts-{index}';\n",
            })
        shim = GitShim(self.tmp() / "shim")
        self.conv(repo.dir, env=shim.env)
        patches = shim.patch_text()
        self.assertIn(b"def m3_item_0", patches)
        self.assertNotIn(b"hunter2", patches)


class Percentages(ConventionCase):
    def test_a_share_is_rounded_to_the_nearest_whole_percent_not_down(self):
        # five older commits add 2 snake and 1 camel each (10 of 15 = 66.67%), five newer add 3 snake (100%)
        repo = self.two_author_repo(older=(2, 1), newer=(3, 0))
        result = self.practice(self.conv(repo.dir), FN)
        self.assertEqual(result["trend"]["older"], {"commits": 5, "sites": 15, "followers": 10, "percent": 67})
        self.assertEqual(result["trend"]["newer"]["percent"], 100)
        self.assertEqual(result["share_percent"], 83)  # 25 of 30 = 83.33%


class LongLines(ConventionCase):
    def def_of_length(self, length: int, tag: str) -> str:
        head, tail = f"def {tag}_", "():"
        line = head + "x" * (length - len(head) - len(tail)) + tail
        self.assertEqual(len(line), length)
        return line + "\n    pass\n"

    def test_a_line_of_exactly_one_thousand_characters_counts_and_one_more_does_not(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        repo.commit("cy", {"a/exact.py": "".join(self.def_of_length(1000, f"e{i}") for i in range(3))})
        repo.commit("di", {"a/over.py": "".join(self.def_of_length(1001, f"o{i}") for i in range(3))})
        data = self.conv(repo.dir)
        result = self.practice(data, FN)
        self.assertEqual(result["sites"]["total"], 33)  # 30 ordinary defs and cy's three; di's three lines are too long
        self.assertEqual(data["scan"]["long_lines_skipped"], 3)
        self.assertEqual(result["authors"], {"following": 3, "breaking": 0, "in_window": 4, "substantial": 3, "practice_commits": 11})


class PartialCloneKeys(ConventionCase):
    def repo_with(self, *settings):
        repo = self.repo()
        for index in range(12):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index:02d}.py": module(3, 0, f"m{index}")})
        for key, value in settings:
            repo.git("config", key, value)
        return repo

    def test_either_partial_clone_setting_alone_is_enough_to_leave_the_history_unread(self):
        for settings in ((("extensions.partialclone", "origin"),), (("remote.origin.promisor", "true"),),
                         (("remote.origin.promisor", "yes"),)):
            with self.subTest(settings=settings):
                data = self.conv(self.repo_with(*settings).dir)
                self.assertFalse(data["history"]["available"])
                self.assertIn("partial clone", data["history"]["note"])

    def test_a_repository_with_neither_setting_is_read(self):
        self.assertTrue(self.conv(self.repo_with().dir)["history"]["available"])
        self.assertTrue(self.conv(self.repo_with(("remote.origin.promisor", "false")).dir)["history"]["available"])


class NoPraise(ConventionCase):
    PRAISE = re.compile(r"\b(good|best|better|recommended|right way|should)\b", re.I)
    DENIALS = ("not that it is good", "not evidence that the practice is good")

    def test_the_emitted_rule_never_calls_the_practice_good_except_to_deny_it(self):
        repo = self.two_author_repo(older=(3, 0), newer=(3, 0))
        done = subprocess.run([sys.executable, "-B", str(CONVENTIONS), str(repo.dir), "--emit-rule", FN], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        text = done.stdout
        self.assertTrue(text)
        for denial in self.DENIALS:
            text = text.replace(denial, "")
        self.assertIsNone(self.PRAISE.search(text), text)


if __name__ == "__main__":
    unittest.main()
