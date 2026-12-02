"""The corroboration of a repo-convention proposal, and the grade its rule carries.

Each fixture is a real git repository whose commits plant the counts; every expected level is worked out here from the
planted facts and the thresholds the reference states (a window of 10 commits, 2 authors with 3 sites each, 5 commits that
carry the practice, a share that is not falling), never read back from the script.

Every test here is agent-written.
"""
import json
import subprocess
import sys
import unittest

from convrepo import CONVENTIONS, ConventionCase, module, run_conventions
from helpers import SCRIPTS
import _config

FN = "py-conv-function-case-001"
LEVELS = {"strong", "thin", "none"}
LEDGER = f"{_config.LEDGER_DIR}/rules.yaml"


def script(name, *args):
    return subprocess.run([sys.executable, "-B", str(SCRIPTS / name), *args], capture_output=True, text=True)


class Repos(ConventionCase):
    def strong(self):
        """Ten commits, ann and bo alternating, 3 snake_case defs each: two authors, ten carrying commits, a steady share."""
        return self.two_author_repo(older=(3, 0), newer=(3, 0))

    def thin(self):
        """Six commits add 3 defs each, six more add none: the newer half adds no site, so the trend is not measurable."""
        repo = self.repo()
        for index in range(6):
            repo.commit("ann" if index % 2 else "bo", {f"a/x{index}.py": module(3, 0, f"x{index}")})
        for index in range(6):
            repo.commit("ann" if index % 2 else "bo", {"a/note.py": f"n = {index}\n"})
        return repo

    def falling(self):
        return self.two_author_repo(older=(6, 0), newer=(3, 1))

    def carried(self, carrying, window=10):
        """`carrying` commits alternate ann and bo adding 3 defs each; padding commits bring the window to `window`."""
        repo = self.repo()
        for index in range(carrying):
            repo.commit("ann" if index % 2 == 0 else "bo", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        for index in range(window - carrying):
            repo.commit("ann" if index % 2 else "bo", {"a/note.py": f"n = {index}\n"})
        return repo

    def lopsided(self, bo_sites):
        """ann carries the practice in six commits; bo adds `bo_sites` defs in one commit; three padding commits make ten."""
        repo = self.repo()
        for index in range(6):
            repo.commit("ann", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        repo.commit("bo", {"a/bo.py": module(bo_sites, 0, "bo")})
        for index in range(3):
            repo.commit("ann", {"a/note.py": f"n = {index}\n"})
        return repo

    def corroboration(self, repo, *args):
        return self.practice(self.conv(repo.dir, *args), FN)["corroboration"]


class TheLevels(Repos):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_strong_when_the_thresholds_hold_and_the_trend_is_known(self):
        found = self.corroboration(self.strong())
        self.assertEqual((found["level"], found["supports"]), ("strong", True))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_thin_when_the_thresholds_hold_and_the_trend_is_not_measurable(self):
        found = self.corroboration(self.thin())
        self.assertEqual((found["level"], found["supports"]), ("thin", False))
        self.assertIn("the trend is not measurable", found["because"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_none_when_the_share_is_falling(self):
        data = self.conv(self.falling().dir)
        practice = self.practice(data, FN)
        self.assertEqual((practice["corroboration"]["level"], practice["corroboration"]["supports"], practice["proposed"]), ("none", False, False))
        self.assertEqual(practice["corroboration"]["because"], "its share of new sites is falling")
        self.assertEqual(data["proposals"], [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_none_for_a_split_practice(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("ann" if index % 2 else "bo", {f"a/m{index}.py": module(2, 2, f"m{index}")})
        practice = self.practice(self.conv(repo.dir), FN)
        self.assertEqual((practice["verdict"], practice["corroboration"]["level"], practice["proposed"]), ("split", "none", False))
        self.assertEqual(practice["corroboration"]["because"], practice["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_none_without_history(self):
        plain = self.tmp() / "plain"
        for index in range(12):
            (plain / "a").mkdir(parents=True, exist_ok=True)
            (plain / "a" / f"m{index}.py").write_text(module(3, 0, f"m{index}"))
        data = self.conv(plain)
        self.assertEqual(data["mode"], "walk")
        practice = self.practice(data, FN)
        self.assertEqual((practice["verdict"], practice["corroboration"]["level"], practice["proposed"]), ("consistent", "none", False))
        self.assertEqual(practice["corroboration"]["because"], data["history"]["note"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_gate_is_exactly_at_its_threshold(self):
        # (what is planted, one step below the threshold, at it): a window of 10 commits, an author with 3 sites, 5 commits that carry it
        cases = [
            ("a window of commits", self.carried(5, window=9), self.carried(5, window=10)),
            ("an author's sites", self.lopsided(2), self.lopsided(3)),
            ("commits that carry it", self.carried(4), self.carried(5)),
        ]
        for name, below, at in cases:
            with self.subTest(name):
                self.assertEqual(self.corroboration(below)["level"], "none")
                self.assertNotEqual(self.corroboration(at)["level"], "none")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_author_is_none_two_are_not(self):
        repo = self.repo()
        for index in range(10):
            repo.commit("alder", {f"a/m{index}.py": module(3, 0, f"m{index}")})
        self.assertEqual(self.corroboration(repo)["level"], "none")
        self.assertNotEqual(self.corroboration(self.carried(6))["level"], "none")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_practice_is_proposed_exactly_when_its_level_is_not_none(self):
        for name, repo in (("strong", self.strong()), ("thin", self.thin()), ("falling", self.falling()), ("one author", self.lopsided(0))):
            with self.subTest(name):
                data = self.conv(repo.dir)
                practice = self.practice(data, FN)
                self.assertEqual(practice["proposed"], practice["corroboration"]["level"] != "none")
                self.assertEqual(FN in data["proposals"], practice["proposed"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_decided_ledger_rule_has_no_corroboration_and_says_it_is_held(self):
        repo = self.strong()
        scratch = self.tmp()
        emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN, "--today", "2026-11-18")
        rule = scratch / "rule.yaml"
        rule.write_text(emitted.stdout)
        ledger = scratch / "rules.yaml"
        done = script("ledger.py", "--file", str(ledger), "set", FN, "accepted", "--rule", str(rule), "--date", "2026-11-18")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        practice = self.practice(self.conv(repo.dir, "--ledger", str(ledger)), FN)
        self.assertNotIn("corroboration", practice)
        self.assertEqual(practice["reason"], "already in the ledger as accepted")


class NoneAndThinAreNeverSupport(Repos):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_support_is_true_for_strong_and_only_for_strong(self):
        seen = {}
        for repo in (self.strong(), self.thin(), self.falling()):
            found = self.corroboration(repo)
            seen[found["level"]] = found["supports"]
        self.assertEqual(seen, {"strong": True, "thin": False, "none": False})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_card_line_for_each_level_is_the_level_the_reason_and_what_it_does_not_show(self):
        for repo, level, ending in ((self.strong(), "strong", "It shows a shared habit in this repository, nothing more."),
                                    (self.thin(), "thin", "Thin is not support."),
                                    (self.falling(), "none", "None is not support.")):
            with self.subTest(level):
                found = self.corroboration(repo)
                self.assertEqual(found["line"], f"Corroboration: {level} - {found['because']}. {ending}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_thin_card_line_never_says_support_without_denying_it(self):
        line = self.corroboration(self.thin())["line"]
        self.assertNotIn("strong", line)
        self.assertIn("is not support", line)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_field_has_exactly_the_level_the_reason_the_support_flag_and_the_line(self):
        for repo in (self.strong(), self.thin(), self.falling()):
            self.assertEqual(set(self.corroboration(repo)), {"level", "because", "supports", "line"})
            self.assertIn(self.corroboration(repo)["level"], LEVELS)


class TheGradeAndTheRuleFile(Repos):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_output_names_the_repo_convention_grade_and_what_it_says(self):
        data = self.conv(self.strong().dir)
        self.assertEqual(data["evidence_grade"], {"grade": "RC", "label": "consistent in this repo"})
        self.assertIn("says nothing about whether that way is good", data["meaning"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_for_a_strong_or_thin_practice_carries_the_grade_and_the_level_and_validates(self):
        for repo, level in ((self.strong(), "strong"), (self.thin(), "thin")):
            with self.subTest(level):
                emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN, "--today", "2026-11-18")
                self.assertEqual(emitted.returncode, 0, emitted.stderr)
                lines = emitted.stdout.splitlines()
                self.assertIn("evidence_grade: RC", lines)
                self.assertIn(f"corroboration: {level}", lines)
                scratch = self.tmp()
                rule = scratch / "rule.yaml"
                rule.write_text(emitted.stdout)
                ledger = scratch / "rules.yaml"
                done = script("ledger.py", "--file", str(ledger), "set", FN, "accepted", "--rule", str(rule), "--date", "2026-11-18")
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertEqual(script("ledger.py", "--file", str(ledger), "validate").returncode, 0)
                self.assertEqual(script("ledger.py", "--file", str(ledger), "get", FN, "evidence_grade").stdout, "RC\n")
                self.assertEqual(script("ledger.py", "--file", str(ledger), "get", FN, "corroboration").stdout, f"{level}\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_edited_to_say_none_or_the_old_value_is_refused_and_no_ledger_is_made(self):
        emitted = script("conventions.py", str(self.strong().dir), "--emit-rule", FN, "--today", "2026-11-18").stdout
        for edit in ("corroboration: none", "corroboration: deliberate: likely", "evidence: likely"):
            with self.subTest(edit):
                scratch = self.tmp()
                rule = scratch / "rule.yaml"
                rule.write_text(emitted.replace("corroboration: strong", edit))
                ledger = scratch / "rules.yaml"
                done = script("ledger.py", "--file", str(ledger), "set", FN, "accepted", "--rule", str(rule), "--date", "2026-11-18")
                self.assertNotEqual(done.returncode, 0)
                self.assertFalse(ledger.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_practice_with_level_none_has_no_rule_file(self):
        for repo in (self.falling(), self.carried(4)):
            emitted = script("conventions.py", str(repo.dir), "--emit-rule", FN)
            self.assertEqual((emitted.returncode, emitted.stdout), (1, ""))
            self.assertIn("is not proposed", emitted.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_old_value_and_the_old_field_name_appear_nowhere_in_any_output(self):
        outputs = []
        for repo in (self.strong(), self.thin(), self.falling()):
            code, data, error = run_conventions(repo.dir)
            outputs.append(json.dumps(data))
            outputs.append(script("conventions.py", str(repo.dir), "--emit-rule", FN).stdout)
            self.assertNotIn("Traceback", error)
        outputs.append(subprocess.run([sys.executable, "-B", str(CONVENTIONS), "--help"], capture_output=True, text=True).stdout)
        for text in outputs:
            self.assertNotIn("deliberate", text.lower())
            self.assertNotIn("likely", text.lower())
            self.assertNotIn('"evidence":', text)
            self.assertNotIn("\nevidence:", text)


if __name__ == "__main__":
    unittest.main()
