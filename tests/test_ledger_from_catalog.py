"""ledger.py set --from-catalog builds the rule for a new id, so the agent no longer edits YAML by hand.

The oracle is the manual route of the ledger guide, done here step by step on the catalog's own text: copy the
entry's lines, strip `- ` and the indent, set the tier, add baseline and last_count. The two ledgers must be
byte for byte the same.
"""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers
import miniyaml

CATALOG = helpers.SKILL / "assets" / "catalog" / "python.yaml"
DATE = "2026-11-18"


def manual_rule_file(rule_id, tier, baseline):
    """The rule file the guide describes, as text."""
    text = CATALOG.read_text(encoding="utf-8")
    entry = re.search(rf"^  - id: {re.escape(rule_id)}\n(?:    .*\n|\n)*", text, re.M).group(0)
    lines = entry.splitlines()
    out = [lines[0][len("  - "):]] + [line[4:] if line.strip() else line for line in lines[1:]]
    out = [f"tier: {tier}" if line.startswith("tier: ") else line for line in out]
    at = out.index("detection:")
    end = next(i for i in range(at + 1, len(out)) if not out[i].startswith("  "))
    out[end:end] = [f"  baseline: {baseline}", f"  last_count: {baseline}"]
    return "\n".join(out) + "\n"


