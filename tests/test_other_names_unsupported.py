"""A ledger folder, a format id or a managed block that carries some other tool name is an ordinary file.

Nothing was ever released under an earlier name, so the skill finds, reads, migrates, refuses or rewrites only what
carries its own name. Each test plants the file under a stand-in name in a temporary repository and runs the real
script or function; the oracle is the file system (hashes and the list of files) and the command's own output.

NAMES are the stand-ins. A run of this module against a checkout that still had the old fallback, with NAMES set to
the names that fallback knew, is how the removal was shown to need these tests.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SKILL
import _config
import inventory
import ledger
import miniyaml
import samples
from samples import ledger as make_ledger, rule

NAMES = ("oldtool", "olderkit")
LEDGER = SKILL / "scripts" / "ledger.py"
EXPORT = SKILL / "scripts" / "export.py"
BEGIN, END = _config.BLOCK_BEGIN, _config.BLOCK_END


def snapshot(root):
    """{relative path: sha256 of the bytes} for every file under root."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(Path(root).rglob("*")) if path.is_file()
    }


def run(script, *argv, cwd):
    return subprocess.run([sys.executable, "-B", str(script), *argv], capture_output=True, text=True, cwd=cwd)


FIELDS = {k: v for k, v in rule().items() if k not in ("id", "version", "decision", "history", "status", "counts")}


def instructed_rule():
    return rule(
        id="py-flow-001", tier="instructed", detection={"method": "script"},
        instruction="Prefer early returns over nested conditionals.",
    )


