"""Model-judged catalog entries (agent-written): llm-review.yaml.

These entries have no tool to run, and detect.py and catalog.py accept only
tool checks, so they live in their own file. Each one is a valid proposed
ledger rule, model-judged and therefore advisory. Nothing here can run an
entry's check on its example diffs, because a model is the only judge, so the
tests run what can be run: the ledger validator and `ledger.py set --from-catalog` on every entry.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL

import ledger
import miniyaml

CATALOG = SKILL / "assets" / "catalog"


def entries() -> list:
    return miniyaml.loads((CATALOG / "llm-review.yaml").read_text(encoding="utf-8"))


class ReviewCatalog(unittest.TestCase):
    def test_entries_are_valid_advisory_proposed_rules(self):
        rules = entries()
        self.assertEqual(ledger.validate({**ledger.empty_ledger(), "rules": rules}), [])
        self.assertEqual(len(rules), 9)
        for entry in rules:
            with self.subTest(entry["id"]):
                self.assertEqual((entry["status"], entry["origin"]), ("proposed", "built-in"))
                self.assertEqual((entry["detection"]["method"], entry["tier"]), ("llm-review", "advisory"))
                self.assertTrue(any("url" in source for source in entry["sources"]))
                self.assertEqual(entry["evidence_grade"] == "E5", "contested" in entry)


class AdvisoryEntries(unittest.TestCase):
    """Agent-written: the ledger can record every advisory entry the way SKILL.md says to record a new id."""

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_entry_is_found_and_recorded_as_advisory(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        ledger_path = Path(scratch.name) / "rules.yaml"
        for entry in entries():
            with self.subTest(entry["id"]):
                # the write SKILL.md documents for a new id: the ledger finds the entry in the catalog itself
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "ledger.py"), "--file", str(ledger_path),
                     "set", entry["id"], "accepted", "--from-catalog", str(CATALOG / "llm-review.yaml"), "--note", "yes"],
                    capture_output=True, text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        recorded = miniyaml.loads(ledger_path.read_text(encoding="utf-8"))["rules"]
        self.assertEqual(sorted(r["id"] for r in recorded), sorted(e["id"] for e in entries()))
        self.assertEqual({(r["status"], r["tier"]) for r in recorded}, {("accepted", "advisory")})
        self.assertEqual({r["detection"]["method"] for r in recorded}, {"llm-review"})
        self.assertEqual({key for r in recorded for key in r["detection"]} & {"baseline", "last_count"}, set())
        enforced = {**recorded[0], "tier": "enforced"}
        self.assertNotEqual(ledger.validate({**ledger.empty_ledger(), "rules": [enforced]}), [])


if __name__ == "__main__":
    unittest.main()
