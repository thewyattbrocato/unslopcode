"""inventory's `instruction_health` is never silently clean: a file it cannot read makes the section `inconclusive`.

The advisory section never changes inventory's exit code.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import subprocess
import unittest

from gitrepo import RepoCase
from healthkit import MISSING_PATH, UNKNOWN_COMMAND, found, health, run_inventory, sample_files


class Unreadable(RepoCase):
    def agents_replaced_by_a_directory(self):
        root = self.repo(sample_files({"AGENTS.md": "Run `make nothing`.\n"}))
        os.remove(os.path.join(root, "AGENTS.md"))
        os.mkdir(os.path.join(root, "AGENTS.md"))
        return root

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_named_like_an_instruction_file_is_inconclusive_with_a_reason(self):
        root = self.agents_replaced_by_a_directory()
        self.assertTrue(subprocess.run(["git", "-C", root, "ls-files", "AGENTS.md"], capture_output=True, text=True).stdout.strip())
        code, out, err = run_inventory(root)
        report = out["instruction_health"]
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual([(r["file"], r["kind"]) for r in report["reasons"]], [("AGENTS.md", "unreadable")])
        self.assertTrue(report["reasons"][0]["message"])
        self.assertEqual(report["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_utf8_is_inconclusive_with_a_reason_and_is_not_guessed_at(self):
        root = self.repo(sample_files({"AGENTS.md": b"# Rules\nRun `make nothing`.\n\xff\xfe broken\n"}))
        code, out, _ = run_inventory(root)
        report = out["instruction_health"]
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual([(r["file"], r["kind"]) for r in report["reasons"]], [("AGENTS.md", "not-utf8")])
        self.assertEqual(report["findings"]["total"], 0, "a file that cannot be read yields no findings from it")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_other_files_are_still_checked_and_their_findings_are_listed(self):
        root = self.repo(sample_files({"AGENTS.md": b"\xff\xfe", "CLAUDE.md": "Open `legacy/`.\n"}))
        report = health(root)
        self.assertEqual(report["status"], "inconclusive")
        self.assertEqual(found(report), {("CLAUDE.md", 1, MISSING_PATH)})
        self.assertEqual(report["files_checked"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_in_place_of_an_instruction_file_is_not_followed_and_is_inconclusive(self):
        root = self.repo(sample_files({"real.md": "Run `make nothing`.\n"}), symlinks={"AGENTS.md": "real.md"})
        report = health(root)
        self.assertEqual((report["status"], [r["kind"] for r in report["reasons"]]), ("inconclusive", ["unreadable"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_over_the_size_limit_is_inconclusive(self):
        root = self.repo(sample_files({"AGENTS.md": "x" * 100}))
        import inventory
        original = inventory.MAX_BYTES
        inventory.MAX_BYTES = 10
        self.addCleanup(setattr, inventory, "MAX_BYTES", original)
        report = inventory.collect(root)["instruction_health"]
        self.assertEqual((report["status"], [r["kind"] for r in report["reasons"]]), ("inconclusive", ["unreadable"]))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_sensitive_path_that_looks_like_an_instruction_file_is_never_opened_or_counted(self):
        root = self.repo(sample_files({".cursor/rules/server.pem": "Run `make nothing`.\n"}))
        report = health(root)
        self.assertEqual((report["status"], report["files_checked"], report["reasons"]), ("clean", 0, []))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_findings_never_change_the_exit_code(self):
        root = self.repo(sample_files({"AGENTS.md": "`make nothing` and `legacy/`\u202e\n"}))
        code, out, _ = run_inventory(root)
        self.assertEqual((code, out["instruction_health"]["status"]), (0, "findings"))
        code_scope, _, err = run_inventory(root, "--scope", "no-such-folder")
        self.assertEqual(code_scope, 2, "the existing usage error keeps its exit code")
        self.assertIn("does not exist", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_section_is_there_even_when_the_repository_is_too_big_to_read(self):
        root = self.repo(sample_files({"AGENTS.md": "`make nothing`\n", "src/a.py": "x = 1\n", "src/b.py": "y = 1\n"}))
        code, out, _ = run_inventory(root, "--max-files", "1")  # 0 is refused as not a positive number; two files are over a limit of 1
        self.assertEqual((code, out["plan"]), (0, "scope"))
        self.assertEqual(out["instruction_health"]["findings"]["total"], 1)


class OwnFilesAndLinks(RepoCase):
    def report(self, files, symlinks=None):
        code, out, err = run_inventory(self.repo(sample_files(files), symlinks))
        self.assertEqual((code, err), (0, ""))
        return out["instruction_health"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_vendored_generated_fixture_and_test_instruction_files_are_not_judged_and_are_counted(self):
        broken = "Run `make nothing`.\n"
        report = self.report({
            "AGENTS.md": broken, "third_party/lib/CLAUDE.md": broken, "dist/AGENTS.md": broken,
            "tests/fixtures/x/AGENTS.md": broken, "tests/CLAUDE.md": broken,
        })
        self.assertEqual(found(report), {("AGENTS.md", 1, UNKNOWN_COMMAND)})
        self.assertEqual((report["status"], report["files_checked"], report["skipped_files"]), ("findings", 1, 4))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_to_another_checked_instruction_file_is_skipped_with_a_note_that_names_both(self):
        report = self.report({"AGENTS.md": "Run `make nothing`.\n"}, {"CLAUDE.md": "AGENTS.md", "docs/CLAUDE.md": "../AGENTS.md"})
        self.assertEqual((report["status"], report["reasons"], report["files_checked"]), ("findings", [], 1))
        self.assertEqual([(n["file"], n["target"]) for n in report["notes"]], [("CLAUDE.md", "AGENTS.md"), ("docs/CLAUDE.md", "AGENTS.md")])
        self.assertEqual(found(report), {("AGENTS.md", 1, UNKNOWN_COMMAND)})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_any_other_link_is_still_inconclusive_and_is_never_followed(self):
        cases = {
            "a broken link": ({"AGENTS.md": "ok\n"}, {"CLAUDE.md": "missing.md"}),
            "a link to a file that is not an instruction file": ({"real.md": "ok\n"}, {"CLAUDE.md": "real.md"}),
            "a link out of the repository": ({"AGENTS.md": "ok\n"}, {"CLAUDE.md": "../elsewhere/AGENTS.md"}),
            "an absolute link": ({"AGENTS.md": "ok\n"}, {"CLAUDE.md": "/etc/hosts"}),
            "two links to each other": ({}, {"CLAUDE.md": "AGENTS.md", "AGENTS.md": "CLAUDE.md"}),
        }
        for name, (files, links) in cases.items():
            with self.subTest(name):
                report = self.report(files, links)
                self.assertEqual(report["status"], "inconclusive")
                self.assertIn("unreadable", [r["kind"] for r in report["reasons"]])
                self.assertEqual(report["notes"], [])


if __name__ == "__main__":
    unittest.main()
