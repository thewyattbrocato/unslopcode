"""Every option SKILL.md and the references name is one the script takes.

Until now one assertion pinned one option, so a renamed option in the docs could ship: the agent would run a command that
the script refuses. The check asks each script's own `--help`. The negative controls plant a wrong option in a copy of
the docs and expect it to be named.
"""
import unittest

from helpers import TempTree
import docsflags


class DocsFlags(TempTree):
    def edit(self, relative, old, new):
        path = self.skill / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, "the control needs this text in the doc")
        path.write_text(text.replace(old, new), encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_option_the_docs_name_is_accepted(self):
        self.assertEqual(docsflags.unknown_flags(self.skill), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_docs_name_the_scripts_this_test_expects_to_ask(self):
        self.assertLessEqual({"detect", "export", "inventory", "ledger"}, set(docsflags.script_names(self.skill)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_renamed_option_is_found_whether_it_stands_alone_or_belongs_to_a_script(self):
        self.edit("SKILL.md", "`--revisit-after`", "`--revisit-by`")
        self.edit("SKILL.md", "`export.py --repo <repo>`", "`export.py --repository <repo>`")
        self.edit("SKILL.md", "`--skip-tool eslint`", "`--skip-tools eslint`")
        found = docsflags.unknown_flags(self.skill)
        for flag in ("--revisit-by", "--repository", "--skip-tools"):
            with self.subTest(flag):
                self.assertTrue(any(flag in line for line in found), found)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_option_of_another_script_is_found(self):
        self.edit("SKILL.md", "`detect.py <repo> --checks <catalogs> [--scope <path>]`",
                  "`detect.py <repo> --checks <catalogs> [--write]`")
        self.assertTrue(any("--write" in line and "SKILL.md" in line for line in docsflags.unknown_flags(self.skill)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_option_of_another_subcommand_is_found(self):
        self.edit("references/ledger-guide.md", "`ledger.py --file <ledger> migrate --dry-run`", "`ledger.py --file <ledger> set --dry-run`")
        self.assertTrue(any("--dry-run" in line for line in docsflags.unknown_flags(self.skill)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_options_of_git_and_ruff_are_not_held_to_the_scripts(self):
        self.edit("SKILL.md", "`git status --porcelain --untracked-files=no`", "`git status --porcelain --untracked-files=no --short`")
        self.assertEqual(docsflags.unknown_flags(self.skill), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_flag_that_only_the_help_prose_names_is_not_an_option(self):
        # A help text written by hand in argparse's layout: --ghost and --invented appear only inside descriptions.
        help_text = (
            "usage: tool.py [-h] [--real REAL] [--long-option-name ARGUMENT]\n"
            "\n"
            "Run the tool; it never takes --ghost.\n"
            "\n"
            "options:\n"
            "  -h, --help            show this help message and exit\n"
            "  --real REAL           like --ghost, which this tool does not have\n"
            "  --long-option-name ARGUMENT\n"
            "                        also takes --invented in some older versions\n"
            "  -v, --verbose         say more\n"
        )
        self.assertEqual(docsflags.options_of(help_text), {"--help", "--real", "--long-option-name", "--verbose"})


if __name__ == "__main__":
    unittest.main()
