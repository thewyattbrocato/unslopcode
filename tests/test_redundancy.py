"""The redundancy screen: does the repository's own ruff setup already enforce a catalog rule, and does its automation run it?

Each test builds a sample repository in a temporary folder and runs redundancy.py as a command. The expected file and
line of every fact is where the fixture text put it, and ruff itself (its settings dump and an actual run on the rule's
fixture) says what is enabled, never the skill's own parser.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import unittest

import toolskip
from redundancycli import (BARE_EXCEPT, NOT_RUFF, PYPROJECT, TYPESCRIPT_CATALOG, WORKFLOW, RedundancyCase, catalog_entries,
                           line_of, ruff_default_enabled, ruff_enabled, ruff_fires)

ON_PATH = toolskip.skip_unless_on_path("ruff")
RUN_LINE = ("Redundancy: your ruff configuration selects E722 (pyproject.toml:2) and your automation names a ruff check "
            "(.github/workflows/ci.yml:8); an instruction line may add text without adding enforcement.")
CONFIG_LINE = ("Redundancy: your ruff configuration selects E722 (pyproject.toml:2); I found no CI, Makefile, pre-commit, tox "
               "or nox file that names a ruff check, so nothing here shows the rule is checked on every change.")
FORBIDDEN = ("harm", "hurt", "worse", "damag", "degrad", "bloat", "waste", "bad")


@ON_PATH
class SelectedAndRun(RedundancyCase):
    def test_a_rule_the_pyproject_selects_and_a_workflow_runs_is_enforced_and_run(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        done, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "enforced-and-run")
        self.assertEqual((rule["config"]["file"], rule["config"]["line"]), ("pyproject.toml", line_of(PYPROJECT, '"E722"')))
        self.assertEqual([(a["file"], a["line"], a["kind"]) for a in rule["automation"]],
                         [(".github/workflows/ci.yml", line_of(WORKFLOW, "ruff check"), "github-actions")])
        self.assertEqual(rule["card_line"], RUN_LINE)
        self.assertEqual((done.returncode, report["status"], report["reasons"]), (1, "findings", []))
        # the oracle: ruff says the rule is enabled for this repository and reports it on code that breaks it
        self.assertIn("E722", ruff_enabled(root))
        self.assertTrue(ruff_fires(root, "src/app.py", ["E722"]))

    def test_the_same_configuration_with_no_automation_file_is_enforced_by_config_only(self):
        root = self.repo({"pyproject.toml": PYPROJECT})
        done, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "enforced-by-config")
        self.assertEqual(rule["automation"], [])
        self.assertEqual((rule["config"]["file"], rule["config"]["line"]), ("pyproject.toml", 2))
        self.assertEqual(rule["card_line"], CONFIG_LINE)
        self.assertEqual((done.returncode, report["status"]), (1, "findings"))

    def test_a_repository_with_no_ruff_configuration_does_not_enforce_it(self):
        root = self.repo({".github/workflows/ci.yml": WORKFLOW})
        done, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "not-enforced")
        self.assertIsNone(rule["config"])
        self.assertIsNone(rule["card_line"])
        self.assertEqual((done.returncode, report["status"], report["reasons"]), (0, "clean", []))
        # ruff's own default may enable the rule with no configuration at all; the report says so instead of hiding it
        self.assertEqual(rule["codes"][0]["enabled_by_ruff_default"], "E722" in ruff_default_enabled(root))
        self.assertFalse(rule["codes"][0]["selected_by_config"])

    def test_a_configuration_that_does_not_name_the_rule_does_not_select_it(self):
        text = "[tool.ruff]\nline-length = 100\n"
        root = self.repo({"pyproject.toml": text, ".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root, "--rule", "py-err-001")
        self.assertEqual(self.rule(report, "py-err-001")["outcome"], "not-enforced")

    def test_a_rule_the_configuration_selects_and_ignores_is_not_enforced_because_ruff_says_it_is_off(self):
        text = '[tool.ruff.lint]\nselect = ["E722"]\nignore = ["E722"]\n'
        root = self.repo({"pyproject.toml": text, ".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root, "--rule", "py-err-001")
        self.assertEqual(self.rule(report, "py-err-001")["outcome"], "not-enforced")
        self.assertNotIn("E722", ruff_enabled(root))
        self.assertFalse(ruff_fires(root, "src/app.py", ["E722"]))

    def test_a_prefix_selector_is_attributed_to_its_own_line(self):
        text = '[tool.ruff]\nline-length = 100\n\n[tool.ruff.lint]\nextend-select = [\n    "F",\n    "E7",  # pycodestyle errors\n]\n'
        root = self.repo({"pyproject.toml": text})
        _, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "enforced-by-config")
        self.assertEqual((rule["config"]["file"], rule["config"]["line"], rule["config"]["selector"]),
                         ("pyproject.toml", line_of(text, '"E7"'), "E7"))

    def test_an_unrelated_prefix_selector_before_the_rule_is_not_the_line_that_is_reported(self):
        text = '[tool.ruff.lint]\nselect = [\n    "E",\n    "B",\n    "BLE",\n]\n'
        root = self.repo({"pyproject.toml": text})
        _, report = self.screen(root, "--rule", "py-err-003")  # BLE001; ruff's `B` is flake8-bugbear, not BLE
        rule = self.rule(report, "py-err-003")
        self.assertEqual(rule["outcome"], "enforced-by-config")
        self.assertIn("BLE001", ruff_enabled(root))
        self.assertEqual((rule["config"]["file"], rule["config"]["line"], rule["config"]["selector"]),
                         ("pyproject.toml", line_of(text, '"BLE"'), "BLE"))

    def test_an_unrelated_prefix_selector_does_not_make_a_default_rule_selected_by_the_configuration(self):
        root = self.repo({"pyproject.toml": '[tool.ruff.lint]\nextend-select = ["B"]\n'})  # B is flake8-bugbear; BLE001 is not in it
        _, report = self.screen(root, "--rule", "py-err-003")
        rule = self.rule(report, "py-err-003")
        self.assertIn("BLE001", ruff_default_enabled(root))  # ruff enables it by default, and `B` does not select it
        self.assertEqual((rule["outcome"], rule["config"]), ("not-enforced", None))
        self.assertFalse(rule["codes"][0]["selected_by_config"])

    def test_the_exact_code_is_reported_over_a_prefix_that_also_covers_it(self):
        text = '[tool.ruff.lint]\nselect = [\n    "E7",\n    "E722",\n]\n'
        root = self.repo({"pyproject.toml": text})
        _, report = self.screen(root, "--rule", "py-err-001")
        config = self.rule(report, "py-err-001")["config"]
        self.assertEqual((config["line"], config["selector"]), (line_of(text, '"E722"'), "E722"))

    def test_a_ruff_toml_and_an_extended_file_are_read_where_the_selection_is(self):
        files = {"ruff.toml": 'extend = "base.toml"\nline-length = 100\n', "base.toml": '[lint]\nselect = ["E722"]\n'}
        root = self.repo(files)
        _, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "enforced-by-config")
        self.assertEqual((rule["config"]["file"], rule["config"]["line"]), ("base.toml", 2))

    def test_a_user_level_ruff_configuration_outside_the_repository_is_not_the_repositorys_own(self):
        home = self.scratch / "home" / "ruff"
        home.mkdir(parents=True)
        (home / "ruff.toml").write_text('[lint]\nselect = ["E722"]\n', encoding="utf-8")
        root = self.repo({".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root, "--rule", "py-err-001", env={"XDG_CONFIG_HOME": str(home.parent)})
        self.assertEqual(self.rule(report, "py-err-001")["outcome"], "not-enforced")

    def test_a_ruff_configuration_in_a_subfolder_is_not_resolved_and_is_not_guessed(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW,
                          "pkg/ruff.toml": f'[lint]\nselect = ["{NOT_RUFF}"]\n', "pkg/mod.py": BARE_EXCEPT})
        done, report = self.screen(root, "--rule", "py-err-001")
        rule = self.rule(report, "py-err-001")
        self.assertEqual(rule["outcome"], "unknown")
        self.assertEqual((done.returncode, report["status"]), (2, "inconclusive"))
        self.assertEqual([reason["kind"] for reason in report["reasons"]], ["nested-config"])
        self.assertIn("pkg/ruff.toml", report["reasons"][0]["message"])


@ON_PATH
class OtherTools(RedundancyCase):
    def test_a_rule_an_ast_grep_check_backs_is_not_covered_and_nothing_else_is_said(self):
        root = self.repo({"pyproject.toml": PYPROJECT})
        done, report = self.screen(root, "--rule", "py-test-001")
        rule = self.rule(report, "py-test-001")
        self.assertEqual((rule["outcome"], rule["tool"]), ("not-covered", "ast-grep"))
        self.assertEqual(rule["note"], "not covered by this screen")
        self.assertIsNone(rule["card_line"])
        self.assertEqual((done.returncode, report["status"]), (0, "clean"))

    def test_a_script_backed_rule_is_not_covered(self):
        root = self.repo({"pyproject.toml": PYPROJECT})
        _, report = self.screen(root, "--rule", "py-err-005")
        self.assertEqual(self.rule(report, "py-err-005")["outcome"], "not-covered")

    def test_an_eslint_rule_is_not_covered_and_the_repositorys_eslint_is_never_run(self):
        eslint = [entry["id"] for entry in catalog_entries(TYPESCRIPT_CATALOG) if entry["detection"]["method"] == "eslint"]
        self.assertTrue(eslint, "the TypeScript catalog should hold at least one eslint rule")
        marker = self.scratch / "eslint-ran"
        shim = self.scratch / "bin"
        shim.mkdir()
        for name in ("eslint", "node"):
            (shim / name).write_text(f"#!/bin/sh\necho ran >> {marker}\n", encoding="utf-8")
            (shim / name).chmod(0o755)
        config = f"require('fs').writeFileSync({str(marker)!r}, 'config loaded');\nmodule.exports = [];\n"
        root = self.repo({"eslint.config.js": config, "package.json": "{}\n", "src/index.ts": "export const x = 1;\n"})
        env = {"PATH": f"{shim}:" + os.environ["PATH"]}
        done, report = self.screen(root, "--rule", eslint[0], catalog=TYPESCRIPT_CATALOG, env=env)
        rule = self.rule(report, eslint[0])
        self.assertEqual((rule["outcome"], rule["tool"], rule["note"]), ("not-covered", "eslint", "not covered by this screen"))
        self.assertFalse(marker.exists(), "the screen ran eslint or loaded the repository's eslint configuration")
        self.assertEqual(done.returncode, 0)


@ON_PATH
class TheReport(RedundancyCase):
    def test_the_report_has_a_stable_shape_and_counts_each_outcome(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root)
        self.assertEqual(list(report), ["status", "reasons", "root", "ruff", "automation", "counts", "rules"])
        self.assertEqual(set(report["ruff"]), {"status", "version", "config_file"})
        self.assertEqual((report["ruff"]["status"], report["ruff"]["config_file"]), ("ok", "pyproject.toml"))
        self.assertTrue(report["ruff"]["version"].startswith("ruff "))
        self.assertEqual(set(report["automation"]), {"files_read", "runs", "altered"})
        for rule in report["rules"]:
            with self.subTest(rule["id"]):
                self.assertEqual(list(rule), ["id", "tool", "refs", "outcome", "codes", "config", "automation", "exceptions",
                                              "card_line", "note"])
        outcomes = {rule["outcome"] for rule in report["rules"]}
        self.assertEqual(set(report["counts"]), {"enforced-and-run", "enforced-by-config", "not-enforced", "unknown", "not-covered"})
        self.assertEqual(sum(report["counts"].values()), len(report["rules"]))
        self.assertLessEqual(outcomes, set(report["counts"]))
        self.assertEqual(report["counts"]["enforced-and-run"], 1)  # only E722 is selected, so only py-err-001
        self.assertEqual([rule["id"] for rule in report["rules"]], [entry["id"] for entry in catalog_entries()])  # the catalog's order

    def test_the_screen_writes_nothing_in_the_repository(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        before = sorted(str(path.relative_to(root)) for path in root.rglob("*") if ".git" not in path.parts)
        self.screen(root)
        after = sorted(str(path.relative_to(root)) for path in root.rglob("*") if ".git" not in path.parts)
        self.assertEqual(after, before)

    def test_a_root_that_is_not_a_folder_is_a_usage_error_with_no_report(self):
        done = self.run_screen(self.scratch / "nowhere")
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("nowhere", done.stderr)

    def test_a_rule_id_that_is_not_in_the_checks_is_a_usage_error(self):
        root = self.repo({"pyproject.toml": PYPROJECT})
        done = self.run_screen(root, "--rule", "py-nope-999")
        self.assertEqual(done.returncode, 2)
        self.assertIn("py-nope-999", done.stderr)

    def test_the_card_wording_claims_no_harm_and_no_measured_effect(self):
        root = self.repo({"pyproject.toml": PYPROJECT, ".github/workflows/ci.yml": WORKFLOW})
        _, report = self.screen(root, "--rule", "py-err-001")
        line = self.rule(report, "py-err-001")["card_line"].lower()
        for word in FORBIDDEN:
            with self.subTest(word):
                self.assertNotIn(word, line)
        self.assertIn("may add text without adding enforcement", line)


if __name__ == "__main__":
    unittest.main()
