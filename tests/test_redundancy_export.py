"""The export names a rule the repository already enforces and runs, and still exports it.

The user may keep the line, so nothing is blocked or dropped; the dry run diff is the same as before, and the note
goes where notes already go, on standard error. A rule whose outcome is anything else gets no note. Everything runs as
a command on a real repository folder and a real ledger, with ruff's own settings as the oracle for the setup.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import unittest

import toolskip
from exportcli import CliCase
from redundancycli import NOT_RUFF, PYPROJECT, WORKFLOW, ruff_enabled
from samples import ledger, rule

ON_PATH = toolskip.skip_unless_on_path("ruff")
BARE = "Never use a bare except; name the exceptions you can handle."
SWALLOW = "Never leave an except block empty; handle, re-raise, or log the error."
NOTE_PREFIX = "note: redundancy: "


def bare_except(**overrides) -> dict:
    fields = dict(id="py-err-001", tier="instructed", instruction=BARE,
                  detection={"method": "ruff", "ref": "E722", "baseline": 1, "last_count": 1})
    fields.update(overrides)
    return rule(**fields)


def proposed() -> dict:
    return {k: v for k, v in bare_except(status="proposed").items() if k not in ("decision", "counts")}


def deferred() -> dict:
    return bare_except(status="deferred", decision={"date": "2026-11-08", "revisit_after": "2027-01-15"},
                       history=[{"date": "2026-11-08", "summary": "added as accepted"},
                                {"date": "2026-11-08", "summary": "status accepted -> deferred"}],
                       counts={"accepted": 1, "skipped": 0, "deferred": 1, "deviations": 0})


def notes(done) -> list:
    return [line for line in done.stderr.decode("utf-8").splitlines() if line.startswith(NOTE_PREFIX)]


@ON_PATH
class ExportNotes(CliCase):
    def setup_repo(self, pyproject=PYPROJECT, workflow=WORKFLOW):
        if pyproject is not None:
            (self.root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
        if workflow is not None:
            (self.root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
            (self.root / ".github" / "workflows" / "ci.yml").write_text(workflow, encoding="utf-8")

    def test_a_rule_selected_by_the_configuration_and_run_by_ci_is_listed_with_a_note_and_still_exported(self):
        self.setup_repo()
        self.put_ledger(ledger(bare_except()))
        self.assertIn("E722", ruff_enabled(self.root))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"+- {BARE} (py-err-001)", done.stdout.decode("utf-8"))  # the line is in the diff exactly as before
        found = notes(done)
        self.assertEqual(len(found), 1, done.stderr)
        self.assertEqual(found[0], NOTE_PREFIX + "py-err-001: your ruff configuration selects E722 (pyproject.toml:2) and your "
                         "automation names a ruff check (.github/workflows/ci.yml:8); its exported line may add text without adding "
                         "enforcement. It is exported as you asked.")

    def test_the_user_may_still_write_it_and_the_line_is_in_agents_md(self):
        self.setup_repo()
        self.put_ledger(ledger(bare_except()))
        done = self.export("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"- {BARE} (py-err-001)", self.read("AGENTS.md").decode("utf-8"))
        self.assertEqual(len(notes(done)), 1)

    def test_an_enforced_tier_rule_that_ruff_selects_and_ci_runs_is_noted_too(self):
        self.setup_repo(pyproject='[tool.ruff.lint]\nselect = ["S110"]\n')
        self.put_ledger(ledger(rule()))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(notes(done)), 1)
        self.assertIn("py-err-001", notes(done)[0])
        self.assertIn("selects S110", notes(done)[0])

    def test_the_same_setup_without_an_automation_file_gets_no_note(self):
        self.setup_repo(workflow=None)
        self.put_ledger(ledger(bare_except()))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(notes(done), [])
        self.assertIn(f"+- {BARE} (py-err-001)", done.stdout.decode("utf-8"))

    def test_a_repository_that_does_not_select_the_rule_gets_no_note(self):
        self.setup_repo(pyproject=f'[tool.ruff.lint]\nselect = ["{NOT_RUFF}"]\n')
        self.put_ledger(ledger(bare_except()))
        done = self.export()
        self.assertEqual((done.returncode, notes(done)), (0, []))

    def test_only_the_rule_that_is_enforced_and_run_is_named(self):
        self.setup_repo(pyproject='[tool.ruff.lint]\nselect = ["E722"]\n')
        other = rule(id="py-err-002", tier="instructed", instruction=SWALLOW,
                     detection={"method": "ruff", "ref": "S110", "baseline": 1, "last_count": 1})
        self.put_ledger(ledger(bare_except(), other))
        done = self.export()
        self.assertEqual(len(notes(done)), 1)
        self.assertIn("py-err-001", notes(done)[0])
        self.assertNotIn("py-err-002", done.stderr.decode("utf-8"))
        self.assertIn(f"+- {SWALLOW} (py-err-002)", done.stdout.decode("utf-8"))

    def test_a_rule_that_is_not_exported_gets_no_note(self):
        self.setup_repo()
        for name, held in (("advisory", bare_except(tier="advisory")), ("proposed", proposed()), ("deferred", deferred())):
            with self.subTest(name):
                # another rule is exported, so the export has a block to write and the screen is asked
                kept = rule(id="py-test-001", tier="instructed", instruction="Assert on results, not on mock calls.",
                            detection={"method": "ast-grep", "ref": "python/py-test-001/rule.yml"})
                self.put_ledger(ledger(held, kept))
                done = self.export()
                self.assertEqual((done.returncode, notes(done)), (0, []), done.stderr)
                self.assertIn("py-test-001", done.stdout.decode("utf-8"))

    def test_a_rule_a_tool_other_than_ruff_backs_gets_no_note_and_no_noise(self):
        self.setup_repo()
        other = rule(id="py-test-001", tier="instructed", instruction="Assert on results, not on mock calls.",
                     detection={"method": "ast-grep", "ref": "python/py-test-001/rule.yml"})
        self.put_ledger(ledger(other))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("redundancy", done.stderr.decode("utf-8"))

    def test_a_second_export_prints_no_diff_but_says_again_that_the_rule_is_enforced(self):
        self.setup_repo()
        self.put_ledger(ledger(bare_except()))
        self.export("--write", "--with-claude-md")
        done = self.export()
        self.assertEqual(done.stdout, b"")
        self.assertEqual(len(notes(done)), 1)

    def test_when_ruff_is_missing_the_export_goes_on_and_says_the_screen_did_not_run(self):
        self.setup_repo()
        self.put_ledger(ledger(bare_except()))
        empty = self.scratch / "empty"
        empty.mkdir()
        done = self.cli("export.py", "--repo", str(self.root), env={"PATH": str(empty)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"+- {BARE} (py-err-001)", done.stdout.decode("utf-8"))
        lines = [line for line in done.stderr.decode("utf-8").splitlines() if "redundancy" in line]
        self.assertEqual(len(lines), 1, done.stderr)
        self.assertTrue(lines[0].startswith("note: redundancy screen did not run"), lines[0])
        self.assertIn("ruff", lines[0])
        self.assertNotIn(NOTE_PREFIX + "py-err-001", lines[0])

    def test_a_repository_with_no_python_file_gets_no_redundancy_line_at_all(self):
        (self.root / "src" / "db.py").unlink()
        self.put_ledger(ledger(bare_except()))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("redundancy", done.stderr.decode("utf-8"))

    def test_a_corrupt_ruff_configuration_does_not_stop_the_export(self):
        self.setup_repo(pyproject='[tool.ruff.lint]\nselect = ["E722"\n')
        self.put_ledger(ledger(bare_except()))
        done = self.export()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"+- {BARE} (py-err-001)", done.stdout.decode("utf-8"))
        self.assertEqual(notes(done), [])
        self.assertIn("redundancy screen did not run", done.stderr.decode("utf-8"))

    def test_the_export_without_any_ruff_backed_rule_runs_no_ruff(self):
        marker = self.scratch / "ruff-ran"
        shim = self.scratch / "bin"
        shim.mkdir()
        (shim / "ruff").write_text(f"#!/bin/sh\necho ran >> {marker}\n", encoding="utf-8")
        (shim / "ruff").chmod(0o755)
        other = rule(id="py-test-001", tier="instructed", instruction="Assert on results, not on mock calls.",
                     detection={"method": "ast-grep", "ref": "python/py-test-001/rule.yml"})
        self.put_ledger(ledger(other))
        done = self.cli("export.py", "--repo", str(self.root), env={"PATH": f"{shim}:" + os.environ["PATH"]})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(marker.exists())

    def test_the_note_wording_claims_no_harm_and_no_measured_effect(self):
        self.setup_repo()
        self.put_ledger(ledger(bare_except()))
        text = notes(self.export())[0].lower()
        for word in ("harm", "hurt", "worse", "damag", "degrad", "bloat", "waste", "bad"):
            with self.subTest(word):
                self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
