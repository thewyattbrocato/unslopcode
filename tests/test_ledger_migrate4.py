"""The rules@3 to rules@4 migration: a rule that rests only on a repository's own practice gets the repo-convention grade.

Rules@3 graded such a rule E5, the grade of a contested catalog rule. Rules@4 has the grade RC for it and refuses E5
there. Every test runs the real `ledger.py` command on a real file, and the golden texts are written by hand, so the
migration is held to the file a user should get, not to itself.

Every test here is agent-written.
"""
import contextlib
import io
import os
import tempfile
import time
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import ledger
import miniyaml
import samples

PREFIX = _config.SCHEMA_FORMAT.rsplit("@", 1)[0]

# A rules@3 ledger as the previous release wrote it. py-conv-function-case-001 came from conventions.py and was graded
# E5; ts-fn-001 is a contested catalog rule, also E5, and must keep it; py-err-001 is a plain catalog rule; py-mixed-001
# rests on a doc and on the repository's practice together, so it is not a repo-convention rule and keeps its grade.
GOLDEN_V3 = """\
format: __PREFIX__@3
budget:
  instructed_max: 15
  proposals_per_session: 5
export:
  targets:
    - agents-md
packs: []
rules:
  - id: py-conv-function-case-001
    title: "Python code names functions in one letter case"
    status: accepted
    counts:
      accepted: 1
      deferred: 0
      deviations: 0
      skipped: 0
    decision:
      date: "2026-11-18"
      note: "yes, keep it"
    detection:
      baseline: 5
      last_count: 5
      method: script
      ref: "conventions.py py-conv-function-case-001"
    evidence_grade: E5
    history:
      - date: "2026-11-18"
        summary: "added as accepted"
    instruction: "Write Python function names in snake_case."
    last_verified: "2026-11-18"
    origin: repo
    rationale: "This records how consistent the practice is here, not that it is good. 45 of 50 sites do this."
    scope:
      languages:
        - python
      paths:
        - "**"
    severity: low
    sources:
      - kind: repo-convention
        note: "consistent in this repo: its consistency here, not evidence that the practice is good."
        ref: "45 of 50 sites in this repository"
    tier: instructed
    version: 1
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
    detection:
      method: ruff
      ref: S110
    evidence_grade: E3
    history:
      - date: "2026-11-08"
        summary: "added as accepted"
    instruction: "Never leave an except block empty; handle, re-raise, or log the error with context."
    last_verified: "2026-11-07"
    origin: built-in
    rationale: "Silent failures make a failed load look like success."
    scope:
      paths:
        - "src/**"
    severity: high
    sources:
      - kind: tool-rule
        ref: "ruff S110 try-except-pass"
        url: "https://docs.astral.sh/ruff/rules/try-except-pass/"
    tier: enforced
    version: 1
  - id: py-mixed-001
    title: "Keep handlers short"
    status: proposed
    detection:
      method: script
      ref: checks/handlers.py
    evidence_grade: E3
    instruction: "Keep request handlers under 40 lines."
    last_verified: "2026-11-07"
    origin: repo
    rationale: "A doc says so and so does the repository."
    scope:
      paths:
        - "src/**"
    severity: low
    sources:
      - kind: doc
        ref: "a public style note"
        url: "https://example.com/style"
      - kind: repo-convention
        ref: "handlers in src/"
    tier: instructed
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
  overrides: {}
""".replace("__PREFIX__", PREFIX)

SOURCE_LINES = ('      - kind: repo-convention\n        note: "consistent in this repo: its consistency here, not evidence that the practice is good."\n'
                '        ref: "45 of 50 sites in this repository"\n')

# The same ledger after `migrate`: the format line, and the grade of the first rule. Nothing else moves.
GOLDEN_V4 = GOLDEN_V3.replace("@3\n", "@5\n", 1).replace("    evidence_grade: E5\n    history:\n      - date: \"2026-11-18\"",
                                                           "    evidence_grade: RC\n    history:\n      - date: \"2026-11-18\"", 1)


