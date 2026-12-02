"""A decision records which evidence it relied on, and a ledger written before the field existed still loads.

Every test runs the real `ledger.py` and then reads the stored file back with a plain parse, with no ledger code in
between, and compares the recorded dates with the ones in the catalog file the rule came from.

Every test here is agent-written.
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import SCRIPTS, SKILL
import _config
import miniyaml

CATALOG = SKILL / "assets" / "catalog" / "python.yaml"

# A rules@4 ledger as the previous release wrote it: one skipped rule, one source, no dates anywhere.
OLD_LEDGER = f'''format: {_config.NAME}/rules@4
budget:
  instructed_max: 15
  proposals_per_session: 5
export:
  targets:
    - agents-md
packs: []
rules:
  - id: py-dead-001
    title: "Remove unused imports"
    status: skipped
    counts:
      accepted: 0
      deferred: 0
      deviations: 0
      skipped: 1
    decision:
      date: "2026-11-10"
      note: "not now"
    detection:
      method: ruff
      ref: F401
      tests: python/py-dead-001
    evidence_grade: E3
    history:
      - date: "2026-11-10"
        summary: "added as skipped"
    instruction: "Remove imports nothing uses; re-export on purpose through __all__."
    last_verified: "2026-11-18"
    origin: built-in
    rationale: "An unused import is leftover from an earlier draft."
    scope:
      languages:
        - python
      paths:
        - "**/*.py"
    severity: low
    sources:
      - kind: tool-rule
        ref: "ruff F401 unused-import"
        url: "https://docs.astral.sh/ruff/rules/unused-import/"
    tier: enforced
    version: 2
school:
  default: neutral
  overrides: {{}}
'''


def catalog_rule(rule_id, catalog=CATALOG):
    return next(entry for entry in miniyaml.loads(catalog.read_text(encoding="utf-8"))["entries"] if entry["id"] == rule_id)


class Base(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.ledger = self.dir / _config.LEDGER_DIR / "rules.yaml"

    def run_ledger(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "ledger.py"), "--file", str(self.ledger), *args],
                              capture_output=True, text=True)

    def decide(self, rule_id, status, catalog=CATALOG, *extra):
        done = self.run_ledger("set", rule_id, status, "--from-catalog", str(catalog), "--date", "2026-11-22",
                               "--repo", str(self.dir), *extra)
        self.assertEqual(done.returncode, 0, done.stderr)

    def stored(self, rule_id):
        data = miniyaml.loads(self.ledger.read_text(encoding="utf-8"))
        return next(rule for rule in data["rules"] if rule["id"] == rule_id)

    def with_sources(self, rule_id, sources):
        data = miniyaml.loads(CATALOG.read_text(encoding="utf-8"))
        entry = next(entry for entry in data["entries"] if entry["id"] == rule_id)
        entry["sources"] = sources
        path = self.dir / "catalog.yaml"
        path.write_text(miniyaml.dumps(data), encoding="utf-8")
        return path


class TheDecisionRecordsTheEvidenceItRelied_On(Base):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_stored_dates_equal_the_catalogs_for_every_rule_and_every_status(self):
        for rule_id in ("py-err-001", "py-sec-001", "py-cplx-003", "py-async-001"):
            for status, extra in (("accepted", ()), ("skipped", ()), ("deferred", ("--revisit-after", "2027-01-01"))):
                with self.subTest(f"{rule_id} {status}"):
                    self.ledger.unlink(missing_ok=True)
                    self.decide(rule_id, status, CATALOG, *extra)
                    wanted = [{"ref": s["ref"], "verified_on": s["verified_on"]} for s in catalog_rule(rule_id)["sources"]]
                    self.assertEqual(self.stored(rule_id)["decision"]["evidence"], wanted)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_source_marked_unverified_is_recorded_as_unverified_not_as_a_date(self):
        source = {"kind": "doc", "ref": "A page", "url": "https://example.org/p", "verified_on": "unverified"}
        other = dict(catalog_rule("py-err-001")["sources"][0])
        catalog = self.with_sources("py-err-001", [other, source])
        self.decide("py-err-001", "accepted", catalog)
        evidence = self.stored("py-err-001")["decision"]["evidence"]
        self.assertEqual([item["verified_on"] for item in evidence], [other["verified_on"], "unverified"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_answering_again_records_the_evidence_the_rule_still_holds(self):
        self.decide("py-err-001", "accepted")
        before = self.stored("py-err-001")["decision"]["evidence"]
        done = self.run_ledger("set", "py-err-001", "skipped", "--date", "2026-11-23", "--repo", str(self.dir))
        self.assertEqual(done.returncode, 0, done.stderr)
        after = self.stored("py-err-001")["decision"]
        self.assertEqual(after["evidence"], before)
        self.assertEqual(after["date"], "2026-11-23")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_get_prints_the_recorded_evidence(self):
        self.decide("py-err-001", "accepted")
        done = self.run_ledger("get", "py-err-001", "decision.evidence")
        self.assertEqual(done.returncode, 0, done.stderr)
        for source in catalog_rule("py-err-001")["sources"]:
            self.assertIn(source["verified_on"], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_resting_on_the_repositorys_own_practice_records_no_evidence(self):
        rule = {
            "id": "py-conv-name-001", "version": 1, "title": "Names follow the repository", "status": "proposed",
            "tier": "instructed", "severity": "low", "scope": {"paths": ["**/*.py"]}, "instruction": "Use snake_case names.",
            "rationale": "Every site does.", "evidence_grade": "RC", "corroboration": "strong", "last_verified": "2026-11-22",
            "origin": "repo", "detection": {"method": "script"},
            "sources": [{"kind": "repo-convention", "ref": "40 of 40 sites follow it"}],
        }
        path = self.dir / "rule.yaml"
        path.write_text(miniyaml.dumps(rule), encoding="utf-8")
        done = self.run_ledger("set", "py-conv-name-001", "accepted", "--rule", str(path), "--date", "2026-11-22",
                               "--repo", str(self.dir))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("evidence", self.stored("py-conv-name-001")["decision"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_file_whose_dated_source_has_no_ref_is_refused_cleanly_not_with_a_traceback(self):
        rule = {
            "id": "py-conv-name-001", "version": 1, "title": "Names follow the repository", "status": "proposed",
            "tier": "instructed", "severity": "low", "scope": {"paths": ["**/*.py"]}, "instruction": "Use snake_case names.",
            "rationale": "Every site does.", "evidence_grade": "RC", "corroboration": "strong", "last_verified": "2026-11-22",
            "origin": "repo", "detection": {"method": "script"},
            "sources": [{"kind": "doc", "verified_on": "2026-01-01"}],
        }
        path = self.dir / "rule.yaml"
        path.write_text(miniyaml.dumps(rule), encoding="utf-8")
        done = self.run_ledger("set", "py-conv-name-001", "accepted", "--rule", str(path), "--date", "2026-11-22",
                               "--repo", str(self.dir))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("ref", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_holds_a_malformed_evidence_date_is_refused_by_name(self):
        self.decide("py-err-001", "accepted")
        text = self.ledger.read_text(encoding="utf-8")
        date = catalog_rule("py-err-001")["sources"][0]["verified_on"]
        self.ledger.write_text(text.replace(f'verified_on: "{date}"', 'verified_on: "2026-13-45"', 1), encoding="utf-8")
        done = self.run_ledger("validate")
        self.assertEqual(done.returncode, 1)
        self.assertIn("py-err-001", done.stderr)
        self.assertIn("verified_on", done.stderr)


class AnOlderLedgerStillLoads(Base):
    def old(self):
        self.ledger.parent.mkdir(parents=True)
        self.ledger.write_text(OLD_LEDGER, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rules_4_ledger_migrates_to_the_current_format_and_validates(self):
        self.old()
        done = self.run_ledger("migrate")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("rules@4 -> rules@5", done.stdout)
        self.assertEqual(self.run_ledger("validate").returncode, 0)
        self.assertEqual(miniyaml.loads(self.ledger.read_text(encoding="utf-8"))["format"], f"{_config.NAME}/rules@5")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_migrating_changes_nothing_but_the_format_and_invents_no_date(self):
        self.old()
        before = miniyaml.loads(OLD_LEDGER)
        self.assertEqual(self.run_ledger("migrate").returncode, 0)
        after = miniyaml.loads(self.ledger.read_text(encoding="utf-8"))
        self.assertEqual({**after, "format": before["format"]}, before)
        self.assertNotIn("evidence", after["rules"][0]["decision"])
        self.assertNotIn("verified_on", after["rules"][0]["sources"][0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_before_migrating_the_old_ledger_is_told_to_migrate_first(self):
        self.old()
        done = self.run_ledger("validate")
        self.assertEqual(done.returncode, 1)
        self.assertIn("migrate", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_after_migrating_a_new_decision_records_evidence_and_the_old_one_is_kept(self):
        self.old()
        self.assertEqual(self.run_ledger("migrate").returncode, 0)
        self.decide("py-err-001", "accepted")
        self.assertIn("evidence", self.stored("py-err-001")["decision"])
        self.assertEqual(self.stored("py-dead-001")["decision"], {"date": "2026-11-10", "note": "not now"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dry_run_writes_nothing(self):
        self.old()
        done = self.run_ledger("migrate", "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.ledger.read_text(encoding="utf-8"), OLD_LEDGER)


if __name__ == "__main__":
    unittest.main()
