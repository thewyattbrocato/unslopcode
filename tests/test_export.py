import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import export
import ledger
from samples import counts, ledger as make_ledger, rule

BEGIN, END = _config.BLOCK_BEGIN, _config.BLOCK_END


def instructed(rule_id, instruction="Prefer early returns over nested conditionals."):
    return rule(id=rule_id, tier="instructed", instruction=instruction, detection={"method": "script"})


class ExportCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "db.py").write_text("x = 1\n")

    def put_ledger(self, data):
        ledger.save(self.root / ledger.DEFAULT_FILE, data)

    def export(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = export.main(["--repo", str(self.root), *args])
        return status, out.getvalue(), err.getvalue()

    def read(self, name):
        return (self.root / name).read_bytes()

    def exists(self, name):
        return (self.root / name).exists()


class BlockContent(ExportCase):
    def test_exports_accepted_rules_only_with_one_enforced_line(self):
        self.put_ledger(make_ledger(
            rule(id="py-err-001"),
            rule(id="py-err-002"),
            instructed("py-flow-001"),
            instructed("py-flow-002", "Name tests after the behaviour they pin down."),
            instructed("py-skip-001") | {"status": "skipped", "counts": counts(accepted=1, skipped=1)},
            rule(id="py-adv-001", tier="advisory", detection={"method": "llm-review"}),
        ))
        status, diff, _ = self.export("--write")
        self.assertEqual(status, 0)
        text = self.read("AGENTS.md").decode()
        self.assertEqual(text.count("ruff check src"), 1)
        self.assertIn("- Prefer early returns over nested conditionals. (py-flow-001)", text)
        self.assertIn("- Name tests after the behaviour they pin down. (py-flow-002)", text)
        self.assertNotIn("py-skip-001", text)
        self.assertNotIn("py-adv-001", text)
        self.assertNotIn("py-err-002", text)
        self.assertTrue(text.startswith(BEGIN + "\n") and text.endswith(END + "\n"))

    def test_nothing_to_export_creates_nothing(self):
        self.put_ledger(make_ledger(rule(id="py-adv-001", tier="advisory", detection={"method": "llm-review"})))
        status, diff, err = self.export("--write")
        self.assertEqual(status, 0)
        self.assertFalse(self.exists("AGENTS.md"))
        self.assertIn("nothing to export", err)

    def test_warns_above_200_lines(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        (self.root / "AGENTS.md").write_text("human line\n" * 200)
        status, _, err = self.export()
        self.assertEqual(status, 0)
        self.assertIn("over 200 lines", err)


class DryRunAndIdempotence(ExportCase):
    def setUp(self):
        super().setUp()
        self.put_ledger(make_ledger(rule(), instructed("py-flow-001")))

    def test_dry_run_is_the_default_and_writes_nothing(self):
        status, diff, err = self.export()
        self.assertEqual(status, 0)
        self.assertIn("+++ b/AGENTS.md", diff)
        self.assertIn("--- /dev/null", diff)
        self.assertIn("dry run", err)
        self.assertFalse(self.exists("AGENTS.md"))
        self.assertFalse(self.exists("CLAUDE.md"))

    def test_second_export_gives_a_zero_line_diff(self):
        (self.root / "AGENTS.md").write_bytes(b"# Notes\n\nhuman text\n")
        self.assertEqual(self.export("--write", "--with-claude-md")[0], 0)
        first = (self.read("AGENTS.md"), self.read("CLAUDE.md"))
        for flags in ([], ["--write", "--with-claude-md"]):
            status, diff, _ = self.export(*flags)
            self.assertEqual((status, diff), (0, ""))
            self.assertEqual((self.read("AGENTS.md"), self.read("CLAUDE.md")), first)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_export_says_it_is_up_to_date_on_stderr_and_a_first_one_does_not(self):
        (self.root / "AGENTS.md").write_bytes(b"# Notes\n\nhuman text\n")
        _, _, err = self.export("--write", "--with-claude-md")
        self.assertNotIn("up to date", err)
        for flags in ([], ["--write"], ["--write", "--with-claude-md"]):
            with self.subTest(flags=flags):
                status, diff, err = self.export(*flags)
                self.assertEqual((status, diff), (0, ""))
                self.assertIn("up to date: AGENTS.md already holds what this export writes", err)
                self.assertNotIn("dry run", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_export_with_a_pending_change_does_not_say_up_to_date(self):
        self.export("--write")
        status, diff, err = self.export()  # AGENTS.md is current, CLAUDE.md still lacks its import
        self.assertEqual(status, 0)
        self.assertIn("+++ b/CLAUDE.md", diff)
        self.assertNotIn("up to date", err)
        self.put_ledger(make_ledger(rule(), instructed("py-flow-001"), instructed("py-flow-002", "Name tests after the behaviour.")))
        _, diff, err = self.export()
        self.assertIn("py-flow-002", diff)
        self.assertNotIn("up to date", err)

    def test_write_flag_is_needed_and_with_claude_md_alone_is_a_usage_error(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            export.main(["--repo", str(self.root), "--with-claude-md"])


class HumanTextIsUntouched(ExportCase):
    def test_bytes_outside_the_block_survive_every_re_export(self):
        before = "# Team notes\r\né tabs\tand trailing spaces  \r\n\r\n".encode()
        after = "\r\n## Later section\r\nno final newline".encode()
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        (self.root / "AGENTS.md").write_bytes(before.rstrip(b"\r\n"))
        self.export("--write")
        appended = self.read("AGENTS.md")
        self.assertTrue(appended.startswith(before.rstrip(b"\r\n")))
        start, stop = appended.index(BEGIN.encode()), appended.index(END.encode()) + len(END)
        (self.root / "AGENTS.md").write_bytes(appended[:start] + appended[start:stop] + after)
        self.put_ledger(make_ledger(instructed("py-flow-001"), instructed("py-flow-002", "Keep modules small.")))
        self.assertEqual(self.export("--write")[0], 0)
        result = self.read("AGENTS.md")
        self.assertTrue(result.startswith(appended[:start]))
        self.assertTrue(result.endswith(after))
        self.assertIn(b"py-flow-002", result)
        self.assertNotIn(b"\n", result.replace(b"\r\n", b""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_appended_block_is_set_off_from_the_text_above_it_by_exactly_one_blank_line(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        for newline in ("\n", "\r\n"):
            # What a reader sees: the human's last line, one empty line, then the block's opening marker.
            for ending in ("", newline, newline * 2):
                original = f"# Team notes{newline}keep this line" + ending
                with self.subTest(newline=repr(newline), ending=repr(ending)):
                    (self.root / "AGENTS.md").write_bytes(original.encode())
                    self.assertEqual(self.export("--write")[0], 0)
                    written = self.read("AGENTS.md").decode()
                    self.assertTrue(
                        written.startswith(f"# Team notes{newline}keep this line{newline}{newline}{BEGIN}{newline}"),
                        repr(written[:80]))

    def test_a_block_with_nothing_left_to_export_is_emptied_not_removed(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        (self.root / "AGENTS.md").write_text("keep me\n")
        self.export("--write")
        self.put_ledger(make_ledger())
        self.export("--write")
        text = self.read("AGENTS.md").decode()
        self.assertTrue(text.startswith("keep me\n"))
        self.assertNotIn("py-flow-001", text)
        self.assertIn(BEGIN, text)


class Refusals(ExportCase):
    def assertRefused(self, fragment, *args):
        status, diff, err = self.export("--write", *args)
        self.assertEqual(status, 1)
        self.assertEqual(diff, "")
        self.assertIn("refused", err)
        self.assertIn(fragment, err)
        self.assertFalse(self.exists("AGENTS.md"))
        self.assertFalse(self.exists("CLAUDE.md"))

    def test_over_the_prose_budget(self):
        data = make_ledger(instructed("py-flow-001"), instructed("py-flow-002", "Keep modules small."))
        data["budget"]["instructed_max"] = 1
        self.put_ledger(data)
        self.assertRefused("over the prose budget: 2 accepted instructed rules")

    def test_at_the_budget_is_allowed(self):
        data = make_ledger(instructed("py-flow-001"), instructed("py-flow-002", "Keep modules small."))
        data["budget"]["instructed_max"] = 2
        self.put_ledger(data)
        self.assertEqual(self.export("--write")[0], 0)

    def test_instruction_naming_a_missing_file(self):
        self.put_ledger(make_ledger(instructed("py-sql-001", "Run queries only through `src/missing.py` helpers.")))
        self.assertRefused("py-sql-001: instruction names `src/missing.py`, which does not exist")

    def test_instruction_naming_an_existing_file_is_exported(self):
        self.put_ledger(make_ledger(instructed("py-sql-001", "Run queries only through `src/db.py` helpers.")))
        self.assertEqual(self.export("--write")[0], 0)
        self.assertIn(b"`src/db.py`", self.read("AGENTS.md"))

    def test_tokens_that_are_not_paths_are_not_checked(self):
        text = "Use `make check`, `foo()`, `src/*.py`, `https://example.com/a.html`, `--flag`, plain/words.txt."
        self.assertEqual(export.named_paths(text), [])
        self.assertEqual(export.named_paths("See `README.md`, `src/` and `.github/ci.yml`."), ["README.md", "src/", ".github/ci.yml"])

    def test_paths_outside_the_repository_count_as_missing(self):
        self.assertFalse(export.exists_in_repo(self.root, "../outside.txt"))
        self.assertFalse(export.exists_in_repo(self.root, "/etc/hosts"))

    def test_skipped_rules_are_not_checked_for_files(self):
        data = make_ledger(instructed("py-sql-001", "See `nowhere/at-all.md`.") | {"status": "skipped", "counts": counts(accepted=1, skipped=1)})
        self.put_ledger(data)
        self.assertEqual(self.export("--write")[0], 0)

    def test_enforced_rules_need_a_check_command(self):
        data = make_ledger(rule())
        del data["export"]["check_command"]
        self.put_ledger(data)
        self.assertRefused("export.check_command")

    def test_marker_text_inside_an_instruction(self):
        self.put_ledger(make_ledger(instructed("py-flow-001", f"Never write {END} anywhere.")))
        self.assertRefused("block marker")

    def test_unbalanced_markers_in_agents_md(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        for broken in (f"{BEGIN}\n", f"{END}\n{BEGIN}\n", f"{BEGIN}\n{END}\n{BEGIN}\n{END}\n"):
            (self.root / "AGENTS.md").write_text(broken)
            status, _, err = self.export("--write")
            self.assertEqual(status, 1)
            self.assertIn("markers are not exactly one begin followed by one end", err)
            self.assertEqual(self.read("AGENTS.md"), broken.encode())

    def test_invalid_ledger_is_refused(self):
        self.put_ledger(make_ledger(rule()))
        broken = (self.root / ledger.DEFAULT_FILE).read_text().replace("evidence_grade: E3", "evidence_grade: E9")
        (self.root / ledger.DEFAULT_FILE).write_text(broken)
        status, _, err = self.export("--write")
        self.assertEqual(status, 1)
        self.assertIn("refused", err)

    def test_symlinked_agents_md_is_not_written(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        target = self.root / "elsewhere.md"
        target.write_text("original\n")
        (self.root / "AGENTS.md").symlink_to(target)
        status, _, err = self.export("--write")
        self.assertEqual(status, 1)
        self.assertIn("symlink", err)
        self.assertEqual(target.read_text(), "original\n")


class ClaudeImport(ExportCase):
    def setUp(self):
        super().setUp()
        self.put_ledger(make_ledger(instructed("py-flow-001")))

    def test_write_alone_leaves_claude_md_alone(self):
        status, diff, err = self.export("--write")
        self.assertEqual(status, 0)
        self.assertIn("+++ b/CLAUDE.md", diff)
        self.assertIn("--with-claude-md", err)
        self.assertFalse(self.exists("CLAUDE.md"))

    def test_creates_claude_md_that_imports_agents_md(self):
        self.export("--write", "--with-claude-md")
        self.assertEqual(self.read("CLAUDE.md"), b"@AGENTS.md\n")

    def test_appends_to_an_existing_claude_md_without_touching_it(self):
        (self.root / "CLAUDE.md").write_bytes(b"# Mine\r\nno final newline")
        self.export("--write", "--with-claude-md")
        self.assertEqual(self.read("CLAUDE.md"), b"# Mine\r\nno final newline\r\n@AGENTS.md\r\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_to_export_proposes_and_writes_no_import(self):
        self.put_ledger(make_ledger(rule(id="py-adv-001", tier="advisory", detection={"method": "llm-review"})))
        for existing in (None, "# Mine\n"):
            with self.subTest(existing=existing):
                if existing is not None:
                    (self.root / "CLAUDE.md").write_text(existing)
                status, diff, err = self.export("--write", "--with-claude-md")
                self.assertEqual((status, diff), (0, ""))
                self.assertIn("nothing to export", err)
                self.assertIn("no CLAUDE.md import proposed", err)
                self.assertFalse(self.exists("AGENTS.md"))
                self.assertEqual(self.exists("CLAUDE.md"), existing is not None)
                if existing is not None:
                    self.assertEqual(self.read("CLAUDE.md"), existing.encode())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_agents_md_block_that_is_emptied_still_gets_its_import(self):
        self.export("--write")
        self.put_ledger(make_ledger(rule(id="py-adv-001", tier="advisory", detection={"method": "llm-review"})))
        status, diff, _ = self.export("--write", "--with-claude-md")
        self.assertEqual(status, 0)
        self.assertIn("+++ b/CLAUDE.md", diff)
        self.assertEqual(self.read("CLAUDE.md"), b"@AGENTS.md\n")

    def test_an_existing_import_is_left_as_is(self):
        for existing in ("@AGENTS.md\n", "# Mine\n\n@./AGENTS.md  \nmore\n"):
            (self.root / "CLAUDE.md").write_text(existing)
            status, diff, _ = self.export("--write", "--with-claude-md")
            self.assertNotIn("CLAUDE.md", diff)
            self.assertEqual(self.read("CLAUDE.md"), existing.encode())


class ScratchFiles(ExportCase):
    """The export writes through a scratch file; it must never be one the user already has."""

    def setUp(self):
        super().setUp()
        self.put_ledger(make_ledger(instructed("py-flow-001")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_users_own_tmp_files_survive_a_write(self):
        for name in ("AGENTS.md.tmp", "CLAUDE.md.tmp"):
            (self.root / name).write_text(f"mine: {name}\n")
        status, _, _ = self.export("--write", "--with-claude-md")
        self.assertEqual(status, 0)
        for name in ("AGENTS.md.tmp", "CLAUDE.md.tmp"):
            self.assertEqual(self.read(name), f"mine: {name}\n".encode())
        self.assertEqual(self.read("CLAUDE.md"), b"@AGENTS.md\n")
        self.assertEqual(sorted(p.name for p in self.root.iterdir() if p.is_file()),
                         ["AGENTS.md", "AGENTS.md.tmp", "CLAUDE.md", "CLAUDE.md.tmp"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_users_own_ledger_tmp_file_survives_a_write(self):
        mine = self.root / ledger.DEFAULT_FILE.parent / "rules.yaml.tmp"
        mine.write_text("mine\n")
        self.put_ledger(make_ledger(instructed("py-flow-001"), instructed("py-flow-002")))
        self.assertEqual(mine.read_text(), "mine\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_write_keeps_the_mode_of_an_existing_file(self):
        (self.root / "AGENTS.md").write_text("human line\n")
        (self.root / "CLAUDE.md").write_text("# Mine\n")
        (self.root / "AGENTS.md").chmod(0o600)
        (self.root / "CLAUDE.md").chmod(0o640)
        self.export("--write", "--with-claude-md")
        self.assertEqual((self.root / "AGENTS.md").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.root / "CLAUDE.md").stat().st_mode & 0o777, 0o640)
        self.assertTrue(self.read("AGENTS.md").startswith(b"human line\n"))


if __name__ == "__main__":
    unittest.main()
