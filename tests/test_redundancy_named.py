"""The automation outcome says the repository's automation NAMES a ruff check; it does not say the check can fail the build.

The screen reads which commands a file names, not the modifiers that change whether the check can fail or which files it
covers. Each test builds a repository with one example of such a modifier and runs the real command: the outcome value
stays `enforced-and-run` (the JSON is stable), the card line says the automation names a ruff check, and the rule's note
carries the one plain sentence that states the limit.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import unittest

import toolskip
from redundancycli import PYPROJECT, WORKFLOW, RedundancyCase

ON_PATH = toolskip.skip_unless_on_path("ruff")
LIMIT = ("Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, "
         "allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background "
         "jobs) are not read, so the outcome means 'named', not 'enforced in CI'.")
PRE_COMMIT = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v0.1.0\n    hooks:\n      - id: ruff\n"
STEPS = "name: ci\non: [push]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n"
CASES = {
    "a step-level continue-on-error": {".github/workflows/ci.yml": STEPS + "      - run: ruff check .\n        continue-on-error: true\n"},
    "a GitLab allow_failure": {".gitlab-ci.yml": "lint:\n  script:\n    - ruff check .\n  allow_failure: true\n"},
    "a nox success_codes": {"noxfile.py": 'import nox\n\ndef lint(session):\n    session.run("ruff", "check", ".", success_codes=[0, 1])\n'},
    "a pre-commit hook with a file filter": {".pre-commit-config.yaml": "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v0.1.0\n    hooks:\n      - id: ruff\n        files: ^docs/\n"},
    "a pre-commit hook with a multi-line flow-list args": {".pre-commit-config.yaml": PRE_COMMIT + "        args: [\n          --select, I,\n          --fix,\n        ]\n"},
    "a pre-commit hook with a block-scalar args": {".pre-commit-config.yaml": PRE_COMMIT + "        args: >-\n          --select I\n"},
    "a pre-commit hook with an args split by a comment line": {".pre-commit-config.yaml": PRE_COMMIT + "        args:\n          # only imports\n          - --select\n          - I\n"},
    "a ruff-action input": {".github/workflows/ci.yml": STEPS + "      - uses: astral-sh/ruff-action@v3\n        with:\n          src: docs\n"},
    "a quoted flag": {".github/workflows/ci.yml": STEPS + "      - run: ruff check \"--exclude=src\" .\n"},
    "a variable flag": {".github/workflows/ci.yml": STEPS + "      - run: ruff check $RUFF_FLAGS .\n"},
    "a negated command": {"Makefile": "lint:\n\t! ruff check .\n"},
    "a background job": {".github/workflows/ci.yml": STEPS + "      - run: ruff check . &\n"},
}


@ON_PATH
class Named(RedundancyCase):
    def screen_case(self, files):
        root = self.repo({"pyproject.toml": PYPROJECT, **files})
        _, report = self.screen(root, "--rule", "py-err-001")
        return self.rule(report, "py-err-001")

    def test_each_unread_modifier_still_gives_the_stable_outcome_and_the_word_names(self):
        for what, files in CASES.items():
            with self.subTest(what):
                rule = self.screen_case(files)
                self.assertEqual(rule["outcome"], "enforced-and-run", rule)
                self.assertIn("your automation names a ruff check (", rule["card_line"])
                self.assertNotIn("runs ruff check", rule["card_line"])
                self.assertIn(LIMIT, rule["note"])

    def test_a_plain_named_check_carries_the_same_limit_sentence(self):
        rule = self.screen_case({".github/workflows/ci.yml": WORKFLOW})
        self.assertEqual(rule["outcome"], "enforced-and-run")
        self.assertIn(LIMIT, rule["note"])
        self.assertEqual(rule["note"].count(LIMIT), 1)

    def test_the_configuration_only_line_says_names_too(self):
        rule = self.screen_case({})
        self.assertEqual(rule["outcome"], "enforced-by-config")
        self.assertIn("names a ruff check", rule["card_line"])
        self.assertNotIn(LIMIT, rule["note"])  # no automation was found, so there is nothing to qualify


if __name__ == "__main__":
    unittest.main()
