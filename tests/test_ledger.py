import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import TempTree
import _config
import ledger
import miniyaml
import samples
import schemalite
from samples import ledger as make_ledger, mutated, rule

GOLDEN = """\
format: __FORMAT__
budget:
  instructed_max: 15
  proposals_per_session: 5
export:
  check_command: "ruff check src"
  targets:
    - agents-md
packs: []
rules:
  - id: py-err-001
    title: "Do not swallow errors in except blocks"
    status: accepted
    counts:
      accepted: 1
      deferred: 0
      deviations: 0
      skipped: 0
    decision:
      date: "2026-11-08"
      note: "Accepted; fix the two service sites now."
    detection:
      baseline: 3
      last_count: 3
      method: ruff
      ref: S110
    evidence_grade: E3
    history:
      - date: "2026-11-08"
        summary: "added as accepted"
    instruction: "Never leave an except block empty; handle, re-raise, or log the error with context."
    last_verified: "2026-11-07"
    origin: built-in
    rationale: "Silent failures make a failed load look like success and move the bug far from its cause."
    scope:
      exclude:
        - "src/generated/**"
      languages:
        - python
      paths:
        - "src/**"
    severity: high
    sources:
      - kind: tool-rule
        ref: "ruff S110 try-except-pass"
        url: "https://docs.astral.sh/ruff/rules/try-except-pass/"
    tier: enforced
    version: 1
  - id: ts-fn-001
    title: "Keep functions under 20 lines"
    status: skipped
    contested:
      chosen: "deep modules (do not adopt)"
      positions:
        - "very short functions"
        - "deep modules"
    counts:
      accepted: 0
      deferred: 0
      deviations: 0
      skipped: 1
    decision:
      date: "2026-11-08"
      note: "Not for this repo."
    detection:
      method: eslint
      ref: max-lines-per-function
    evidence_grade: E5
    history: []
    instruction: "Split functions longer than 20 lines."
    last_verified: "2026-11-07"
    origin: repo
    rationale: "Proposed from one 40-line handler; the repo prefers fewer, deeper functions."
    scope:
      paths:
        - "src/**"
    severity: low
    sources:
      - kind: repo-convention
        ref: "handlers in src/, most longer than 20 lines"
    tier: advisory
    version: 1
school:
  default: neutral
  overrides:
    function-size: deep-modules
""".replace("__FORMAT__", _config.SCHEMA_FORMAT)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ledger.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Workdir(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"

    def write(self, data, path=None):
        path = path or self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ledger.dumps(data), encoding="utf-8")
        return path

    def cli(self, *argv):
        return run_cli("--file", str(self.path), *argv)


class PositiveSamples(unittest.TestCase):
    def test_every_positive_sample_validates(self):
        for name, data in samples.positive_samples().items():
            with self.subTest(sample=name):
                self.assertEqual(ledger.validate(data), [])

    def test_empty_ledger_default_validates(self):
        self.assertEqual(ledger.validate(ledger.empty_ledger()), [])

    def test_hand_written_golden_text_parses_validates_and_is_canonical(self):
        data = ledger.parse(GOLDEN)
        self.assertEqual(data, make_ledger(rule(), samples.skipped_contested()))
        self.assertEqual(ledger.validate(data), [])
        self.assertEqual(ledger.dumps(data), GOLDEN)

    def test_crlf_files_are_read(self):
        self.assertEqual(ledger.parse(GOLDEN.replace("\n", "\r\n")), ledger.parse(GOLDEN))


