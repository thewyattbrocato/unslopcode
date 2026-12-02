"""Where the counts file may be written: only a new file or one this command wrote, only inside the repository.

Every test plants a real repository (with a ledger, AGENTS.md, a git folder with a hook, links) and runs the command.
The oracle for a refusal is a hash of every file and link under the scratch folder before and after, written here:
exit status 1, a `refused:` line and no byte changed anywhere. The oracle for a write is the parsed file.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import auditrun
import ledger
from exportcli import CliCase, instructed
from helpers import SKILL
from samples import counts, ledger as make_ledger

DEFAULT_OUT = f"{_config.LEDGER_DIR}/counts.json"
LEDGER = str(ledger.DEFAULT_FILE)
HOOK = "#!/bin/sh\necho hook\n"


def snapshot(folder: Path) -> dict:
    """Relative path -> what is there: a file's hash and mode, a link's target, or `dir`, for everything under folder."""
    found = {}
    for base, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = Path(base) / name
            key = str(path.relative_to(folder))
            if path.is_symlink():
                found[key] = ("link", os.readlink(path))
            elif path.is_dir():
                found[key] = ("dir",)
            elif not path.is_file():
                found[key] = ("special", path.stat().st_mode)
            else:
                found[key] = ("file", hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode)
    return found


class OutCase(CliCase):
    def setUp(self):
        super().setUp()
        self.put_ledger(make_ledger(instructed("py-flow-001", counts=counts(accepted=1))))
        (self.root / "AGENTS.md").write_text("# Notes\nkeep this\n")
        (self.root / "CLAUDE.md").write_text("@AGENTS.md\n")
        (self.root / "notes.txt").write_text("my notes, not yours\n")
        git = lambda *args: subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)
        git("init", "-q")
        hook = self.root / ".git" / "hooks" / "pre-commit"
        hook.write_text(HOOK)
        hook.chmod(0o755)

    def counts(self, *args, cwd=None, day="2026-11-19"):
        return self.cli("export_counts.py", "--repo", str(self.root), "--date", day, *args, cwd=cwd or self.root)

    def assert_refused_and_nothing_changed(self, done, *words):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        text = done.stderr.decode()
        self.assertIn("refused:", text)
        for word in words:
            self.assertIn(word, text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(snapshot(self.scratch), self.before)

    def refuse(self, *args, words=(), cwd=None):
        self.before = snapshot(self.scratch)
        self.assert_refused_and_nothing_changed(self.counts("--write", *args, cwd=cwd), *words)

    def written(self, path):
        return json.loads(Path(path).read_text())


class AnExistingFile(OutCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_is_kept_unless_the_user_passes_overwrite(self):
        self.refuse("--out", str(self.root / "notes.txt"), words=("already exists", "--overwrite"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_that_is_not_a_counts_file_is_kept_even_with_overwrite(self):
        for content in ("my notes, not yours\n", "", "{}", '{"counts_format": 1}\n', "[1, 2]", "\xff\xfe not text"):
            with self.subTest(content=content):
                (self.root / "notes.txt").write_bytes(content.encode("latin-1", "replace"))
                self.refuse("--out", str(self.root / "notes.txt"), "--overwrite", words=("not written by this command",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_that_looks_like_a_counts_file_but_has_another_key_is_kept(self):
        first = self.counts("--write")
        self.assertEqual(first.returncode, 0, first.stderr)
        path = self.root / DEFAULT_OUT
        data = json.loads(path.read_text())
        path.write_text(json.dumps(data | {"note": "my own"}, indent=2, sort_keys=True) + "\n")
        self.refuse("--overwrite", words=("not written by this command",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_that_this_command_wrote_is_replaced_only_with_overwrite(self):
        self.assertEqual(self.counts("--write", day="2026-11-18").returncode, 0)
        self.assertEqual(self.written(self.root / DEFAULT_OUT)["exported"], "2026-11-18")
        self.refuse(words=("already exists", "--overwrite"))
        self.assertEqual(self.written(self.root / DEFAULT_OUT)["exported"], "2026-11-18")
        again = self.counts("--write", "--overwrite")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.written(self.root / DEFAULT_OUT)["exported"], "2026-11-19")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_new_file_needs_no_flag_and_overwrite_on_a_new_file_is_harmless(self):
        done = self.counts("--write", "--out", str(self.root / "shared.json"), "--overwrite")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.written(self.root / "shared.json")["exported"], "2026-11-19")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_folder_is_refused_with_or_without_overwrite(self):
        (self.root / "adir").mkdir()
        self.refuse("--out", str(self.root / "adir"), words=("is a folder, not a file",))
        self.refuse("--out", str(self.root / "adir"), "--overwrite", words=("is a folder, not a file",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_that_is_not_a_regular_file_is_refused(self):
        os.mkfifo(self.root / "pipe.json")
        self.refuse("--out", str(self.root / "pipe.json"), "--overwrite", words=("not a regular file",))


class FilesTheSkillReads(OutCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_is_never_written_over(self):
        before = (self.root / LEDGER).read_bytes()
        for out in (LEDGER, f"{_config.LEDGER_DIR}/../{LEDGER}", f"./{LEDGER}"):
            for extra in ((), ("--overwrite",)):
                with self.subTest(out=out, extra=extra):
                    self.refuse("--out", str(self.root / out), *extra, words=("over the rules ledger",))
        self.assertEqual((self.root / LEDGER).read_bytes(), before)
        self.assertEqual(self.cli("ledger.py", "--file", str(self.root / LEDGER), "validate").returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_that_file_names_is_never_written_over_and_neither_is_the_default_path(self):
        elsewhere = self.root / "tools" / "rules.yaml"
        elsewhere.parent.mkdir()
        elsewhere.write_bytes((self.root / LEDGER).read_bytes())
        (self.root / LEDGER).unlink()
        for out in (elsewhere, self.root / LEDGER):
            with self.subTest(out=out):
                self.refuse("--file", str(elsewhere), "--out", str(out), words=("over the rules ledger",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_agents_md_and_claude_md_are_never_written_over_or_created(self):
        (self.root / "docs").mkdir()
        for out in ("AGENTS.md", "CLAUDE.md", "docs/AGENTS.md", "docs/CLAUDE.md", "agents.md"):
            for extra in ((), ("--overwrite",)):
                with self.subTest(out=out, extra=extra):
                    self.refuse("--out", str(self.root / out), *extra, words=("AGENTS.md or CLAUDE.md",))
        self.assertFalse((self.root / "docs" / "AGENTS.md").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_under_the_git_folder_is_written_over_or_created(self):
        hook = self.root / ".git" / "hooks" / "pre-commit"
        for out in (".git/hooks/pre-commit", ".git/config", ".git/hooks/post-commit", ".git/new.json", ".git/hooks/../hooks/pre-commit"):
            for extra in ((), ("--overwrite",)):
                with self.subTest(out=out, extra=extra):
                    self.refuse("--out", str(self.root / out), *extra, words=("refusing to write inside .git",))
        self.assertEqual(hook.read_text(), HOOK)
        self.assertTrue(os.access(hook, os.X_OK))
        self.assertFalse((self.root / ".git" / "hooks" / "post-commit").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_in_the_skills_own_folder_is_never_written_over_or_created(self):
        """The skill sits inside the repository here (a copy of it), run from there."""
        copy = self.root / "vendor" / "skill-copy"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        script = copy / "scripts" / "export_counts.py"
        for name in ("SKILL.md", "scripts/export_counts.py", "assets/catalog/python.yaml", "assets/new-file.json"):
            for extra in ((), ("--overwrite",)):
                with self.subTest(name=name, extra=extra):
                    self.before = snapshot(self.scratch)
                    done = subprocess.run(
                        [sys.executable, "-B", str(script), "--repo", str(self.root), "--date", "2026-11-19", "--write", "--out", str(copy / name), *extra],
                        capture_output=True, cwd=self.root,
                    )
                    self.assert_refused_and_nothing_changed(done, "skill's own folder")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_file_a_demote_writes_is_never_written_over(self):
        skill = self.root / _config.DEFAULT_SKILLS_DIR / _config.DEMOTED_SKILL / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text(f"{_config.SKILL_MARKER}\n# Rules moved out of AGENTS.md\n")
        self.refuse("--out", str(skill), "--overwrite", words=("skill file that demote.py writes",))


class OutsideTheRepository(OutCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_outside_the_repository_is_refused_new_or_existing(self):
        (self.scratch / "other").mkdir()
        (self.scratch / "existing.json").write_text("{}")
        for out in (self.scratch / "other" / "counts.json", self.scratch / "existing.json", self.scratch / "new.json", Path("/tmp/never-written-counts.json")):
            for extra in ((), ("--overwrite",)):
                with self.subTest(out=str(out), extra=extra):
                    self.refuse("--out", str(out), *extra, words=("outside the repository",))
        self.assertFalse(Path("/tmp/never-written-counts.json").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_relative_path_is_taken_from_the_current_folder_and_must_land_inside_the_repository(self):
        (self.root / "docs").mkdir()
        done = self.counts("--write", "--out", "docs/counts.json", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.written(self.root / "docs" / "counts.json")["exported"], "2026-11-19")
        self.refuse("--out", "../counts.json", cwd=self.root, words=("outside the repository",))
        self.refuse("--out", "shared.json", cwd=self.scratch, words=("outside the repository",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_dot_dot_that_climbs_out_and_back_in_is_judged_by_where_it_lands(self):
        done = self.counts("--write", "--out", str(self.root / "src" / ".." / "inside.json"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.root / "inside.json").exists())
        self.refuse("--out", str(self.root / "src" / ".." / ".." / "escaped.json"), words=("outside the repository",))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repository_reached_through_a_link_is_not_refused_for_that(self):
        link = self.scratch / "link-to-repo"
        link.symlink_to(self.root)
        done = self.cli("export_counts.py", "--repo", str(link), "--date", "2026-11-19", "--write", cwd=self.scratch)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.written(self.root / DEFAULT_OUT)["exported"], "2026-11-19")
        other = self.cli("export_counts.py", "--repo", str(link), "--date", "2026-11-19", "--write", "--overwrite", "--out", str(link / "via-link.json"), cwd=self.scratch)
        self.assertEqual(other.returncode, 0, other.stderr)
        self.assertTrue((self.root / "via-link.json").exists())


class LinksAndFolders(OutCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_as_the_file_even_a_dangling_one_is_refused(self):
        (self.root / "real.txt").write_text("keep me")
        (self.root / "link.json").symlink_to(self.root / "real.txt")
        (self.root / "dangling.json").symlink_to(self.scratch / "nowhere.json")
        for name in ("link.json", "dangling.json"):
            for extra in ((), ("--overwrite",)):
                with self.subTest(name=name, extra=extra):
                    self.refuse("--out", str(self.root / name), *extra, words=("is a symlink; refusing to write through a symlink",))
        self.assertFalse((self.scratch / "nowhere.json").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_anywhere_in_the_parent_chain_inside_the_repository_is_refused(self):
        (self.root / "real").mkdir()
        (self.root / "real" / "deeper").mkdir()
        (self.scratch / "outside-folder").mkdir()
        (self.root / "to-real").symlink_to(self.root / "real")
        (self.root / "to-outside").symlink_to(self.scratch / "outside-folder")
        (self.root / "real" / "deeper" / "x").mkdir()
        for out in ("to-real/counts.json", "to-outside/counts.json", "to-real/deeper/counts.json", "real/to-up/counts.json"):
            if out.startswith("real/to-up"):
                (self.root / "real" / "to-up").symlink_to(self.root)
            with self.subTest(out=out):
                self.refuse("--out", str(self.root / out), words=("is a symlink; refusing to write through a symlink",))
        self.assertEqual(list((self.scratch / "outside-folder").iterdir()), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_folder_that_is_a_link_to_a_folder_outside_is_refused_for_the_default_path(self):
        outside = self.scratch / "outside-ledger"
        outside.mkdir()
        (self.root / LEDGER).rename(outside / "rules.yaml")
        (self.root / _config.LEDGER_DIR).rmdir()
        (self.root / _config.LEDGER_DIR).symlink_to(outside)
        self.refuse("--file", str(outside / "rules.yaml"), words=("is a symlink; refusing to write through a symlink",))
        self.assertEqual([p.name for p in outside.iterdir()], ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_folder_is_not_made_for_out_but_the_default_ledger_folder_is(self):
        self.refuse("--out", str(self.root / "no-such-folder" / "counts.json"), words=("does not exist",))
        self.assertFalse((self.root / "no-such-folder").exists())
        moved = self.root / "tools" / "rules.yaml"
        moved.parent.mkdir()
        (self.root / LEDGER).rename(moved)
        (self.root / _config.LEDGER_DIR).rmdir()
        done = self.counts("--write", "--file", str(moved))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.written(self.root / DEFAULT_OUT)["exported"], "2026-11-19")


class HowItIsWritten(OutCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_by_a_temporary_file_in_the_same_folder_and_one_rename_never_by_opening_the_target(self):
        target = self.root / DEFAULT_OUT
        run = auditrun.run(SKILL / "scripts" / "export_counts.py", "--repo", str(self.root), "--date", "2026-11-19", "--write", cwd=self.root)
        self.assertEqual(run.process.returncode, 0, run.process.stderr)
        real = Path(os.path.realpath(target.parent)) / target.name
        renames = [args for event, args in run.events if event == "os.rename" and os.path.realpath(args[1]) == str(real)]
        self.assertEqual(len(renames), 1, [e for e in run.events if e[0] != "open"])
        self.assertEqual(Path(os.path.realpath(Path(renames[0][0]).parent)), real.parent)
        self.assertNotEqual(Path(renames[0][0]).name, target.name)
        opened = [args for event, args in run.events if event == "open" and isinstance(args[0], str) and os.path.realpath(args[0]) == str(real)]
        self.assertEqual(opened, [])
        self.assertEqual(sorted(p.name for p in target.parent.iterdir()), ["counts.json", "rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_write_that_fails_leaves_the_old_file_and_no_scratch_file(self):
        if os.geteuid() == 0:
            self.skipTest("a read-only folder does not stop root")
        self.assertEqual(self.counts("--write", day="2026-11-18").returncode, 0)
        folder = self.root / _config.LEDGER_DIR
        before = snapshot(self.scratch)
        folder.chmod(0o500)
        try:
            done = self.counts("--write", "--overwrite")
        finally:
            folder.chmod(0o700)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(b"refused:", done.stderr)
        self.assertNotIn(b"Traceback", done.stderr)
        after = snapshot(self.scratch)
        folder_entry = str(folder.relative_to(self.scratch))
        before.pop(folder_entry), after.pop(folder_entry)
        self.assertEqual(after, before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_dry_run_changes_nothing_and_the_help_says_the_rule(self):
        self.before = snapshot(self.scratch)
        done = self.counts("--out", str(self.root / "notes.txt"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(snapshot(self.scratch), self.before)
        text = " ".join(self.cli("export_counts.py", "--help").stdout.decode().split())
        self.assertIn("--overwrite", text)
        self.assertIn("inside the repository", text)


if __name__ == "__main__":
    unittest.main()
