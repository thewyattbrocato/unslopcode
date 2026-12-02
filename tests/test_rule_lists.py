"""keep_when and drop_when: every rule with a deterministic detector lists when a finding is kept and when it is dropped.

Each test runs a real command line (selfcheck, ledger, catalog) on a copy of this repository whose catalog the test
changed, or on a ledger it wrote, and asserts the exit status and the message. Where a test needs the rest of the
catalog to be well formed whatever the shipped entries hold, it first gives every detector-backed entry its own
placeholder lists, so the one defect it plants is the only thing selfcheck can object to.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL, TempTree  # puts the skill's scripts on sys.path
import miniyaml
import toolskip
from samples import ledger as make_ledger, rule

CATALOGS = ("python", "typescript", "llm-review")
DETECTOR_BACKED = ("python", "typescript")


def entries_of(data):
    return data["entries"] if isinstance(data, dict) else data


class CatalogCopy(TempTree):
    def setUp(self):
        super().setUp()
        self.originals = {name: self.catalog_path(name).read_text(encoding="utf-8") for name in CATALOGS}

    def reset(self):
        """Every catalog file as the copy first had it, so each case of a test starts from the same catalog."""
        for name, text in self.originals.items():
            self.catalog_path(name).write_text(text, encoding="utf-8")

    def catalog_path(self, name):
        return self.skill / "assets" / "catalog" / f"{name}.yaml"

    def edit(self, name, change):
        data = miniyaml.loads(self.catalog_path(name).read_text(encoding="utf-8"))
        change(entries_of(data))
        self.catalog_path(name).write_text(miniyaml.dumps(data), encoding="utf-8")

    def give_every_detector_rule_lists(self):
        def add(entries):
            for entry in entries:
                entry.setdefault("keep_when", [f"Keep {entry['id']} when the site is real code that runs."])
                entry.setdefault("drop_when", [f"Drop {entry['id']} when the site is text, not code."])
        for name in DETECTOR_BACKED:
            self.edit(name, add)

    def plant(self, name, rule_id, change):
        def apply(entries):
            change(next(entry for entry in entries if entry["id"] == rule_id))
        self.edit(name, apply)

    def selfcheck(self):
        return self.run_script("selfcheck.py")


class SelfcheckRefusesAMissingList(CatalogCopy):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ruff_rule_without_keep_when_is_refused_by_name(self):
        self.give_every_detector_rule_lists()
        self.plant("python", "py-dead-001", lambda entry: entry.pop("keep_when"))
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        named = [line for line in done.stderr.splitlines() if "keep_when" in line]
        self.assertEqual(len(named), 1, done.stderr)
        self.assertIn("py-dead-001", named[0])
        self.assertNotIn("drop_when", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_whose_findings_are_never_dropped_needs_no_drop_when(self):
        self.give_every_detector_rule_lists()
        self.plant("typescript", "ts-dbg-001", lambda entry: entry.pop("drop_when"))
        done = self.selfcheck()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_knip_rule_without_either_list_is_refused_for_keep_when_only(self):
        self.give_every_detector_rule_lists()
        self.plant("typescript", "ts-dep-001", lambda entry: (entry.pop("keep_when"), entry.pop("drop_when")))
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(sum("ts-dep-001" in line and "keep_when" in line for line in done.stderr.splitlines()), 1, done.stderr)
        self.assertNotIn("drop_when", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_list_a_blank_statement_and_a_statement_in_both_lists_are_refused(self):
        cases = {
            "empty keep_when": lambda entry: entry.update(keep_when=[]),
            "blank drop_when statement": lambda entry: entry.update(drop_when=["   "]),
            "empty drop_when": lambda entry: entry.update(drop_when=[]),
            "one statement in both lists": lambda entry: entry.update(drop_when=list(entry["keep_when"])),
            "keep_when is text, not a list": lambda entry: entry.update(keep_when="Keep it when it runs."),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.reset()
                self.give_every_detector_rule_lists()
                self.plant("python", "py-err-001", change)
                done = self.selfcheck()
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertTrue(any("py-err-001" in line for line in done.stderr.splitlines()), done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_with_no_detector_needs_no_lists(self):
        self.give_every_detector_rule_lists()
        done = self.selfcheck()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        model_judged = entries_of(miniyaml.loads(self.catalog_path("llm-review").read_text(encoding="utf-8")))
        self.assertTrue(model_judged)
        self.assertTrue(all("keep_when" not in entry and "drop_when" not in entry for entry in model_judged))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_catalog_as_shipped_passes_selfcheck_so_every_detector_rule_has_keep_when(self):
        done = self.selfcheck()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class LedgerAcceptsTheLists(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def ledger_command(self, ledger, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "ledger.py"), "--file", str(ledger), *args],
                              capture_output=True, text=True)

    def write(self, **fields):
        path = self.dir / "rules.yaml"
        path.write_text(miniyaml.dumps(make_ledger(rule(**fields))), encoding="utf-8")
        return path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_with_both_lists_validates(self):
        path = self.write(keep_when=["The handler swallows the error."], drop_when=["The handler re-raises."])
        done = self.ledger_command(path, "validate")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_list_or_a_list_holding_a_number_is_refused(self):
        for label, fields in (("empty", {"keep_when": []}), ("number", {"drop_when": [3]})):
            with self.subTest(label):
                done = self.ledger_command(self.write(**fields), "validate")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("_when", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_added_from_the_catalog_carries_the_entrys_lists_into_the_ledger(self):
        catalog = SKILL / "assets" / "catalog" / "python.yaml"
        entry = next(item for item in entries_of(miniyaml.loads(catalog.read_text(encoding="utf-8"))) if item["id"] == "py-err-001")
        target = self.dir / "new" / "rules.yaml"
        done = self.ledger_command(target, "set", "py-err-001", "accepted", "--from-catalog", str(catalog), "--tier", "enforced",
                                   "--baseline", "0", "--date", "2026-11-20", "--note", "ok")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        written = miniyaml.loads(target.read_text(encoding="utf-8"))["rules"][0]
        self.assertEqual((written["keep_when"], written.get("drop_when")), (entry["keep_when"], entry.get("drop_when")))


class CatalogVerifyAcceptsTheLists(CatalogCopy):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @toolskip.skip_unless_on_path("ruff")
    def test_a_python_catalog_whose_entries_carry_lists_still_verifies(self):
        self.give_every_detector_rule_lists()
        done = self.run_script("catalog.py", "verify", "python")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("fail", done.stdout)


if __name__ == "__main__":
    unittest.main()