NEGATIVE = [
    (
        "no source",
        lambda d: d["rules"][0].update(sources=[]),
        "rules[0] (py-err-001).sources: needs at least 1 item(s), has 0",
    ),
    (
        "model-judged rule marked enforced",
        lambda d: d["rules"][0].update(detection={"method": "llm-review"}),
        "rules[0] (py-err-001).tier: 'enforced' is not allowed when detection.method is 'llm-review'; "
        "a model-judged rule can only be advisory",
    ),
    (
        "model-judged rule marked instructed",
        lambda d: d["rules"][0].update(tier="instructed", detection={"method": "llm-review"}),
        "rules[0] (py-err-001).tier: 'instructed' is not allowed",
    ),
    (
        "retired without history",
        lambda d: d["rules"][0].update(status="retired", history=[]),
        "rules[0] (py-err-001).history: a retired rule needs at least 1 history entry",
    ),
    (
        "retired with the history key absent",
        lambda d: (d["rules"][0].update(status="retired"), d["rules"][0].pop("history")),
        "history: a retired rule needs at least 1 history entry",
    ),
    (
        "instruction over 200 characters",
        lambda d: d["rules"][0].update(instruction="x" * 201),
        "rules[0] (py-err-001).instruction: 201 characters, limit is 200",
    ),
    (
        "instruction spanning two lines",
        lambda d: d["rules"][0].update(instruction="first\nsecond"),
        "rules[0] (py-err-001).instruction: 'first\\nsecond' is not valid (one imperative line exported to agents)",
    ),
    (
        "rationale over 600 characters",
        lambda d: d["rules"][0].update(rationale="x" * 601),
        "rules[0] (py-err-001).rationale: 601 characters, limit is 600",
    ),
    (
        "bad id",
        lambda d: d["rules"][0].update(id="BadId"),
        "rules[0] (BadId).id: 'BadId' is not valid (stable and never reused, written lang-topic-NNN such as py-sql-001)",
    ),
    (
        "id without the number",
        lambda d: d["rules"][0].update(id="py-sql"),
        "rules[0] (py-sql).id: 'py-sql' is not valid",
    ),
    (
        "missing decision date",
        lambda d: d["rules"][0].update(decision={"note": "ok"}),
        "rules[0] (py-err-001).decision.date: required field is missing",
    ),
    (
        "decision absent on an accepted rule",
        lambda d: d["rules"][0].pop("decision"),
        "rules[0] (py-err-001).decision: required field is missing for status 'accepted'",
    ),
    (
        "deferred without a revisit date",
        lambda d: d["rules"][0].update(status="deferred"),
        "rules[0] (py-err-001).decision.revisit_after: required field is missing for status 'deferred'",
    ),
    (
        "impossible calendar date",
        lambda d: d["rules"][0]["decision"].update(date="2026-02-30"),
        "rules[0] (py-err-001).decision.date: '2026-02-30' is not a valid date; use YYYY-MM-DD",
    ),
    (
        "unknown status",
        lambda d: d["rules"][0].update(status="done"),
        "rules[0] (py-err-001).status: 'done' is not one of proposed, accepted, skipped, deferred, retired",
    ),
    (
        "evidence grade outside E1-E5",
        lambda d: d["rules"][0].update(evidence_grade="E6"),
        "rules[0] (py-err-001).evidence_grade: 'E6' is not one of E1, E2, E3, E4, E5",
    ),
    (
        "missing last_verified",
        lambda d: d["rules"][0].pop("last_verified"),
        "rules[0] (py-err-001).last_verified: required field is missing",
    ),
    (
        "missing origin",
        lambda d: d["rules"][0].pop("origin"),
        "rules[0] (py-err-001).origin: required field is missing",
    ),
    (
        "unknown rule field",
        lambda d: d["rules"][0].update(colour="red"),
        "rules[0] (py-err-001).colour: unknown field",
    ),
    (
        "source with a non-http url",
        lambda d: d["rules"][0]["sources"][0].update(url="file:///etc/passwd"),
        "rules[0] (py-err-001).sources[0].url: 'file:///etc/passwd' is not valid (an http(s) address)",
    ),
    (
        # Agent-written test case: a book is not a public citation (VISION.md).
        # Assisted-by: Claude Code (agent worker), approved by the project owner
        "source of kind book",
        lambda d: d["rules"][0]["sources"][0].update(kind="book"),
        "rules[0] (py-err-001).sources[0].kind: 'book' is not one of doc, paper, tool-rule, standard, talk, repo-convention",
    ),
    (
        # Agent-written test case: a school id that is not in the list is refused.
        # Assisted-by: Claude Code (agent worker), approved by the project owner
        "school override retired id",
        lambda d: d["school"]["overrides"].update({"function-size": "retired-school"}),
        "school.overrides.function-size: 'retired-school' is not one of neutral, small-functions, deep-modules, custom, none",
    ),
    (
        # Agent-written test case: a school id that is not in the list is refused.
        # Assisted-by: Claude Code (agent worker), approved by the project owner
        "school default retired id",
        lambda d: d["school"].update(default="retired-school"),
        "school.default: 'retired-school' is not one of neutral, small-functions, deep-modules, custom",
    ),
    (
        "contested with one position",
        lambda d: d["rules"][0].update(contested={"positions": ["only"], "chosen": "only"}),
        "rules[0] (py-err-001).contested.positions: needs at least 2 item(s), has 1",
    ),
    (
        "duplicate id",
        lambda d: d["rules"].append(rule()),
        "rules[1] (py-err-001): duplicate id, first used at rules[0]",
    ),
    (
        "superseded_by names a rule that is not there",
        lambda d: d["rules"][0].update(superseded_by="py-gone-001"),
        "rules[0] (py-err-001).superseded_by: 'py-gone-001' is not another rule in this ledger",
    ),
    (
        "superseded_by names the rule itself",
        lambda d: d["rules"][0].update(superseded_by="py-err-001"),
        "rules[0] (py-err-001).superseded_by: 'py-err-001' is not another rule in this ledger",
    ),
    (
        "wrong format id",
        lambda d: d.update(format="other/rules@1"),
        f"format: 'other/rules@1' is not {_config.SCHEMA_FORMAT!r}",
    ),
    (
        "budget out of range",
        lambda d: d["budget"].update(proposals_per_session=0),
        "budget.proposals_per_session: 0 is outside the range 1 to 20",
    ),
    (
        "bad pinned pack",
        lambda d: d.update(packs=["acme/backend"]),
        "packs[0]: 'acme/backend' is not valid (pinned id@version, e.g. org/backend@1.4.0)",
    ),
    (
        "waiver missing its expiry",
        lambda d: d["rules"][0].update(waiver={"owner": "a", "reason": "b"}),
        "rules[0] (py-err-001).waiver.expiry: required field is missing",
    ),
    (
        "top-level field missing",
        lambda d: d.pop("budget"),
        "budget: required field is missing",
    ),
]


