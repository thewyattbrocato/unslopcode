"""Which automation files run `ruff check`, read the way each kind of file runs its commands.

A step that is only named `ruff check`, a comment, an echo, a formatter run or a `ruff check` that is told to pass
whatever it finds are not a repository running its checks. The scan takes a folder and the list of tracked paths, so
these tests need no ruff and no git: they write the files and read the result.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _automation


def scan(files):
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        for relative, text in files.items():
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            (root / relative).write_text(text, encoding="utf-8")
        return _automation.scan(str(root), sorted(files))


def runs(files):
    return [(run["file"], run["line"], run["kind"]) for run in scan(files).runs]


WORKFLOW = ".github/workflows/ci.yml"
STEPS = "name: ci\njobs:\n  lint:\n    steps:\n"


class Workflows(unittest.TestCase):
    def test_a_run_step_is_a_run_and_its_line_is_the_line_that_holds_the_command(self):
        self.assertEqual(runs({WORKFLOW: STEPS + "      - run: ruff check .\n"}), [(WORKFLOW, 5, "github-actions")])

    def test_a_block_scalar_run_reports_the_line_of_the_command_inside_it(self):
        text = STEPS + "      - name: lint\n        run: |\n          pip install ruff\n          ruff check src\n"
        self.assertEqual(runs({WORKFLOW: text}), [(WORKFLOW, 8, "github-actions")])

    def test_yaml_workflows_with_either_extension_and_the_other_ci_files_count(self):
        step = STEPS + "      - run: ruff check .\n"
        self.assertEqual(runs({".github/workflows/lint.yaml": step}), [(".github/workflows/lint.yaml", 5, "github-actions")])
        self.assertEqual(runs({".gitlab-ci.yml": "lint:\n  script:\n    - ruff check .\n"}), [(".gitlab-ci.yml", 3, "gitlab-ci")])

    def test_a_step_that_only_names_ruff_check_is_not_a_run(self):
        self.assertEqual(runs({WORKFLOW: STEPS + "      - name: Run ruff check\n        run: pytest\n"}), [])

    def test_a_comment_and_an_echo_are_not_a_run(self):
        text = (STEPS + "      # ruff check .\n      - run: echo \"ruff check\"\n      - run: echo ruff check\n      - run: |\n"
                "          # ruff check .\n          printf 'ruff check'\n          echo ruff check .\n")
        self.assertEqual(runs({WORKFLOW: text}), [])

    def test_a_command_after_an_echo_on_the_same_line_is_a_run(self):
        self.assertEqual(runs({WORKFLOW: STEPS + "      - run: echo start && ruff check .\n"}), [(WORKFLOW, 5, "github-actions")])

    def test_the_ruff_action_runs_check_by_default_and_not_when_given_format(self):
        action = "      - uses: astral-sh/ruff-action@v3\n"
        self.assertEqual(runs({WORKFLOW: STEPS + action}), [(WORKFLOW, 5, "github-actions")])
        self.assertEqual(runs({WORKFLOW: STEPS + action + "        with:\n          args: format --check\n"}), [])
        self.assertEqual(runs({WORKFLOW: STEPS + action + "        with:\n          args: check --fix\n"}), [(WORKFLOW, 5, "github-actions")])

    def test_ruff_format_is_not_ruff_check(self):
        result = scan({WORKFLOW: STEPS + "      - run: ruff format --check .\n"})
        self.assertEqual((result.runs, result.altered), ([], []))

    def test_the_ways_of_starting_ruff_all_count(self):
        for command in ("python -m ruff check .", "python3 -m ruff check .", "uvx ruff check .", "uv run ruff check .",
                        "./venv/bin/ruff check .", "pipx run ruff check .", "cd src && ruff check ."):
            with self.subTest(command):
                self.assertEqual(len(runs({WORKFLOW: STEPS + f"      - run: {command}\n"})), 1)

    def test_a_word_that_only_starts_like_check_is_not_ruff_check(self):
        self.assertEqual(runs({WORKFLOW: STEPS + "      - run: ruff checker .\n"}), [])


class OtherFiles(unittest.TestCase):
    def test_a_makefile_recipe_is_a_run_and_a_variable_or_an_echo_is_not(self):
        text = "LINT = ruff check .\n\nlint:\n\t@echo ruff check\n\truff check src\n"
        self.assertEqual(runs({"Makefile": text}), [("Makefile", 5, "makefile")])
        self.assertEqual(runs({"GNUmakefile": "lint:\n\truff check .\n"}), [("GNUmakefile", 2, "makefile")])

    def test_a_pre_commit_hook_for_check_is_a_run_and_the_formatter_hook_is_not(self):
        base = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    rev: v0.1.0\n    hooks:\n"
        self.assertEqual(runs({".pre-commit-config.yaml": base + "      - id: ruff\n"}), [(".pre-commit-config.yaml", 5, "pre-commit")])
        self.assertEqual(runs({".pre-commit-config.yaml": base + "      - id: ruff-check\n"}), [(".pre-commit-config.yaml", 5, "pre-commit")])
        self.assertEqual(runs({".pre-commit-config.yaml": base + "      - id: ruff-format\n"}), [])
        local = "repos:\n  - repo: local\n    hooks:\n      - id: lint\n        entry: ruff check\n        language: system\n"
        self.assertEqual(runs({".pre-commit-config.yaml": local}), [(".pre-commit-config.yaml", 5, "pre-commit")])

    def test_a_tox_command_and_a_nox_session_are_runs(self):
        self.assertEqual(runs({"tox.ini": "[testenv:lint]\ncommands =\n    ruff check src\n"}), [("tox.ini", 3, "tox")])
        nox = 'import nox\n\ndef lint(session):\n    session.run("ruff", "check", ".")\n'
        self.assertEqual(runs({"noxfile.py": nox}), [("noxfile.py", 4, "nox")])
        self.assertEqual(runs({"noxfile.py": nox.replace('"check"', '"format"')}), [])

    def test_a_file_that_is_not_automation_is_not_read(self):
        result = scan({"README.md": "Run `ruff check .` before you push.\n", "docs/notes.txt": "ruff check\n"})
        self.assertEqual((result.runs, result.files_read), ([], []))

    def test_the_files_read_are_reported_so_a_clean_answer_can_be_checked(self):
        result = scan({WORKFLOW: STEPS + "      - run: pytest\n", "Makefile": "all:\n\ttrue\n", "src/app.py": "x = 1\n"})
        self.assertEqual(sorted(result.files_read), [WORKFLOW, "Makefile"])


class CommandsThatDoNotCheckTheRepository(unittest.TestCase):
    def test_a_check_that_is_given_other_rules_or_other_configuration_is_altered_not_a_run(self):
        for flag in ("--select E722", "--extend-select E722", "--ignore E722", "--extend-ignore E722", "--isolated",
                     "--config other.toml", "--per-file-ignores a.py:E722", "--exit-zero"):
            with self.subTest(flag):
                result = scan({WORKFLOW: STEPS + f"      - run: ruff check {flag} .\n"})
                self.assertEqual(result.runs, [])
                self.assertEqual([(a["file"], a["line"]) for a in result.altered], [(WORKFLOW, 5)])

    def test_any_option_outside_the_short_list_of_harmless_ones_makes_a_check_altered(self):
        for flag in ("-e", "--fix-only", "--add-noqa", "--exclude src", "--extend-exclude src", "--target-version py38",
                     "--diff", "--no-such-option", "-eq"):
            with self.subTest(flag):
                result = scan({WORKFLOW: STEPS + f"      - run: ruff check {flag} .\n"})
                self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [5]))

    def test_the_harmless_options_leave_a_check_a_run(self):
        for flag in ("--no-cache", "--output-format=github", "--output-format github", "--fix", "--unsafe-fixes",
                     "--show-fixes", "-q", "-v", "--quiet", "--verbose", "--preview", "--force-exclude",
                     "--exit-non-zero-on-fix", "--fix --exit-non-zero-on-fix", "-"):
            with self.subTest(flag):
                result = scan({WORKFLOW: STEPS + f"      - run: ruff check {flag} src tests\n"})
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([5], []))

    def test_a_nox_session_is_judged_by_every_option_it_passes(self):
        def nox(call):
            return scan({"noxfile.py": f"import nox\n\ndef lint(session):\n    {call}\n"})
        for call in ('session.run("ruff", "check", "-e")', 'session.run("ruff check -e")', 'session.run("ruff", "check", "--fix-only")'):
            with self.subTest(call):
                result = nox(call)
                self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [4]))
        for call in ('session.run("ruff", "check", ".")', 'session.run("ruff", "check", "--output-format=github", ".")'):
            with self.subTest(call):
                result = nox(call)
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([4], []))

    def test_a_check_whose_failure_is_swallowed_is_altered(self):
        for tail in ("|| true", "|| :", "|| exit 0"):
            with self.subTest(tail):
                result = scan({"Makefile": f"lint:\n\truff check . {tail}\n"})
                self.assertEqual(result.runs, [])
                self.assertEqual(len(result.altered), 1)

    def test_a_check_whose_failure_is_followed_by_any_other_command_is_altered(self):
        for tail in ("|| echo failed", "|| echo failed && true"):
            with self.subTest(tail):
                result = scan({"Makefile": f"lint:\n\truff check . {tail}\n"})
                self.assertEqual((result.runs, len(result.altered)), ([], 1))

    def test_a_check_whose_error_is_ignored_by_a_leading_dash_is_altered(self):
        for recipe in ("-ruff check .", "@-ruff check .", "-@ruff check .", "- ruff check ."):
            with self.subTest(recipe):
                result = scan({"Makefile": f"lint:\n\t{recipe}\n"})
                self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [2]))
        result = scan({"tox.ini": "[testenv]\ncommands =\n    - ruff check src\n"})
        self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [3]))

    def test_the_other_leading_marks_of_a_make_recipe_do_not_change_a_run(self):
        for recipe in ("@ruff check .", "+ruff check .", "@+ruff check .", "  ruff check ."):
            with self.subTest(recipe):
                result = scan({"Makefile": f"lint:\n\t{recipe}\n"})
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([2], []))

    def test_a_check_followed_by_another_command_after_a_semicolon_or_a_pipe_is_altered(self):
        for tail in ("; true", "; pytest", "| tee out.txt", "| head"):
            with self.subTest(tail):
                result = scan({WORKFLOW: STEPS + f"      - run: ruff check . {tail}\n"})
                self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [5]))

    def test_a_check_that_follows_other_commands_or_is_followed_by_and_is_a_run(self):
        for command in ("echo start; ruff check .", "cd src && ruff check .", "ruff check . && pytest"):
            with self.subTest(command):
                result = scan({WORKFLOW: STEPS + f"      - run: {command}\n"})
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([5], []))

    def test_a_gitlab_command_with_a_trailing_backslash_is_not_joined_to_the_next_list_item(self):
        result = scan({".gitlab-ci.yml": "lint:\n  script:\n    - ruff check . \\\n    - pytest\n"})
        self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [3]))

    def test_a_continued_command_is_judged_whole_so_an_option_on_the_next_line_counts(self):
        for name, text, line in (("Makefile", "lint:\n\truff check . \\\n\t  --select E\n", 2),
                                 (WORKFLOW, STEPS + "      - run: |\n          ruff check . \\\n            --exit-zero\n", 6),
                                 ("tox.ini", "[testenv]\ncommands =\n    ruff check . \\\n        --isolated\n", 3)):
            with self.subTest(name):
                result = scan({name: text})
                self.assertEqual(result.runs, [])
                self.assertEqual([item["line"] for item in result.altered], [line])

    def test_a_continuation_that_cannot_be_read_is_never_a_run(self):
        result = scan({"Makefile": "lint:\n\truff check . \\\n    --select E\n"})
        self.assertEqual((result.runs, len(result.altered)), ([], 1))

    def test_a_continued_plain_command_is_one_run(self):
        result = scan({"Makefile": "lint:\n\truff check \\\n\t  --fix .\n"})
        self.assertEqual(([run["line"] for run in result.runs], result.altered), ([2], []))

    def test_a_pre_commit_hook_given_other_rules_or_no_failure_is_altered_not_a_run(self):
        base = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    hooks:\n"
        for args in ("[--select, I, --fix]", "[--exit-zero]", "['--config', 'other.toml']", "[--isolated]",
                     "\n          - --select\n          - I"):
            with self.subTest(args):
                result = scan({".pre-commit-config.yaml": base + f"      - id: ruff\n        args: {args}\n"})
                self.assertEqual(result.runs, [])
                self.assertEqual([(a["file"], a["line"]) for a in result.altered], [(".pre-commit-config.yaml", 4)])

    def test_a_pre_commit_hook_with_plain_args_or_none_is_a_run(self):
        base = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    hooks:\n"
        for hook in ("      - id: ruff\n        args: [--fix]\n", "      - id: ruff\n", "      - id: ruff-check\n        args: [--fix]\n"):
            with self.subTest(hook):
                result = scan({".pre-commit-config.yaml": base + hook})
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([4], []))

    def test_a_hook_args_spelling_that_is_not_read_leaves_the_hook_a_plain_run(self):
        base = "repos:\n  - repo: https://github.com/astral-sh/ruff-pre-commit\n    hooks:\n      - id: ruff\n"
        for args in ("        args: [\n          --select, I,\n          --fix,\n        ]\n",
                     "        args: >-\n          --select I\n",
                     "        args:\n          # only imports\n          - --select\n          - I\n"):
            with self.subTest(args):
                result = scan({".pre-commit-config.yaml": base + args})
                self.assertEqual(([run["line"] for run in result.runs], result.altered), ([4], []))

    def test_the_args_of_another_hook_do_not_change_a_plain_one(self):
        text = ("repos:\n  - repo: r\n    hooks:\n      - id: ruff\n      - id: ruff-format\n        args: [--select, I]\n"
                "  - repo: s\n    hooks:\n      - id: other\n        args: [--exit-zero]\n")
        result = scan({".pre-commit-config.yaml": text})
        self.assertEqual(([run["line"] for run in result.runs], result.altered), ([4], []))

    def test_a_hook_named_ruff_that_has_its_own_entry_is_judged_by_that_entry_alone(self):
        def hook(entry, extra=""):
            return (".pre-commit-config.yaml",
                    f"repos:\n  - repo: local\n    hooks:\n      - id: ruff\n        name: ruff\n        entry: {entry}\n"
                    f"        language: system\n{extra}")
        result = scan(dict([hook("ruff check --select I --fix")]))
        self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [6]))
        result = scan(dict([hook("ruff format")]))
        self.assertEqual((result.runs, result.altered), ([], []))
        result = scan(dict([hook("ruff check", "        args: [--fix]\n")]))
        self.assertEqual(([run["line"] for run in result.runs], result.altered), ([6], []))
        result = scan(dict([hook("ruff check", "        args: [--select, I]\n")]))
        self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [6]))

    def test_a_local_pre_commit_hook_takes_its_args_into_account(self):
        local = "repos:\n  - repo: local\n    hooks:\n      - id: lint\n        entry: ruff check\n        language: system\n"
        result = scan({".pre-commit-config.yaml": local + "        args: [--select, I]\n"})
        self.assertEqual((result.runs, [item["line"] for item in result.altered]), ([], [5]))

    def test_a_plain_run_is_a_run_even_beside_an_altered_one(self):
        result = scan({"Makefile": "lint:\n\truff check .\n\truff check --select E722 .\n"})
        self.assertEqual([(run["line"]) for run in result.runs], [2])
        self.assertEqual([(run["line"]) for run in result.altered], [3])


class Unreadable(unittest.TestCase):
    def test_a_symlinked_workflow_is_unreadable_not_clean(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "real.yml").write_text(STEPS + "      - run: ruff check .\n", encoding="utf-8")
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / WORKFLOW).symlink_to(root / "real.yml")
            result = _automation.scan(str(root), [WORKFLOW])
        self.assertEqual((result.runs, result.unreadable), ([], [WORKFLOW]))

    def test_a_tracked_automation_file_that_is_missing_from_the_folder_is_unreadable(self):
        with tempfile.TemporaryDirectory() as scratch:
            result = _automation.scan(scratch, ["Makefile"])
        self.assertEqual(result.unreadable, ["Makefile"])


if __name__ == "__main__":
    unittest.main()