class FromCatalog(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def ledger_command(self, ledger, *args):
        return subprocess.run([sys.executable, "-B", str(helpers.SCRIPTS / "ledger.py"), "--file", str(ledger), *args],
                              capture_output=True, text=True)

    def both_routes(self, rule_id, status, tier, baseline, *extra):
        manual_file = self.dir / "rule.yaml"
        manual_file.write_text(manual_rule_file(rule_id, tier, baseline), encoding="utf-8")
        by_hand, by_catalog = self.dir / "hand" / "rules.yaml", self.dir / "cat" / "rules.yaml"
        one = self.ledger_command(by_hand, "set", rule_id, status, "--rule", str(manual_file), "--date", DATE, "--note", "ok", *extra)
        two = self.ledger_command(by_catalog, "set", rule_id, status, "--from-catalog", str(CATALOG), "--tier", tier,
                                  "--baseline", str(baseline), "--date", DATE, "--note", "ok", *extra)
        self.assertEqual(one.returncode, 0, one.stderr)
        self.assertEqual(two.returncode, 0, two.stderr)
        return by_hand.read_bytes(), by_catalog.read_bytes()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_is_byte_identical_to_the_one_the_manual_route_writes(self):
        for rule_id, tier in (("py-err-001", "enforced"), ("py-cplx-001", "instructed"), ("py-test-001", "instructed")):
            with self.subTest(rule_id):
                by_hand, by_catalog = self.both_routes(rule_id, "accepted", tier, 7)
                self.assertEqual(by_catalog, by_hand)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_baseline_of_zero_is_written_not_dropped(self):
        # zero hits is the usual count in a clean repository; "no baseline" and "a baseline of 0" are different records
        by_hand, by_catalog = self.both_routes("py-err-001", "accepted", "instructed", 0)
        self.assertEqual(by_catalog, by_hand)
        rule = next(r for r in miniyaml.loads(by_catalog.decode())["rules"] if r["id"] == "py-err-001")
        self.assertEqual((rule["detection"]["baseline"], rule["detection"]["last_count"]), (0, 0))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_skip_and_a_defer_match_too(self):
        by_hand, by_catalog = self.both_routes("py-err-002", "skipped", "instructed", 2, "--deviation", "we log and go on")
        self.assertEqual(by_catalog, by_hand)
        by_hand, by_catalog = self.both_routes("py-err-003", "deferred", "instructed", 4, "--revisit-after", "2027-01-15")
        self.assertEqual(by_catalog, by_hand)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_tier_defaults_to_the_entrys_and_a_baseline_is_optional(self):
        ledger = self.dir / "rules.yaml"
        done = self.ledger_command(ledger, "set", "py-time-001", "accepted", "--from-catalog", str(CATALOG), "--note", "ok")
        self.assertEqual(done.returncode, 0, done.stderr)
        rule = next(r for r in miniyaml.loads(ledger.read_text())["rules"] if r["id"] == "py-time-001")
        self.assertEqual(rule["tier"], "instructed")
        self.assertNotIn("baseline", rule["detection"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_refusals_write_nothing(self):
        ledger = self.dir / "rules.yaml"
        cases = {
            "an id the catalog does not hold": (["set", "py-nope-001", "accepted", "--from-catalog", str(CATALOG)], "py-nope-001"),
            "a catalog that is not there": (["set", "py-err-001", "accepted", "--from-catalog", str(self.dir / "none.yaml")], "no such file"),
            "both --rule and --from-catalog": (["set", "py-err-001", "accepted", "--from-catalog", str(CATALOG), "--rule", str(CATALOG)], "not both"),
            "a tier that is not one": (["set", "py-err-001", "accepted", "--from-catalog", str(CATALOG), "--tier", "loud"], "tier"),
            "an ast-grep entry as enforced": (["set", "py-test-001", "accepted", "--from-catalog", str(CATALOG), "--tier", "enforced"], "ast-grep"),
        }
        for label, (args, fragment) in cases.items():
            with self.subTest(label):
                done = self.ledger_command(ledger, *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(fragment, done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertFalse(ledger.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_tier_and_baseline_each_need_from_catalog(self):
        for option, value in (("--tier", "enforced"), ("--baseline", "3"), ("--baseline", "0")):
            with self.subTest(option, value=value):
                ledger = self.dir / f"{option.strip('-')}{value}" / "rules.yaml"
                done = self.ledger_command(ledger, "set", "py-err-001", "accepted", option, value)
                self.assertEqual(done.returncode, 2)
                self.assertIn("--from-catalog", done.stderr)
                self.assertFalse(ledger.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_model_judged_rule_has_no_count_to_record(self):
        llm = helpers.SKILL / "assets" / "catalog" / "llm-review.yaml"
        ledger = self.dir / "rules.yaml"
        done = self.ledger_command(ledger, "set", "agent-test-001", "accepted", "--from-catalog", str(llm), "--baseline", "4", "--note", "ok")
        self.assertEqual(done.returncode, 1)
        self.assertIn("model-judged", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertFalse(ledger.exists())
        done = self.ledger_command(ledger, "set", "agent-test-001", "accepted", "--from-catalog", str(llm), "--note", "ok")
        self.assertEqual(done.returncode, 0, done.stderr)
        rule = next(r for r in miniyaml.loads(ledger.read_text())["rules"] if r["id"] == "agent-test-001")
        self.assertEqual(rule["detection"]["method"], "llm-review")
        self.assertNotIn("baseline", rule["detection"])
        self.assertNotIn("last_count", rule["detection"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_known_id_is_not_added_twice(self):
        ledger = self.dir / "rules.yaml"
        args = ["set", "py-err-001", "accepted", "--from-catalog", str(CATALOG), "--tier", "instructed", "--note", "ok"]
        self.assertEqual(self.ledger_command(ledger, *args).returncode, 0)
        before = ledger.read_bytes()
        done = self.ledger_command(ledger, *args)
        self.assertEqual(done.returncode, 1)
        self.assertIn("already in the ledger", done.stderr)
        self.assertEqual(ledger.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_typescript_entry_list_works_as_a_catalog(self):
        typescript = helpers.SKILL / "assets" / "catalog" / "typescript.yaml"
        ledger = self.dir / "rules.yaml"
        done = self.ledger_command(ledger, "set", "ts-err-001", "accepted", "--from-catalog", str(typescript), "--tier", "instructed", "--note", "ok")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ts-err-001", ledger.read_text())


if __name__ == "__main__":
    unittest.main()