class NegativeCases(unittest.TestCase):
    def test_each_bad_ledger_is_rejected_with_a_precise_message(self):
        base = make_ledger(rule())
        for name, edit, expected in NEGATIVE:
            with self.subTest(case=name):
                problems = ledger.validate(mutated(base, edit))
                self.assertTrue(any(expected in problem for problem in problems), problems)

    def test_all_problems_are_reported_together(self):
        data = make_ledger(rule(sources=[], instruction="x" * 201, id="BadId"))
        self.assertEqual(len(ledger.validate(data)), 3)

    def test_non_mapping_documents_are_rejected(self):
        self.assertEqual(ledger.validate(["a"]), ["document: expected object, got list"])

    def test_unparseable_files_report_the_line(self):
        with self.assertRaisesRegex(ledger.LedgerError, "ledger: line 2: duplicate key 'a'"):
            ledger.parse("a: 1\na: 2\n")


class RoundTrip(Workdir):
    def test_write_read_write_is_byte_stable(self):
        for name, data in samples.positive_samples().items():
            with self.subTest(sample=name):
                ledger.save(self.path, data)
                first = self.path.read_bytes()
                ledger.save(self.path, ledger.load(self.path))
                self.assertEqual(self.path.read_bytes(), first)
                self.assertEqual(ledger.load(self.path)["rules"], sorted(data["rules"], key=lambda r: r["id"]))

    def test_rule_order_in_memory_does_not_change_the_file(self):
        a, b = rule(id="py-aaa-001"), rule(id="py-bbb-001")
        ledger.save(self.path, make_ledger(b, a))
        shuffled = self.path.read_bytes()
        ledger.save(self.path, make_ledger(a, b))
        self.assertEqual(self.path.read_bytes(), shuffled)
        self.assertEqual([r["id"] for r in ledger.load(self.path)["rules"]], ["py-aaa-001", "py-bbb-001"])

    def test_golden_file_is_exactly_what_save_writes(self):
        ledger.save(self.path, make_ledger(rule(), samples.skipped_contested()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), GOLDEN)

    def test_non_ascii_text_survives(self):
        text = "Vermeiden Sie leere Ausnahmen — déjà vu 漢字 \U0001f600"
        ledger.save(self.path, make_ledger(rule(rationale=text)))
        self.assertEqual(ledger.load(self.path)["rules"][0]["rationale"], text)

    def test_save_refuses_an_invalid_ledger_and_leaves_the_file_alone(self):
        ledger.save(self.path, make_ledger(rule()))
        before = self.path.read_bytes()
        with self.assertRaises(ledger.LedgerError):
            ledger.save(self.path, make_ledger(rule(sources=[])))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["rules.yaml"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_save_never_touches_a_file_the_user_already_has_next_to_the_ledger(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for name in ("rules.yaml.tmp", "rules.yaml.tmp.bak"):
            (self.path.parent / name).write_text(f"user's own {name}\n")
        ledger.save(self.path, make_ledger(rule()))
        ledger.save(self.path, make_ledger(rule(), samples.skipped_contested()))
        for name in ("rules.yaml.tmp", "rules.yaml.tmp.bak"):
            self.assertEqual((self.path.parent / name).read_text(), f"user's own {name}\n")
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()),
                         ["rules.yaml", "rules.yaml.tmp", "rules.yaml.tmp.bak"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_save_keeps_the_mode_of_the_file_it_replaces_and_a_new_file_gets_the_default(self):
        umask = os.umask(0)
        os.umask(umask)
        ledger.save(self.path, make_ledger(rule()))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o666 & ~umask)
        self.path.chmod(0o600)
        ledger.save(self.path, make_ledger(rule(), samples.skipped_contested()))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.path.chmod(0o664)
        ledger.save(self.path, make_ledger(rule()))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o664)