def run_cli(path, *argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ledger.main(["--file", str(path), *argv])
    return code, out.getvalue(), err.getvalue()


class Migrate4(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.path.parent.mkdir()
        self.path.write_text(GOLDEN_V3, encoding="utf-8")

    def cli(self, *argv):
        return run_cli(self.path, *argv)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_goldens_are_what_they_say_they_are(self):
        self.assertEqual(_config.SCHEMA_FORMAT, f"{PREFIX}@5", "the format this tool writes")
        old, new = ledger.parse(GOLDEN_V3), ledger.parse(GOLDEN_V4)
        self.assertNotEqual(ledger.validate(old), [])
        self.assertEqual(ledger.validate(new), [])
        self.assertEqual(ledger.dumps(old), GOLDEN_V3)
        self.assertEqual(ledger.dumps(new), GOLDEN_V4)
        self.assertEqual(GOLDEN_V3.count("evidence_grade: E5"), 2)
        self.assertEqual(GOLDEN_V4.count("evidence_grade: E5"), 1)
        self.assertEqual(GOLDEN_V4.count("evidence_grade: RC"), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_migrating_the_golden_v3_ledger_gives_exactly_the_golden_v4_text(self):
        code, out, err = self.cli("migrate")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.path.read_text(encoding="utf-8"), GOLDEN_V4)
        self.assertTrue(out.endswith("migrated: rules@3 -> rules@4, rules@4 -> rules@5\n"), out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_says_which_rule_it_regraded_and_that_the_other_rules_are_left_alone(self):
        code, out, _ = self.cli("migrate")
        self.assertEqual(code, 0)
        self.assertIn("changed rules[0] (py-conv-function-case-001).evidence_grade: E5 -> RC", out)
        for left_alone in ("py-err-001", "py-mixed-001", "ts-fn-001"):
            self.assertNotIn(left_alone, out)
        self.assertEqual(len([line for line in out.splitlines() if line.startswith("changed ")]), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_unrelated_rules_and_every_other_field_are_untouched(self):
        before = ledger.parse(GOLDEN_V3)
        self.cli("migrate")
        after = ledger.load(self.path)
        for key in ("school", "budget", "export", "packs"):
            self.assertEqual(after[key], before[key], key)
        self.assertEqual([r["id"] for r in after["rules"]], [r["id"] for r in before["rules"]])
        by_id = {r["id"]: r for r in before["rules"]}
        for rule in after["rules"]:
            expected = dict(by_id[rule["id"]])
            if rule["id"] == "py-conv-function-case-001":
                expected["evidence_grade"] = "RC"
            self.assertEqual(rule, expected, rule["id"])
        self.assertEqual(after["rules"][0]["counts"], before["rules"][0]["counts"])
        self.assertEqual(after["rules"][0]["decision"], before["rules"][0]["decision"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_regraded_rule_does_not_gain_a_corroboration_it_never_recorded(self):
        self.cli("migrate")
        self.assertNotIn("corroboration", ledger.load(self.path)["rules"][0])
        self.assertEqual(self.cli("validate"), (0, "ok: 4 rules\n", ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_migrated_ledger_reads_back_through_get(self):
        self.cli("migrate")
        self.assertEqual(self.cli("get", "py-conv-function-case-001", "evidence_grade"), (0, "RC\n", ""))
        self.assertEqual(self.cli("get", "ts-fn-001", "evidence_grade"), (0, "E5\n", ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_run_changes_nothing(self):
        self.cli("migrate")
        done = self.path.read_bytes()
        os.utime(self.path, (1, 1))
        code, out, err = self.cli("migrate")
        self.assertEqual((code, out, err), (0, f"already at {_config.SCHEMA_FORMAT}; nothing to do\n", ""))
        self.assertEqual(self.path.read_bytes(), done)
        self.assertEqual(os.stat(self.path).st_mtime, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_dry_run_prints_the_diff_and_the_would_lines_and_writes_nothing(self):
        before = self.path.read_bytes()
        code, out, _ = self.cli("migrate", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn("-    evidence_grade: E5\n", out)
        self.assertIn("+    evidence_grade: RC\n", out)
        self.assertIn("would change rules[0] (py-conv-function-case-001).evidence_grade: E5 -> RC", out)
        self.assertFalse([line for line in out.splitlines() if line.startswith(("changed ", "added "))])
        self.assertTrue(out.endswith("would migrate: rules@3 -> rules@4, rules@4 -> rules@5\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rules_3_ledger_is_refused_by_every_other_command_until_it_is_migrated(self):
        for argv in (("validate",), ("get",), ("set", "py-err-001", "skipped")):
            with self.subTest(argv):
                code, out, err = self.cli(*argv)
                self.assertEqual(code, 1)
                self.assertIn("migrate an older version first", err)
                self.assertEqual(self.path.read_text(encoding="utf-8"), GOLDEN_V3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_newer_format_is_refused_and_the_file_is_left_alone(self):
        newer = GOLDEN_V3.replace("@3\n", "@6\n", 1)
        self.path.write_text(newer, encoding="utf-8")
        for argv in (("migrate",), ("migrate", "--dry-run")):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("rules@6 is newer than this tool's rules@5", err)
            self.assertEqual(self.path.read_text(encoding="utf-8"), newer)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_format_number_written_with_a_leading_zero_is_refused_not_read_as_a_number(self):
        for number in ("01", "001", "05"):
            odd = GOLDEN_V3.replace("@3\n", f"@{number}\n", 1)
            self.path.write_text(odd, encoding="utf-8")
            for argv in (("migrate",), ("migrate", "--dry-run")):
                with self.subTest(number=number, argv=argv):
                    code, out, err = self.cli(*argv)
                    self.assertEqual((code, out), (1, ""))
                    self.assertEqual(err, f"format: '{PREFIX}@{number}' is not a ledger format this tool knows\n")
                    self.assertEqual(self.path.read_text(encoding="utf-8"), odd)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_validate_says_a_newer_format_is_newer_and_does_not_tell_the_user_to_migrate(self):
        for number in ("6", "10", "99999999999999999999"):
            data = samples.ledger(samples.rule())
            data["format"] = f"{PREFIX}@{number}"
            self.path.write_text(miniyaml.dumps(data), encoding="utf-8")
            with self.subTest(number=number):
                code, out, err = self.cli("validate")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"format: '{PREFIX}@{number}' is newer than this tool's rules@5\n")
                self.assertNotIn("migrate", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_format_number_of_thousands_of_digits_reads_as_newer_whatever_the_interpreter(self):
        data = samples.ledger(samples.rule())
        digits = "9" * 5000
        data["format"] = f"{PREFIX}@{digits}"
        self.path.write_text(miniyaml.dumps(data), encoding="utf-8")
        expected = {
            ("validate",): f"format: '{data['format']}' is newer than this tool's rules@5\n",
            ("migrate",): f"format: rules@{digits} is newer than this tool's rules@5\n",
            ("migrate", "--dry-run"): f"format: rules@{digits} is newer than this tool's rules@5\n",
        }
        for argv, message in expected.items():
            with self.subTest(argv):
                code, out, err = self.cli(*argv)
                self.assertEqual((code, out, err), (1, "", message))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_validate_does_not_send_a_malformed_format_number_to_migrate(self):
        for number in ("01", "05", "x"):
            data = samples.ledger(samples.rule())
            data["format"] = f"{PREFIX}@{number}"
            self.path.write_text(miniyaml.dumps(data), encoding="utf-8")
            with self.subTest(number=number):
                code, out, err = self.cli("validate")
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(err, f"format: '{PREFIX}@{number}' is not '{_config.SCHEMA_FORMAT}'\n")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_older_format_is_carried_to_rules_4_in_one_run(self):
        data = ledger.parse(GOLDEN_V3)
        for rule in data["rules"]:
            rule.pop("counts", None)
        data["format"] = f"{PREFIX}@2"
        migrated, steps = ledger.migrate(data)
        self.assertEqual(steps, ["rules@2 -> rules@3", "rules@3 -> rules@4", "rules@4 -> rules@5"])
        self.assertEqual(migrated["format"], _config.SCHEMA_FORMAT)
        self.assertEqual({r["id"]: r["evidence_grade"] for r in migrated["rules"]},
                         {"py-conv-function-case-001": "RC", "py-err-001": "E3", "py-mixed-001": "E3", "ts-fn-001": "E5"})
        self.assertEqual(ledger.validate(migrated), [])


class OtherOldGrades(unittest.TestCase):
    """A rule whose only sources are repo-convention is regraded whatever E grade it carried; the rest never are."""

    def migrated(self, **fields):
        data = samples.ledger(samples.rule(**fields))
        data["format"] = f"{PREFIX}@3"
        done, steps = ledger.migrate(data)
        return done["rules"][0], steps

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_repo_convention_rule_with_any_e_grade_becomes_rc_and_the_old_grade_is_in_the_note(self):
        for grade in ("E1", "E2", "E3", "E4", "E5"):
            with self.subTest(grade):
                notes = []
                data = samples.ledger(samples.rule(sources=[{"kind": "repo-convention", "ref": "x"}], evidence_grade=grade, origin="repo"))
                data["format"] = f"{PREFIX}@3"
                done, _ = ledger.migrate(data, notes)
                self.assertEqual(done["rules"][0]["evidence_grade"], "RC")
                self.assertEqual(notes, [f"rules[0] (py-err-001).evidence_grade: {grade} -> RC"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rules_that_are_not_only_a_repo_convention_keep_their_grade(self):
        keep = [
            dict(sources=[{"kind": "doc", "ref": "a", "url": "https://example.com/a"}, {"kind": "repo-convention", "ref": "x"}]),
            dict(sources=[{"kind": "tool-rule", "ref": "ruff S110"}]),
            dict(sources=[{"kind": "repo-convention", "ref": "x"}], contested={"positions": ["a", "b"], "chosen": "a"}, evidence_grade="E5"),
        ]
        for fields in keep:
            with self.subTest(fields["sources"][0]["kind"] + (" contested" if "contested" in fields else "")):
                rule, _ = self.migrated(**fields)
                self.assertEqual(rule["evidence_grade"], fields.get("evidence_grade", "E3"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_rc_already_in_a_rules_3_file_is_left_as_it_is(self):
        notes = []
        data = samples.ledger(samples.rule(sources=[{"kind": "repo-convention", "ref": "x"}], evidence_grade="RC", origin="repo"))
        data["format"] = f"{PREFIX}@3"
        done, _ = ledger.migrate(data, notes)
        self.assertEqual((done["rules"][0]["evidence_grade"], notes), ("RC", []))


class HostileLedgers(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.path = self.dir / _config.LEDGER_DIR / "rules.yaml"
        self.path.parent.mkdir()

    def cli(self, *argv, path=None):
        return run_cli(path or self.path, *argv)

    def refused(self, text, fragment=None):
        """Both migrate commands refuse `text` with a message, no traceback, and leave the file as it was."""
        self.path.write_text(text, encoding="utf-8")
        for argv in (("migrate",), ("migrate", "--dry-run")):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""), (argv, err))
            self.assertTrue(err.strip())
            if fragment:
                self.assertIn(fragment, err)
            self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_file_is_refused_with_a_message_and_left_alone(self):
        self.refused("format: x\nrules: [unclosed\n  - {\n")
        self.refused("\x00\x01 not a ledger")
        self.refused("")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rules_3_files_with_the_wrong_shapes_end_in_a_message_not_a_traceback(self):
        base = GOLDEN_V3
        shapes = {
            "rules is a number": base.split("rules:\n", 1)[0] + "rules: 5\nschool:" + base.split("\nschool:", 1)[1],
            "sources is a string": base.replace("    sources:\n" + SOURCE_LINES, "    sources: \"x\"\n", 1),
            "a source is a string": base.replace(SOURCE_LINES, "      - plain\n", 1),
            "the grade is a list": base.replace("    evidence_grade: E5\n    history:\n      - date: \"2026-11-18\"",
                                                "    evidence_grade:\n      - E5\n    history:\n      - date: \"2026-11-18\"", 1),
            "a rule is a string": base.replace("  - id: py-err-001\n", "  - just-a-string\n  - id: py-err-001\n", 1),
            "sources is empty": base.replace("    sources:\n" + SOURCE_LINES, "    sources: []\n", 1),
        }
        for name, text in shapes.items():
            with self.subTest(name):
                self.assertNotEqual(text, base)
                self.refused(text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_older_file_whose_rules_are_not_a_list_ends_in_a_message_not_a_traceback(self):
        for older in ("@2", "@1", "@0"):
            with self.subTest(older):
                head, tail = GOLDEN_V3.split("rules:\n", 1)
                self.refused(head.replace("@3\n", older + "\n", 1) + "rules: 5\nschool:" + tail.split("\nschool:", 1)[1], "rules")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_oversized_field_is_refused_by_the_validation_and_the_file_is_left_alone(self):
        text = GOLDEN_V3.replace("not that it is good. 45 of 50 sites do this.", "x" * 2_000_000, 1)
        self.assertGreater(len(text), 2_000_000)
        self.refused(text, "rationale")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_is_a_symlink_is_read_but_never_written_through(self):
        target = self.dir / "elsewhere.yaml"
        target.write_text(GOLDEN_V3, encoding="utf-8")
        link = self.path
        os.symlink(target, link)
        code, out, err = self.cli("migrate")
        self.assertEqual(code, 1)
        self.assertIn("refusing to write through a symlink", err)
        self.assertEqual(target.read_text(encoding="utf-8"), GOLDEN_V3)
        self.assertTrue(link.is_symlink())
        code, out, err = self.cli("migrate", "--dry-run")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("+    evidence_grade: RC\n", out)
        self.assertEqual(target.read_text(encoding="utf-8"), GOLDEN_V3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_directory_that_is_a_symlink_is_never_written_through(self):
        real = self.dir / "real-dir"
        real.mkdir()
        (real / "rules.yaml").write_text(GOLDEN_V3, encoding="utf-8")
        shutil_dir = self.path.parent
        shutil_dir.rmdir()
        os.symlink(real, shutil_dir)
        code, _, err = self.cli("migrate")
        self.assertEqual(code, 1)
        self.assertIn("refusing to write through a symlink", err)
        self.assertEqual((real / "rules.yaml").read_text(encoding="utf-8"), GOLDEN_V3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "file permissions do not stop this user")
    def test_an_unreadable_ledger_is_refused_with_a_message(self):
        self.path.write_text(GOLDEN_V3, encoding="utf-8")
        os.chmod(self.path, 0)
        self.addCleanup(os.chmod, self.path, 0o600)
        for argv in (("migrate",), ("migrate", "--dry-run")):
            code, out, err = self.cli(*argv)
            self.assertEqual((code, out), (1, ""))
            self.assertIn("cannot read the ledger", err)
            self.assertNotIn("Traceback", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_in_place_of_the_ledger_is_refused_with_a_message(self):
        self.path.mkdir()
        code, out, err = self.cli("migrate")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.strip())
        self.assertNotIn("Traceback", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_that_is_not_utf8_is_refused_and_left_alone(self):
        self.path.write_bytes(GOLDEN_V3.encode("utf-8").replace(b"Python code", b"Python \xff\xfe code", 1))
        before = self.path.read_bytes()
        code, out, err = self.cli("migrate")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("not valid UTF-8", err)
        self.assertEqual(self.path.read_bytes(), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_ledger_with_thousands_of_rules_migrates_correctly_in_bounded_time(self):
        count, repo_rules = 1500, set()
        rules = []
        for number in range(count):
            rule_id = f"py-bulk{number % 7}-{number // 7 + 100:03d}"
            if number % 3 == 0:
                rules.append(samples.rule(id=rule_id, status="proposed", tier="instructed", sources=[{"kind": "repo-convention", "ref": f"site {number}"}],
                                          evidence_grade="E5", origin="repo"))
                repo_rules.add(rule_id)
            else:
                rules.append(samples.rule(id=rule_id, status="proposed", tier="instructed"))
            for key in ("decision", "history"):
                rules[-1].pop(key)
            rules[-1]["counts"] = samples.counts()
        self.assertEqual(len({r["id"] for r in rules}), count)
        data = samples.ledger(*rules)
        data["format"] = f"{PREFIX}@3"
        self.path.write_text(ledger.dumps(data), encoding="utf-8")
        started = time.monotonic()
        code, out, err = self.cli("migrate")
        elapsed = time.monotonic() - started
        self.assertEqual((code, err), (0, ""))
        self.assertLess(elapsed, 120)
        after = {r["id"]: r for r in ledger.load(self.path)["rules"]}
        self.assertEqual({i for i, r in after.items() if r["evidence_grade"] == "RC"}, repo_rules)
        self.assertEqual(sum(1 for r in after.values() if r["evidence_grade"] == "E3"), count - len(repo_rules))
        self.assertEqual(len([line for line in out.splitlines() if line.startswith("changed ")]), len(repo_rules))
        self.assertEqual(self.cli("validate")[0], 0)


if __name__ == "__main__":
    unittest.main()
