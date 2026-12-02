"""The grades a rule may carry in the ledger, and the corroboration a repo-convention rule may record.

The grade table is the one in the ledger guide: E1 to E5 for a rule backed by a source outside the repository, and RC for
a rule that rests only on the repository's own practice. Every test runs the real `ledger.py` on a rules@4 ledger the test
wrote, and expects the verdict the guide states, not what the code returns.

Every test here is agent-written.
"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import _grades
import ledger
import samples
from helpers import SKILL

CONVENTION = [{"kind": "repo-convention", "ref": "45 of 50 sites in this repository", "note": "consistent in this repo"}]
DOC = [{"kind": "doc", "ref": "a public style note", "url": "https://example.com/style"}]


def convention_rule(**fields):
    base = dict(id="py-conv-function-case-001", title="Python code names functions in one letter case", status="proposed",
                tier="instructed", severity="low", sources=CONVENTION, evidence_grade="RC", origin="repo",
                detection={"method": "script", "ref": "conventions.py py-conv-function-case-001", "baseline": 5, "last_count": 5})
    base.update(fields)
    rule = samples.rule(**base)
    for key in ("decision", "history"):
        rule.pop(key, None)
    rule["counts"] = samples.counts()
    return rule


class LedgerCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / _config.LEDGER_DIR / "rules.yaml"
        self.path.parent.mkdir()

    def validate(self, *rules):
        self.path.write_text(ledger.dumps(samples.ledger(*rules)), encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ledger.main(["--file", str(self.path), "validate"])
        return code, out.getvalue(), err.getvalue()

    def accepted(self, *rules):
        code, out, err = self.validate(*rules)
        self.assertEqual((code, err), (0, ""), out)

    def refused(self, fragment, *rules):
        code, out, err = self.validate(*rules)
        self.assertEqual((code, out), (1, ""), err)
        self.assertIn(fragment, err)
        self.assertNotIn("Traceback", err)


class TheGradeTable(LedgerCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_five_catalog_grades_are_accepted_on_a_rule_with_an_outside_source(self):
        for grade in ("E1", "E2", "E3", "E4", "E5"):
            with self.subTest(grade):
                self.accepted(samples.rule(evidence_grade=grade, sources=DOC))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rc_is_accepted_on_a_rule_that_rests_only_on_the_repositorys_practice(self):
        self.accepted(convention_rule())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_other_grade_is_accepted(self):
        for grade in ("E0", "E6", "R", "R1", "rc", "RC ", "C1", "", None, 3):
            with self.subTest(grade):
                code, out, err = self.validate(samples.rule(evidence_grade=grade))
                self.assertEqual(code, 1, err)
                self.assertIn("evidence_grade", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_error_for_an_unknown_grade_lists_the_grades_there_are(self):
        self.refused("evidence_grade: 'E6' is not one of E1, E2, E3, E4, E5, RC", samples.rule(evidence_grade="E6"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rc_on_a_rule_with_an_outside_source_is_refused(self):
        self.refused("rules[0] (py-err-001).evidence_grade: 'RC' is only for a rule whose sources are all repo-convention sources",
                     samples.rule(evidence_grade="RC", sources=DOC))
        self.refused("is only for a rule whose sources are all repo-convention sources",
                     samples.rule(evidence_grade="RC", sources=DOC + CONVENTION))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rc_on_a_contested_rule_is_refused(self):
        self.refused("'RC' is only for a rule whose sources are all repo-convention sources",
                     convention_rule(contested={"positions": ["a", "b"], "chosen": "a"}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_rests_only_on_the_repositorys_practice_is_refused_with_an_e_grade(self):
        for grade in ("E1", "E2", "E3", "E4", "E5"):
            with self.subTest(grade):
                self.refused(f"rules[0] (py-conv-function-case-001).evidence_grade: {grade!r} is not allowed for a rule that rests only on "
                             "repo-convention sources; grade it 'RC'", convention_rule(evidence_grade=grade))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_contested_rule_with_a_repo_convention_source_keeps_e5(self):
        self.accepted(convention_rule(evidence_grade="E5", contested={"positions": ["a", "b"], "chosen": "a"}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_with_a_doc_and_a_repo_convention_source_keeps_its_e_grade(self):
        self.accepted(samples.rule(evidence_grade="E3", sources=DOC + CONVENTION))


class TheCorroborationField(LedgerCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_strong_and_thin_are_recorded_on_an_rc_rule(self):
        for level in ("strong", "thin"):
            with self.subTest(level):
                self.accepted(convention_rule(corroboration=level))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_without_it_is_valid_because_a_rules_3_rule_never_recorded_one(self):
        self.accepted(convention_rule())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_none_is_never_recorded(self):
        self.refused("corroboration: 'none' is not one of strong, thin", convention_rule(corroboration="none"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_but_the_two_levels_is_recorded(self):
        for value in ("deliberate: likely", "likely", "deliberate", "Strong", "STRONG", "weak", "", "yes", 1, True, ["strong"], {"level": "strong"}):
            with self.subTest(repr(value)):
                code, out, err = self.validate(convention_rule(corroboration=value))
                self.assertEqual(code, 1, err)
                self.assertIn("corroboration", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_old_field_name_is_not_accepted_under_any_value(self):
        for value in ("likely", "deliberate: likely", "strong", "thin", "none"):
            with self.subTest(value):
                self.refused("evidence", convention_rule(evidence=value))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_old_field_name_is_refused_even_next_to_a_valid_corroboration(self):
        self.refused("evidence", convention_rule(corroboration="strong", evidence="deliberate: likely"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_is_not_rc_does_not_carry_one(self):
        self.refused("rules[0] (py-err-001).corroboration: only a rule graded 'RC' carries it", samples.rule(corroboration="strong"))
        self.refused("only a rule graded 'RC' carries it",
                     samples.rule(corroboration="thin", evidence_grade="E5", sources=CONVENTION, contested={"positions": ["a", "b"], "chosen": "a"}))


class TheSchemaAndTheGradeList(unittest.TestCase):
    """The schema file is the oracle: its enums are the contract a ledger is checked against."""

    schema = json.loads((SKILL / "assets" / "rules.schema.json").read_text(encoding="utf-8"))

    def rule_properties(self):
        found = []

        def walk(node):
            if isinstance(node, dict):
                if "evidence_grade" in node.get("properties", {}):
                    found.append(node["properties"])
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)

        walk(self.schema)
        self.assertEqual(len(found), 1)
        return found[0]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_schema_grade_list_is_the_one_the_tools_use_in_the_same_order(self):
        self.assertEqual(self.rule_properties()["evidence_grade"]["enum"], list(_grades.GRADES))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_schema_records_only_strong_and_thin_corroboration(self):
        self.assertEqual(self.rule_properties()["corroboration"]["enum"], ["strong", "thin"])