class WriteSafety(Workdir):
    def test_refuses_to_write_inside_dot_git(self):
        target = self.dir / ".git" / "rules.yaml"
        with self.assertRaisesRegex(ledger.LedgerError, "refusing to write inside .git"):
            ledger.save(target, make_ledger())
        self.assertFalse(target.exists())

    def test_refuses_to_write_through_a_symlink(self):
        elsewhere = self.dir / "elsewhere.yaml"
        elsewhere.write_text("keep\n", encoding="utf-8")
        self.path.parent.mkdir(parents=True)
        os.symlink(elsewhere, self.path)
        with self.assertRaisesRegex(ledger.LedgerError, "symlink"):
            ledger.save(self.path, make_ledger())
        self.assertEqual(elsewhere.read_text(encoding="utf-8"), "keep\n")

    def test_refuses_a_symlinked_ledger_directory(self):
        outside = self.dir / "outside"
        outside.mkdir()
        os.symlink(outside, self.path.parent)
        with self.assertRaisesRegex(ledger.LedgerError, "symlink"):
            ledger.save(self.path, make_ledger())
        self.assertEqual(list(outside.iterdir()), [])


class Record(unittest.TestCase):
    TODAY = "2026-12-01"

    def test_status_change_updates_decision_and_appends_history(self):
        data = make_ledger(rule())
        updated = ledger.record(data, "py-err-001", "skipped", self.TODAY, note="too noisy")
        entry = ledger.find_rule(updated, "py-err-001")
        self.assertEqual(entry["status"], "skipped")
        self.assertEqual(entry["decision"], {"date": self.TODAY, "note": "too noisy"})
        self.assertEqual(entry["history"][-1], {"date": self.TODAY, "summary": "status accepted -> skipped"})
        self.assertEqual(ledger.validate(updated), [])
        self.assertEqual(ledger.find_rule(data, "py-err-001")["status"], "accepted")

    def test_same_status_replaces_the_decision_without_history(self):
        data = make_ledger(rule())
        updated = ledger.record(data, "py-err-001", "accepted", self.TODAY, note="still yes")
        entry = ledger.find_rule(updated, "py-err-001")
        self.assertEqual(entry["history"], ledger.find_rule(data, "py-err-001")["history"])
        self.assertEqual(entry["decision"]["note"], "still yes")

    def test_retiring_adds_the_history_entry_the_schema_requires(self):
        data = make_ledger(rule(history=[]))
        updated = ledger.record(data, "py-err-001", "retired", self.TODAY, note="gone")
        self.assertEqual(ledger.validate(updated), [])
        self.assertEqual(len(ledger.find_rule(updated, "py-err-001")["history"]), 1)

    def test_deferring_needs_a_revisit_date(self):
        data = make_ledger(rule())
        bad = ledger.record(data, "py-err-001", "deferred", self.TODAY)
        self.assertIn("revisit_after", ledger.validate(bad)[0])
        good = ledger.record(data, "py-err-001", "deferred", self.TODAY, revisit_after="2027-02-01")
        self.assertEqual(ledger.validate(good), [])

    def test_unknown_rule_needs_its_fields(self):
        with self.assertRaisesRegex(ledger.LedgerError, "not in the ledger; add it with --rule"):
            ledger.record(make_ledger(), "py-new-001", "accepted", self.TODAY)

    def test_new_rule_is_added_with_history_and_version(self):
        fields = {k: v for k, v in rule().items() if k not in ("id", "version", "decision", "history", "status")}
        updated = ledger.record(make_ledger(), "py-new-001", "accepted", self.TODAY, rule=fields)
        entry = ledger.find_rule(updated, "py-new-001")
        self.assertEqual((entry["version"], entry["status"]), (1, "accepted"))
        self.assertEqual(entry["history"], [{"date": self.TODAY, "summary": "added as accepted"}])
        self.assertEqual(ledger.validate(updated), [])

    def test_rule_file_with_another_id_or_for_an_existing_rule_is_refused(self):
        with self.assertRaisesRegex(ledger.LedgerError, "expected 'py-new-001'"):
            ledger.record(make_ledger(), "py-new-001", "accepted", self.TODAY, rule={"id": "py-other-001"})
        with self.assertRaisesRegex(ledger.LedgerError, "already in the ledger"):
            ledger.record(make_ledger(rule()), "py-err-001", "accepted", self.TODAY, rule={})