class Repo(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def plant(self, name, *rules, version=ledger.CURRENT_VERSION, own_format=False):
        """A ledger in `.<name>/rules.yaml`: rules@2 layout, or the current one. Its format id carries `name`,
        unless `own_format`, which keeps the current one (a valid ledger at an unusual path)."""
        data = make_ledger(*rules)
        if version <= 2:
            samples.downgrade_to_v2(data)
        if not own_format or version <= 2:
            data["format"] = f"{name}/rules@{version}"
        path = self.root / f".{name}" / "rules.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ledger.dumps(data), encoding="utf-8")
        return path

    def forget(self, path):
        path.unlink()
        path.parent.rmdir()


class AHiddenFolderUnderAnotherNameIsNotALedger(Repo):
    def test_no_read_or_migrate_command_finds_it_and_none_says_a_word_about_it(self):
        for name in NAMES:
            for version in (2, ledger.CURRENT_VERSION):
                old = self.plant(name, rule(), version=version)
                before = snapshot(self.root)
                for argv in (["validate"], ["get"], ["get", "py-err-001"], ["migrate"], ["migrate", "--dry-run"]):
                    with self.subTest(name=name, version=version, command=argv):
                        result = run(LEDGER, *argv, cwd=self.root)
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertEqual(result.stdout, "")
                        self.assertIn("no such file", result.stderr)
                        self.assertNotIn("notice:", result.stderr)
                        self.assertNotIn(name, result.stderr.replace(str(self.root), ""))
                        self.assertEqual(snapshot(self.root), before)
                self.forget(old)

    def test_export_does_not_find_it_either_for_a_dry_run_or_a_write(self):
        for name in NAMES:
            old = self.plant(name, instructed_rule(), version=ledger.CURRENT_VERSION)
            before = snapshot(self.root)
            for flags in ([], ["--write"]):
                with self.subTest(name=name, flags=flags):
                    result = run(EXPORT, "--repo", str(self.root), *flags, cwd=self.root)
                    self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("no such file", result.stderr)
                    self.assertNotIn("notice:", result.stderr)
                    self.assertEqual(snapshot(self.root), before)
            self.forget(old)

    def test_set_starts_a_new_ledger_at_the_standard_path_and_leaves_the_old_folder_untouched(self):
        for name in NAMES:
            old = self.plant(name, rule())
            kept = old.read_bytes()
            fields = self.root / "rule.yaml"
            fields.write_text(miniyaml.dumps(FIELDS), encoding="utf-8")
            created = self.root / ledger.DEFAULT_FILE
            with self.subTest(name=name):
                result = run(LEDGER, "set", "py-err-001", "accepted", "--rule", str(fields), "--date", "2026-11-08", cwd=self.root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("notice:", result.stderr)
                self.assertEqual([r["id"] for r in ledger.load_valid(created)["rules"]], ["py-err-001"])
                self.assertEqual(old.read_bytes(), kept)
            created.unlink()
            created.parent.rmdir()
            fields.unlink()
            self.forget(old)

    def test_an_explicit_path_inside_such_a_folder_is_an_ordinary_path(self):
        for name in NAMES:
            old = self.plant(name, rule(), own_format=True)
            fields = self.root / "rule.yaml"
            fields.write_text(miniyaml.dumps(FIELDS), encoding="utf-8")
            with self.subTest(name=name):
                result = run(LEDGER, "--file", str(old), "set", "py-err-002", "accepted", "--rule", str(fields),
                             "--date", "2026-11-08", cwd=self.root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("refusing", result.stderr)
                self.assertEqual([r["id"] for r in ledger.load_valid(old)["rules"]], ["py-err-001", "py-err-002"])
                self.assertFalse((self.root / ledger.DEFAULT_FILE).exists())
            fields.unlink()
            self.forget(old)


class AFormatIdUnderAnotherNameIsForeign(Repo):
    def test_a_ledger_at_the_standard_path_with_another_prefix_is_refused_and_never_rewritten(self):
        for name in NAMES:
            for version in (2, ledger.CURRENT_VERSION):
                data = make_ledger(rule())
                if version <= 2:
                    samples.downgrade_to_v2(data)
                data["format"] = f"{name}/rules@{version}"
                path = self.root / ledger.DEFAULT_FILE
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(ledger.dumps(data), encoding="utf-8")
                before = snapshot(self.root)
                for argv in (["validate"], ["migrate"], ["migrate", "--dry-run"], ["set", "py-err-001", "skipped", "--note", "n"]):
                    with self.subTest(name=name, version=version, command=argv):
                        result = run(LEDGER, *argv, cwd=self.root)
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn(f"{name}/rules@{version}", result.stderr)
                        self.assertEqual(snapshot(self.root), before)
                self.forget(path)


class ABlockUnderAnotherNameIsPlainText(Repo):
    def setUp(self):
        super().setUp()
        (self.root / "src").mkdir()
        (self.root / "src" / "db.py").write_text("x = 1\n")
        ledger.save(self.root / ledger.DEFAULT_FILE, make_ledger(rule(), instructed_rule()))

    def test_export_leaves_it_alone_and_adds_its_own_block_after_it(self):
        for name in NAMES:
            begin, end = f"<!-- {name}:begin -->", f"<!-- {name}:end -->"
            foreign = f"# Team notes\n\n{begin}\nsome other tool's lines\n{end}\n\ntrailing text\n"
            (self.root / "AGENTS.md").write_text(foreign, encoding="utf-8")
            with self.subTest(name=name):
                result = run(EXPORT, "--repo", str(self.root), "--write", cwd=self.root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("notice:", result.stderr)
                text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
                self.assertTrue(text.startswith(foreign), text)
                self.assertEqual((text.count(begin), text.count(end)), (1, 1))
                self.assertEqual((text.count(BEGIN), text.count(END)), (1, 1))
                again = run(EXPORT, "--repo", str(self.root), "--write", cwd=self.root)
                self.assertEqual(again.returncode, 0, again.stderr)
                self.assertEqual((self.root / "AGENTS.md").read_text(encoding="utf-8"), text)

    def test_a_current_block_beside_a_foreign_one_is_replaced_and_the_foreign_one_stays(self):
        for name in NAMES:
            begin, end = f"<!-- {name}:begin -->", f"<!-- {name}:end -->"
            before = f"{begin}\nother\n{end}\n\n{BEGIN}\nstale header\n{END}\n"
            (self.root / "AGENTS.md").write_text(before, encoding="utf-8")
            with self.subTest(name=name):
                result = run(EXPORT, "--repo", str(self.root), "--write", cwd=self.root)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                text = (self.root / "AGENTS.md").read_text(encoding="utf-8")
                self.assertTrue(text.startswith(f"{begin}\nother\n{end}\n\n{BEGIN}\n"), text)
                self.assertNotIn("stale header", text)
                self.assertIn("py-flow-001", text)


class InventoryTreatsAHiddenFolderUnderAnotherNameLikeAnyOtherFolder(RepoCase):
    def test_only_the_standard_ledger_is_scanned_as_an_instruction_file(self):
        hidden = "x: 1\u200b\n"
        files = {f".{name}/rules.yaml": hidden for name in NAMES}
        files[f"{_config.LEDGER_DIR}/rules.yaml"] = hidden
        items = inventory.collect(self.repo(files))["hidden_unicode"]["items"]
        self.assertEqual([entry["file"] for entry in items], [f"{_config.LEDGER_DIR}/rules.yaml"])


if __name__ == "__main__":
    unittest.main()
