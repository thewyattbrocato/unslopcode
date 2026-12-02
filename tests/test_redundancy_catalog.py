"""Every ruff rule of the real Python catalog, against ruff's own answer on the same repository.

For each configuration below, a throwaway repository gets the configuration, and the oracle is the real ruff binary:
its settings dump says which codes are enabled, and an actual run says whether the rule's catalog fixture is reported
under the repository's own configuration, in source and in tests. The screen's answer must agree for all 28 entries.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

import toolskip
from helpers import SKILL
from redundancycli import (BARE_EXCEPT, NOT_RUFF, WORKFLOW, RedundancyCase, codes_of, ruff_enabled, ruff_entries, ruff_fires,
                           toml_list)

ON_PATH = toolskip.skip_unless_on_path("ruff")
ENFORCED = {"enforced-and-run", "enforced-by-config"}
FIXTURES = SKILL / "assets" / "catalog"


def fixture_text(entry: dict) -> str:
    return (FIXTURES / entry["detection"]["tests"] / "match.py").read_text(encoding="utf-8")


@ON_PATH
class EveryCatalogRule(RedundancyCase):
    def build(self, pyproject: str, with_workflow: bool = True):
        """A repository holding every ruff entry's fixture, in source and in tests, under the given configuration."""
        files = {"pyproject.toml": pyproject}
        if with_workflow:
            files[".github/workflows/ci.yml"] = WORKFLOW
        for entry in ruff_entries():
            name = entry["id"].replace("-", "_")
            files[f"src/{name}.py"] = fixture_text(entry)
            files[f"tests/{name}.py"] = fixture_text(entry)
        return self.repo(files)

    def check_against_ruff(self, root, report, expect_in_tests=None):
        """The screen and ruff agree on every entry; returns the ids the screen called enforced."""
        enabled = ruff_enabled(root)
        called = set()
        for entry in ruff_entries():
            name = entry["id"].replace("-", "_")
            codes = codes_of(entry)
            rule = self.rule(report, entry["id"])
            with self.subTest(entry["id"]):
                fires_in_source = ruff_fires(root, f"src/{name}.py", codes)
                # the settings oracle: per code, the screen's `enabled` is what ruff's own dump lists
                self.assertEqual({item["code"]: item["enabled"] for item in rule["codes"]}, {code: code in enabled for code in codes})
                self.assertEqual(rule["outcome"] in ENFORCED, fires_in_source, rule)
                if expect_in_tests is not None:
                    self.assertEqual(ruff_fires(root, f"tests/{name}.py", codes), expect_in_tests)
                if rule["outcome"] in ENFORCED:
                    called.add(entry["id"])
        return called

    def test_the_catalog_has_the_ruff_entries_this_loop_is_meant_to_cover(self):
        self.assertGreaterEqual(len(ruff_entries()), 28)
        self.assertTrue(any(len(codes_of(entry)) > 1 for entry in ruff_entries()), "one entry with several codes is needed")

    def test_each_entry_selected_outright_is_enforced_and_ruff_reports_its_fixture(self):
        every = sorted({code for entry in ruff_entries() for code in codes_of(entry)})
        root = self.build(f"[tool.ruff.lint]\nselect = {toml_list(every)}\n")
        _, report = self.screen(root)
        called = self.check_against_ruff(root, report)
        self.assertEqual(called, {entry["id"] for entry in ruff_entries()})
        for rule in (self.rule(report, entry["id"]) for entry in ruff_entries()):
            self.assertEqual(rule["outcome"], "enforced-and-run")
            self.assertEqual((rule["config"]["file"], rule["config"]["line"]), ("pyproject.toml", 2))

    def test_each_entry_in_a_configuration_that_selects_something_else_is_not_enforced(self):
        root = self.build(f'[tool.ruff.lint]\nselect = ["{NOT_RUFF}"]\n')
        _, report = self.screen(root)
        self.assertEqual(self.check_against_ruff(root, report), set())
        self.assertTrue(all(self.rule(report, entry["id"])["outcome"] == "not-enforced" for entry in ruff_entries()))

    def test_every_other_entry_selected_gives_exactly_those_and_the_others_are_not_enforced(self):
        chosen = ruff_entries()[::2]
        codes = sorted({code for entry in chosen for code in codes_of(entry)})
        root = self.build(f"[tool.ruff.lint]\nselect = {toml_list(codes)}\n", with_workflow=False)
        _, report = self.screen(root)
        called = self.check_against_ruff(root, report)
        self.assertEqual(called, {entry["id"] for entry in chosen})
        self.assertEqual({self.rule(report, entry["id"])["outcome"] for entry in chosen}, {"enforced-by-config"})

    def test_extend_select_with_a_per_file_ignore_for_tests_is_enforced_for_source_and_the_ignore_is_listed(self):
        every = sorted({code for entry in ruff_entries() for code in codes_of(entry)})
        text = (f"[tool.ruff.lint]\nextend-select = {toml_list(every)}\n\n"
                f"[tool.ruff.lint.per-file-ignores]\n\"tests/*\" = {toml_list(every)}\n")
        root = self.build(text)
        _, report = self.screen(root)
        called = self.check_against_ruff(root, report, expect_in_tests=False)
        self.assertEqual(called, {entry["id"] for entry in ruff_entries()})
        for entry in ruff_entries():
            exceptions = self.rule(report, entry["id"])["exceptions"]
            with self.subTest(entry["id"]):
                self.assertEqual([item["pattern"] for item in exceptions], ["tests/*"])
                self.assertEqual(exceptions[0]["file"], "pyproject.toml")
                self.assertEqual(exceptions[0]["line"], 5)

    def test_unrelated_prefix_selectors_before_each_rule_never_stand_for_it(self):
        codes = sorted({code for entry in ruff_entries() for code in codes_of(entry)})
        traps = ["A", "B", "D", "F", "I"]  # flake8-builtins, bugbear, pydocstyle, Pyflakes, isort: none of them covers a rule of another linter
        listed = traps + codes
        text = "[tool.ruff.lint]\nselect = [\n" + "".join(f'    "{item}",\n' for item in listed) + "]\n"
        root = self.build(text, with_workflow=False)
        _, report = self.screen(root)
        for entry in ruff_entries():
            rule = self.rule(report, entry["id"])
            with self.subTest(entry["id"]):
                self.assertEqual(rule["outcome"], "enforced-by-config")
                config = rule["config"]
                self.assertIn(config["selector"], codes_of(entry))  # an exact code of the entry, never a trap prefix
                self.assertEqual(config["line"], 3 + listed.index(config["selector"]))

    def test_a_per_file_ignore_that_covers_source_files_is_never_called_enforced(self):
        every = sorted({code for entry in ruff_entries() for code in codes_of(entry)})
        text = (f"[tool.ruff.lint]\nextend-select = {toml_list(every)}\n\n"
                f"[tool.ruff.lint.per-file-ignores]\n\"**/*.py\" = {toml_list(every)}\n")
        root = self.build(text)
        done, report = self.screen(root)
        self.assertEqual(self.check_against_ruff(root, report), set())  # ruff reports none of the fixtures anywhere
        for entry in ruff_entries():
            with self.subTest(entry["id"]):
                rule = self.rule(report, entry["id"])
                self.assertNotIn(rule["outcome"], ENFORCED)
                self.assertEqual(rule["outcome"], "unknown")
        self.assertIn("per-file-ignored", {reason["kind"] for reason in report["reasons"]})
        self.assertEqual((done.returncode, report["status"]), (2, "inconclusive"))

    def test_a_per_file_ignore_of_a_negated_pattern_is_not_read_as_a_tests_only_ignore(self):
        text = '[tool.ruff.lint]\nselect = ["E722"]\n\n[tool.ruff.lint.per-file-ignores]\n"!tests/*" = ["E722"]\n'
        root = self.repo({"pyproject.toml": text, ".github/workflows/ci.yml": WORKFLOW, "tests/t.py": BARE_EXCEPT})
        _, report = self.screen(root, "--rule", "py-err-001")
        self.assertNotIn(self.rule(report, "py-err-001")["outcome"], ENFORCED)
        # the oracle: ruff ignores the rule everywhere except tests, so source is not covered
        self.assertFalse(ruff_fires(root, "src/app.py", ["E722"]))
        self.assertTrue(ruff_fires(root, "tests/t.py", ["E722"]))

    def test_an_entry_with_several_codes_of_which_only_one_is_selected_is_not_called_enforced(self):
        entry = next(item for item in ruff_entries() if len(codes_of(item)) > 1)
        codes = codes_of(entry)
        root = self.repo({"pyproject.toml": f"[tool.ruff.lint]\nselect = {toml_list(codes[:1])}\n", ".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root, "--rule", entry["id"])
        rule = self.rule(report, entry["id"])
        self.assertEqual(rule["outcome"], "not-enforced")
        self.assertEqual([(item["code"], item["selected_by_config"]) for item in rule["codes"]],
                         [(codes[0], True)] + [(code, False) for code in codes[1:]])
        self.assertIsNone(rule["card_line"])


if __name__ == "__main__":
    unittest.main()