class Get(unittest.TestCase):
    def test_rule_and_nested_field_lookup(self):
        data = make_ledger(rule())
        self.assertEqual(ledger.get_value(data), data)
        self.assertEqual(ledger.get_value(data, "py-err-001")["id"], "py-err-001")
        self.assertEqual(ledger.get_value(data, "py-err-001", "decision.date"), "2026-11-08")

    def test_missing_rule_or_field_is_an_error(self):
        data = make_ledger(rule())
        with self.assertRaisesRegex(ledger.LedgerError, "py-no-001: not in the ledger"):
            ledger.get_value(data, "py-no-001")
        with self.assertRaisesRegex(ledger.LedgerError, "no field 'decision.nope'"):
            ledger.get_value(data, "py-err-001", "decision.nope")
        with self.assertRaisesRegex(ledger.LedgerError, "no field 'status.deeper'"):
            ledger.get_value(data, "py-err-001", "status.deeper")


class Migrate(Workdir):
    def test_current_format_is_a_no_op(self):
        data = make_ledger(rule())
        migrated, steps = ledger.migrate(data)
        self.assertEqual((migrated, steps), (data, []))

    def test_no_op_leaves_the_file_untouched(self):
        self.write(make_ledger(rule()))
        before = self.path.read_bytes()
        os.utime(self.path, (1, 1))
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"already at {_config.SCHEMA_FORMAT}; nothing to do", out)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(os.stat(self.path).st_mtime, 1)

    def test_v0_upgrades_without_inventing_facts(self):
        old = samples.v0_ledger()
        self.assertNotEqual(ledger.validate(old), [])
        migrated, steps = ledger.migrate(old)
        self.assertEqual(steps, ["rules@0 -> rules@1", "rules@1 -> rules@2", "rules@2 -> rules@3", "rules@3 -> rules@4", "rules@4 -> rules@5"])
        self.assertEqual(ledger.validate(migrated), [])
        plain, contested = migrated["rules"]
        self.assertEqual(migrated["packs"], [])
        self.assertEqual((plain["origin"], plain["evidence_grade"], plain["last_verified"]), ("repo", "E4", "2026-11-08"))
        self.assertEqual((contested["evidence_grade"], contested["last_verified"]), ("E5", "2026-11-08"))
        self.assertEqual(old["format"], _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@0")

    def test_upgrade_keeps_every_existing_field(self):
        migrated, _ = ledger.migrate(samples.v0_ledger())
        for before, after in zip(samples.v0_ledger()["rules"], migrated["rules"]):
            self.assertEqual({k: after[k] for k in before}, before)

    def test_upgrade_rewrites_the_file_once_then_is_a_no_op(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v0_ledger()), encoding="utf-8")
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("migrated: rules@0 -> rules@1, rules@1 -> rules@2, rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5", out)
        self.assertEqual(self.cli("validate")[:2], (0, "ok: 2 rules\n"))
        upgraded = self.path.read_bytes()
        self.assertEqual(self.cli("migrate")[0], 0)
        self.assertEqual(self.path.read_bytes(), upgraded)

    def test_dry_run_prints_a_diff_and_writes_nothing(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v0_ledger()), encoding="utf-8")
        before = self.path.read_bytes()
        code, out, _ = self.cli("migrate", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("+packs: []", out)
        self.assertIn("would migrate: rules@0 -> rules@1, rules@1 -> rules@2, rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5", out)
        self.assertEqual(self.path.read_bytes(), before)

    def test_v0_rule_without_a_decision_date_blocks_the_upgrade(self):
        old = samples.v0_ledger()
        del old["rules"][0]["decision"]
        old["rules"][0]["status"] = "proposed"
        with self.assertRaisesRegex(ledger.LedgerError, "rule py-err-001: no decision date"):
            ledger.migrate(old)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_migration_leaves_the_school_and_every_other_section_as_written(self):
        old = samples.v1_ledger()
        self.assertNotEqual(ledger.validate(old), [])
        notes = []
        migrated, steps = ledger.migrate(old, notes)
        self.assertEqual(steps, ["rules@1 -> rules@2", "rules@2 -> rules@3", "rules@3 -> rules@4", "rules@4 -> rules@5"])
        self.assertEqual([note for note in notes if note.startswith("school")], [])
        for key in ("school", "budget", "export", "packs"):
            self.assertEqual(migrated[key], old[key])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_school_id_the_schema_does_not_list_is_refused_and_never_guessed(self):
        old = samples.v1_ledger()
        old["school"] = {"default": "retired-school", "overrides": {"function-size": "deep-modules", "layers": "gone-school"}}
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(old), encoding="utf-8")
        before = self.path.read_bytes()
        for argv in (("migrate", "--dry-run"), ("migrate",)):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("school.default: 'retired-school' is not one of neutral, small-functions, deep-modules, custom", err)
            self.assertIn("school.overrides.layers: 'gone-school' is not one of", err)
            self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_book_source_becomes_a_doc_and_leaves_a_history_note(self):
        old = samples.v1_ledger()
        with mock.patch.object(ledger, "_today", return_value="2026-12-02"):  # a fixed day, so midnight cannot split the run
            migrated, _ = ledger.migrate(old)
        self.assertEqual(ledger.validate(migrated), [])
        first = migrated["rules"][0]
        self.assertEqual(first["sources"], [
            {"kind": "doc", "ref": "Example book citation", "note": "kept as written"},
            old["rules"][0]["sources"][1],
            {"kind": "doc", "ref": "Second example citation", "url": "https://example.com/second"},
        ])
        self.assertEqual(first["history"][:1], old["rules"][0]["history"])
        self.assertEqual(len(first["history"]), 3)
        for entry, position in zip(first["history"][1:], (0, 2)):
            self.assertEqual(entry["date"], "2026-12-02")
            self.assertIn(f"sources[{position}] was a book citation", entry["summary"])
            self.assertIn("replace it with a public source", entry["summary"])
        skipped = migrated["rules"][1]
        self.assertEqual(skipped["sources"], [{"kind": "doc", "ref": "Example book citation"}])
        self.assertEqual(len(skipped["history"]), 2)
        self.assertNotIn("url", skipped["sources"][0])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_rule_without_a_history_field_gets_one(self):
        old = samples.v1_ledger()
        del old["rules"][0]["history"]
        migrated, _ = ledger.migrate(old)
        self.assertEqual(ledger.validate(migrated), [])
        self.assertEqual(len(migrated["rules"][0]["history"]), 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_file_migrates_reports_each_change_validates_and_is_then_a_no_op(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v1_ledger()), encoding="utf-8")
        self.assertEqual(self.cli("validate")[0], 1)
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("school.", out)
        self.assertIn("changed rules[0] (py-err-001).sources[0]: kind book -> doc;", out)
        self.assertIn("changed rules[0] (py-err-001).sources[2]: kind book -> doc;", out)
        self.assertIn("changed rules[1] (ts-fn-001).sources[0]: kind book -> doc;", out)
        self.assertTrue(out.endswith("migrated: rules@1 -> rules@2, rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5\n"))
        self.assertEqual(self.cli("validate")[:2], (0, "ok: 2 rules\n"))
        upgraded = self.path.read_bytes()
        code, out, _ = self.cli("migrate")
        self.assertEqual((code, out), (0, f"already at {_config.SCHEMA_FORMAT}; nothing to do\n"))
        self.assertEqual(self.path.read_bytes(), upgraded)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_dry_run_writes_nothing(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v1_ledger()), encoding="utf-8")
        before = self.path.read_bytes()
        code, out, _ = self.cli("migrate", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("+      - kind: doc", out)
        self.assertNotIn("school.", out)
        self.assertIn("would change rules[0] (py-err-001).sources[0]: kind book -> doc;", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith("changed ")])
        self.assertTrue(out.endswith("would migrate: rules@1 -> rules@2, rules@2 -> rules@3, rules@3 -> rules@4, rules@4 -> rules@5\n"))
        self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v0_note_has_its_own_verb_on_a_real_run_and_a_dry_run(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v0_ledger()), encoding="utf-8")
        code, out, _ = self.cli("migrate", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would add packs, origin, evidence_grade and last_verified\n", out)
        code, out, _ = self.cli("migrate")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("added packs, origin, evidence_grade and last_verified\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_malformed_history_is_refused_not_overwritten(self):
        old = samples.v1_ledger()
        old["rules"][0]["history"] = "not a list"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(old), encoding="utf-8")
        before = self.path.read_bytes()
        for argv in (("migrate", "--dry-run"), ("migrate",)):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("rules[0] (py-err-001).history: expected array, got str", err)
            self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_v1_ledger_without_old_values_only_changes_its_format(self):
        clean = samples.v1_ledger()
        for old in clean["rules"]:
            for source in old["sources"]:
                source["kind"] = "doc"
        notes = []
        migrated, steps = ledger.migrate(clean, notes)
        self.assertEqual(steps, ["rules@1 -> rules@2", "rules@2 -> rules@3", "rules@3 -> rules@4", "rules@4 -> rules@5"])
        self.assertEqual([note for note in notes if not note.startswith("added counts")], [])
        for old, new in zip(clean["rules"], migrated["rules"]):
            self.assertEqual({k: v for k, v in new.items() if k != "counts"}, old)
        self.assertEqual({k: v for k, v in migrated.items() if k not in ("format", "rules")},
                         {k: v for k, v in clean.items() if k not in ("format", "rules")})

    def test_newer_or_foreign_formats_are_refused(self):
        newer = make_ledger()
        newer["format"] = _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@99"
        with self.assertRaisesRegex(ledger.LedgerError, "rules@99 is newer"):
            ledger.migrate(newer)
        for bad in ("other/rules@1", "nonsense", None, 5):
            with self.subTest(fmt=bad):
                with self.assertRaisesRegex(ledger.LedgerError, "not a ledger format this tool knows"):
                    ledger.migrate({"format": bad})
        with self.assertRaises(ledger.LedgerError):
            ledger.migrate(["list"])


class CommandLine(Workdir):
    def test_validate_reports_ok_or_every_problem(self):
        self.write(make_ledger(rule()))
        self.assertEqual(self.cli("validate"), (0, "ok: 1 rules\n", ""))
        broken = make_ledger(rule(sources=[], id="BadId"))
        self.path.write_text(miniyaml.dumps(broken), encoding="utf-8")
        code, out, err = self.cli("validate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("rules[0] (BadId).sources: needs at least 1 item(s), has 0", err)
        self.assertIn("rules[0] (BadId).id: 'BadId' is not valid", err)

    def test_validate_missing_and_unparseable_files(self):
        self.assertEqual(self.cli("validate")[0:2], (1, ""))
        self.assertIn("no such file", self.cli("validate")[2])
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"\xff\xfe")
        self.assertIn("not valid UTF-8", self.cli("validate")[2])
        self.path.write_text("# a comment\n", encoding="utf-8")
        self.assertIn("line 1: comments are not supported", self.cli("validate")[2])

    def test_get_prints_ledger_rule_or_field(self):
        self.write(make_ledger(rule()))
        code, out, _ = self.cli("get")
        self.assertEqual(out, self.path.read_text(encoding="utf-8"))
        code, out, _ = self.cli("get", "py-err-001")
        self.assertEqual(miniyaml.loads(out), rule())
        self.assertEqual(self.cli("get", "py-err-001", "decision.date")[1], "2026-11-08\n")
        self.assertEqual(self.cli("get", "py-err-001", "detection.baseline")[1], "3\n")
        self.assertEqual(self.cli("get", "py-err-001", "scope.paths")[1], "- \"src/**\"\n")
        code, _, err = self.cli("get", "py-no-001")
        self.assertEqual((code, err), (1, "py-no-001: not in the ledger\n"))

    def test_set_creates_the_ledger_from_a_rule_file_then_updates_it(self):
        fields = {k: v for k, v in rule().items() if k not in ("id", "decision", "history", "status", "version")}
        rule_file = self.dir / "rule.yaml"
        rule_file.write_text(miniyaml.dumps(fields), encoding="utf-8")
        code, out, err = self.cli("set", "py-err-001", "accepted", "--note", "yes please", "--date", "2026-11-08", "--rule", str(rule_file))
        self.assertEqual((code, out, err), (0, "recorded py-err-001: accepted\n", ""))
        data = ledger.load(self.path)
        self.assertEqual(data["rules"][0]["decision"], {"date": "2026-11-08", "note": "yes please"})
        code, _, err = self.cli("set", "py-err-001", "deferred", "--date", "2026-11-09", "--revisit-after", "2027-03-01")
        self.assertEqual((code, err), (0, ""))
        entry = ledger.load(self.path)["rules"][0]
        self.assertEqual(entry["status"], "deferred")
        self.assertEqual(entry["decision"], {"date": "2026-11-09", "revisit_after": "2027-03-01"})
        self.assertEqual([h["summary"] for h in entry["history"]], ["added as accepted", "status accepted -> deferred"])

    def test_set_with_a_bad_value_changes_nothing(self):
        self.write(make_ledger(rule()))
        before = self.path.read_bytes()
        for argv, fragment in (
            (("set", "py-err-001", "done"), "status: 'done' is not one of"),
            (("set", "py-err-001", "deferred"), "revisit_after: required field is missing"),
            (("set", "py-err-001", "accepted", "--date", "2026-2-3"), "decision.date: '2026-2-3' is not a valid date"),
            (("set", "py-err-001", "accepted", "--note", "n" * 601), "decision.note: 601 characters, limit is 600"),
            (("set", "py-no-001", "accepted"), "not in the ledger; add it with --rule"),
        ):
            with self.subTest(argv=argv):
                code, out, err = self.cli(*argv)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(fragment, err)
                self.assertEqual(self.path.read_bytes(), before)

    def test_set_refuses_to_edit_a_ledger_that_is_already_invalid(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text(miniyaml.dumps(samples.v0_ledger()), encoding="utf-8")
        code, _, err = self.cli("set", "py-err-001", "accepted")
        self.assertEqual(code, 1)
        self.assertIn("migrate an older version first", err)

    def test_set_rejects_a_rule_file_that_is_not_a_mapping(self):
        rule_file = self.dir / "list.yaml"
        rule_file.write_text("- a\n", encoding="utf-8")
        code, _, err = self.cli("set", "py-new-001", "accepted", "--rule", str(rule_file))
        self.assertEqual(code, 1)
        self.assertIn("expected one mapping", err)


class Subprocess(TempTree):
    """The real command, run the way the skill will run it."""

    def test_script_runs_end_to_end(self):
        path = self.root / "ledger.yaml"
        path.write_text(ledger.dumps(make_ledger(rule())), encoding="utf-8")
        result = self.run_script("ledger.py", "--file", str(path), "validate")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "ok: 1 rules\n", ""))
        path.write_text(ledger.dumps(make_ledger(rule(sources=[]))), encoding="utf-8")
        result = self.run_script("ledger.py", "--file", str(path), "validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn("sources: needs at least 1 item(s), has 0", result.stderr)

    def test_default_path_is_the_ledger_dir_under_the_working_directory(self):
        ledger_dir = self.root / _config.LEDGER_DIR
        ledger_dir.mkdir()
        (ledger_dir / "rules.yaml").write_text(ledger.dumps(make_ledger()), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-B", str(self.skill / "scripts" / "ledger.py"), "validate"],
            capture_output=True, text=True, cwd=self.root,
        )
        self.assertEqual((result.returncode, result.stdout), (0, "ok: 0 rules\n"))


class SchemaFile(unittest.TestCase):
    def test_every_keyword_in_the_schema_is_one_schemalite_enforces(self):
        def nodes(schema):
            yield schema
            for key in ("properties", "$defs"):
                for child in schema.get(key, {}).values():
                    yield from nodes(child)
            for key in ("items", "additionalProperties"):
                if isinstance(schema.get(key), dict):
                    yield from nodes(schema[key])

        schema = json.loads(ledger.SCHEMA_PATH.read_text(encoding="utf-8"))
        for node in nodes(schema):
            self.assertLessEqual(set(node) - schemalite.SUPPORTED, set(), node)


if __name__ == "__main__":
    unittest.main()
