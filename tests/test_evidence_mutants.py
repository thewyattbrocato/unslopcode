"""Weaken each evidence check on purpose and show a named test notices every time.

Each mutant is a one-place edit of a script or the schema in a throwaway copy of the whole project; the one test named
for it runs against the copy, and the mutant is killed when that test fails. A control run of every named test with no
edit must pass, so a kill is never the harness breaking. The text to replace must occur exactly once.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

EVIDENCE = "scripts/_evidence.py"
CATALOG = "scripts/catalog.py"
SELFCHECK = "scripts/selfcheck.py"
LEDGER = "scripts/ledger.py"
SCHEMA = "assets/rules.schema.json"
DATES = "test_evidence_dates"
LEDGER_TESTS = "test_evidence_ledger"
VERIFY = f"{DATES}.PlantedCatalogs.test_catalog_verify_fails_and_names_each_damage_in_the_python_catalog"
SELF = f"{DATES}.PlantedCatalogs.test_selfcheck_fails_and_names_each_damage_in_every_catalog_file"
ACCEPTED = f"{DATES}.PlantedCatalogs.test_every_type_on_the_list_is_accepted"
UNVERIFIED = f"{DATES}.PlantedCatalogs.test_the_word_unverified_is_accepted_and_a_date_of_the_day_is_accepted"
CAVEAT = f"{DATES}.PlantedCatalogs.test_a_short_caveat_is_accepted_and_a_long_one_is_not"
STORED = f"{LEDGER_TESTS}.TheDecisionRecordsTheEvidenceItRelied_On.test_the_stored_dates_equal_the_catalogs_for_every_rule_and_every_status"
BADDATE = f"{LEDGER_TESTS}.TheDecisionRecordsTheEvidenceItRelied_On.test_a_ledger_that_holds_a_malformed_evidence_date_is_refused_by_name"
OWN = f"{LEDGER_TESTS}.TheDecisionRecordsTheEvidenceItRelied_On.test_a_rule_resting_on_the_repositorys_own_practice_records_no_evidence"
UNV = f"{LEDGER_TESTS}.TheDecisionRecordsTheEvidenceItRelied_On.test_a_source_marked_unverified_is_recorded_as_unverified_not_as_a_date"
KEPT = f"{LEDGER_TESTS}.TheDecisionRecordsTheEvidenceItRelied_On.test_the_evidence_is_the_one_the_ledger_copy_holds_not_a_newer_catalog"
OLD = f"{LEDGER_TESTS}.AnOlderLedgerStillLoads"
# (file, what the weakening is, text in it, its replacement, the test that must notice)
MUTANTS = [
    # the checks on a catalog source
    (EVIDENCE, "a rule with an empty sources list passes", "if not isinstance(sources, list) or not sources:", "if not isinstance(sources, list):", SELF),
    (EVIDENCE, "a source with no ref passes", "if not isinstance(ref, str) or not ref.strip():\n            problems.append",
     "if False:\n            problems.append", SELF),
    (EVIDENCE, "a type outside the list passes", "if source.get(\"kind\") not in SOURCE_KINDS:", "if False:", VERIFY),
    (EVIDENCE, "a source with no date passes", 'if "verified_on" not in source:', 'if "verified_on" not in source and "kind" not in source:', SELF),
    (EVIDENCE, "any text passes as a date", "if is_day(value) or value == UNVERIFIED:", "if True:", VERIFY),
    (EVIDENCE, "a day that is not on the calendar passes", "        datetime.date.fromisoformat(value)\n", "        pass\n", VERIFY),
    (EVIDENCE, "a date in another shape passes", "or not _DAY.fullmatch(value):", "or False:", SELF),
    (EVIDENCE, "the word unverified is refused", "if is_day(value) or value == UNVERIFIED:", "if is_day(value):", UNVERIFIED),
    (EVIDENCE, "the list of types loses talk", '("standard", "tool-rule", "doc", "paper", "talk")', '("standard", "tool-rule", "doc", "paper")', ACCEPTED),
    (EVIDENCE, "the list of types gains one", '("standard", "tool-rule", "doc", "paper", "talk")', '("standard", "tool-rule", "doc", "paper", "talk", "repo-convention")', VERIFY),
    # the two commands stop calling them
    (SELFCHECK, "selfcheck stops checking sources", "    gaps += _evidence.catalog_source_problems(entry)\n", "", SELF),
    (CATALOG, "catalog verify stops checking sources", "    problems += _evidence.catalog_source_problems(entry)\n", "", VERIFY),
    # the schema
    (SCHEMA, "a caveat of any length is accepted", '"caveat": {"type": "string", "minLength": 1, "maxLength": 200,', '"caveat": {"type": "string", "minLength": 1, "maxLength": 20000,', CAVEAT),
    (SCHEMA, "the schema refuses talk", '"standard", "talk", "repo-convention"]', '"standard", "repo-convention"]', ACCEPTED),
    (SCHEMA, "the schema does not know the date field", '              "verified_on": {"$ref": "#/$defs/verified_on"},\n              "caveat"', '              "caveat"', STORED),
    # the ledger
    (LEDGER, "a real calendar day is not checked in a ledger", "        errors += _evidence_problems(label, rule)\n", "", BADDATE),
    (LEDGER, "a decision records no evidence", '        decision["evidence"] = evidence\n', "        pass\n", STORED),
    (EVIDENCE, "evidence is taken from a source with no date", 'if not isinstance(source, dict) or "verified_on" not in source:', "if not isinstance(source, dict):", OWN),
    (EVIDENCE, "the recorded date is the day of the decision", 'found.append({"ref": ref, "verified_on": source["verified_on"]})',
     'found.append({"ref": ref, "verified_on": "2026-11-22"})', STORED),
    (EVIDENCE, "unverified is recorded as a date", 'found.append({"ref": ref, "verified_on": source["verified_on"]})',
     'found.append({"ref": ref, "verified_on": source["verified_on"] if source["verified_on"] != "unverified" else "2026-11-22"})', UNV),
    # the migration
    (LEDGER, "the migration step is missing", ", 4: _v4_to_v5}", "}", f"{OLD}.test_a_rules_4_ledger_migrates_to_the_current_format_and_validates"),
    (LEDGER, "the migration invents a date", '    """\n    return data\n\n\nMIGRATIONS',
     '    """\n    for rule in data.get("rules") or []:\n        for source in rule.get("sources") or []:\n            source.setdefault("verified_on", "2026-11-22")\n    return data\n\n\nMIGRATIONS',
     f"{OLD}.test_migrating_changes_nothing_but_the_format_and_invents_no_date"),
]


def run_test(project: Path, test: str) -> bool:
    done = subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)
    return done.returncode == 0


class EvidenceMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_in_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                self.assertTrue(run_test(self.project, test))

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for file, what, old, new, test in MUTANTS:
            with self.subTest(f"{file}: {what}"):
                path = self.project / SKILL.name / file
                original = path.read_text(encoding="utf-8")
                self.assertEqual(original.count(old), 1, "the mutant must change exactly one place")
                path.write_text(original.replace(old, new), encoding="utf-8")
                try:
                    self.assertFalse(run_test(self.project, test), "survived")
                finally:
                    path.write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        file, _, old, new, test = next(mutant for mutant in MUTANTS if mutant[1] == "the migration step is missing")
        mutantgate.control(self, self.project / SKILL.name / file, old, new, lambda: run_test(self.project, test))


if __name__ == "__main__":
    unittest.main()
