"""The decision-counts file: what it holds, that it is only shown until the user approves the write, and that it is local.

Decisions are recorded with the real ledger.py command and the file is made by export_counts.py as a command; the
expected numbers are the ones the recorded decisions add up to, counted here by hand.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
import unittest

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import auditrun
import ledger
from exportcli import CliCase, instructed, judged
from helpers import SKILL
from samples import counts, ledger as make_ledger, rule

CATALOG = SKILL / "assets" / "catalog"
DEFAULT_OUT = f"{_config.LEDGER_DIR}/counts.json"
ALLOWED_KEYS = {"catalog_version", "counts_format", "exported", "ledger_schema", "other_rules", "rules"}
ROW_KEYS = {"accepted", "deferred", "deviations", "id", "skipped"}
AGGREGATE_KEYS = {"accepted", "deferred", "deviations", "rules", "skipped"}


class CountsCase(CliCase):
    def decide(self, rule_id, status, *extra, date="2026-11-10"):
        done = self.cli("ledger.py", "--file", str(self.root / ledger.DEFAULT_FILE), "set", rule_id, status, "--date", date, *extra)
        self.assertEqual(done.returncode, 0, done.stderr)

    def from_catalog(self, name, tier, *extra):
        return ["--from-catalog", str(CATALOG / name), "--tier", tier, *extra]

    def record_session(self):
        """Seven decisions on three catalog rules; the numbers they add up to are in EXPECTED_ROWS."""
        self.decide("py-dead-001", "accepted", *self.from_catalog("python.yaml", "instructed", "--baseline", "4"))
        self.decide("py-dead-001", "deferred", "--revisit-after", "2027-01-01", date="2026-11-11")
        self.decide("py-dead-001", "accepted", date="2026-11-12")
        self.decide("py-sql-001", "skipped", *self.from_catalog("python.yaml", "instructed", "--baseline", "1"), "--deviation", "we keep our convention")
        self.decide("agent-test-001", "skipped", *self.from_catalog("llm-review.yaml", "advisory"))
        self.decide("agent-test-002", "accepted", *self.from_catalog("llm-review.yaml", "advisory"))
        self.decide("agent-test-002", "skipped", date="2026-11-11")

    def counts(self, *args):
        return self.cli("export_counts.py", "--repo", str(self.root), "--date", "2026-11-19", *args)

    def written(self, name=DEFAULT_OUT):
        return json.loads(self.read(name))


EXPECTED_ROWS = [
    {"id": "agent-test-001", "accepted": 0, "skipped": 1, "deferred": 0, "deviations": 0},
    {"id": "agent-test-002", "accepted": 1, "skipped": 1, "deferred": 0, "deviations": 0},
    {"id": "py-dead-001", "accepted": 2, "skipped": 0, "deferred": 1, "deviations": 0},
    {"id": "py-sql-001", "accepted": 0, "skipped": 1, "deferred": 0, "deviations": 1},
]
NO_OTHER = {"rules": 0, "accepted": 0, "skipped": 0, "deferred": 0, "deviations": 0}


class WhatTheFileHolds(CountsCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_one_row_per_catalog_rule_with_the_counts_of_the_recorded_decisions(self):
        self.record_session()
        done = self.counts("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = self.written()
        self.assertEqual(data["rules"], EXPECTED_ROWS)
        self.assertEqual(data["other_rules"], NO_OTHER)
        self.assertEqual(data["exported"], "2026-11-19")
        self.assertEqual(data["ledger_schema"], 5)
        self.assertEqual(data["counts_format"], 1)
        self.assertRegex(data["catalog_version"], r"^[0-9a-f]{12}$")
        self.assertEqual(set(data), ALLOWED_KEYS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_date_is_today_and_has_no_time(self):
        self.record_session()
        before = datetime.date.today()
        done = self.cli("export_counts.py", "--repo", str(self.root), "--write")
        after = datetime.date.today()
        self.assertEqual(done.returncode, 0, done.stderr)
        exported = self.written()["exported"]
        self.assertRegex(exported, r"^\d{4}-\d{2}-\d{2}$")
        self.assertIn(exported, {before.isoformat(), after.isoformat()})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_ledger_exports_a_valid_empty_file(self):
        self.put_ledger(make_ledger())
        done = self.counts("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = self.written()
        self.assertEqual(data["rules"], [])
        self.assertEqual(data["other_rules"], NO_OTHER)
        self.assertEqual(set(data), ALLOWED_KEYS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_that_was_only_proposed_has_no_row(self):
        proposed = {k: v for k, v in rule(id="py-dead-001").items() if k not in ("decision", "counts", "history")}
        self.put_ledger(make_ledger(proposed | {"status": "proposed"}, rule(id="py-sql-001")))
        self.counts("--write")
        self.assertEqual(self.written()["rules"], [{"id": "py-sql-001", "accepted": 1, "skipped": 0, "deferred": 0, "deviations": 0}])
        self.assertEqual(self.written()["other_rules"], NO_OTHER)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rules_that_are_not_in_the_catalog_are_one_aggregate_and_are_not_named(self):
        self.put_ledger(make_ledger(
            instructed("acme-billing-001", counts=counts(accepted=1)),
            instructed("acme-orders-001", counts=counts(accepted=2, skipped=1, deviations=1),
                       history=[{"date": "2026-11-08", "summary": "added as accepted"}, {"date": "2026-11-09", "summary": "status accepted -> skipped (deviation)"}, {"date": "2026-11-10", "summary": "status skipped (deviation) -> accepted"}, {"date": "2026-11-11", "summary": "status accepted -> accepted"}]),
        ))
        done = self.counts("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = self.written()
        self.assertEqual(data["rules"], [])
        self.assertEqual(data["other_rules"], {"rules": 2, "accepted": 3, "skipped": 1, "deferred": 0, "deviations": 1})
        self.assertNotIn(b"acme", self.read(DEFAULT_OUT))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_catalog_version_changes_when_a_catalog_rule_changes(self):
        self.record_session()
        copy = self.scratch / "skill-copy"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))

        def catalog_version():
            done = subprocess.run(
                [sys.executable, "-B", str(copy / "scripts" / "export_counts.py"), "--repo", str(self.root), "--date", "2026-11-19"],
                capture_output=True, text=True,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            return json.loads(done.stdout)["catalog_version"]

        before = catalog_version()
        self.assertEqual(catalog_version(), before)
        python = copy / "assets" / "catalog" / "python.yaml"
        text = python.read_text(encoding="utf-8")
        python.write_text(re.sub(r"  version: (\d+)", lambda m: f"  version: {int(m.group(1)) + 1}", text, count=1), encoding="utf-8")
        self.assertNotEqual(catalog_version(), before)


class AnUnreadableCatalog(CountsCase):
    """The catalog digest is a convenience: a broken catalog file must not stop the export or change the rest of it."""

    def export_with_catalog_edit(self, name, edit):
        self.record_session()
        copy = self.scratch / "skill-copy"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        path = copy / "assets" / "catalog" / name
        path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
        return subprocess.run(
            [sys.executable, "-B", str(copy / "scripts" / "export_counts.py"), "--repo", str(self.root), "--date", "2026-11-19"],
            capture_output=True, text=True,
        )

    def assert_unknown_and_rest_intact(self, done, named):
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(data["catalog_version"], "unknown")
        self.assertEqual(data["rules"], EXPECTED_ROWS)
        self.assertEqual(data["other_rules"], NO_OTHER)
        self.assertEqual(data["exported"], "2026-11-19")
        self.assertEqual(data["ledger_schema"], 5)
        self.assertEqual(set(data), ALLOWED_KEYS)
        note = [line for line in done.stderr.splitlines() if line.startswith("note:")]
        self.assertEqual(len(note), 1, done.stderr)
        self.assertIn(named, note[0])
        self.assertNotIn(str(self.scratch), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_catalog_file_that_is_not_valid_yaml_gives_unknown_and_the_export_still_succeeds(self):
        done = self.export_with_catalog_edit("typescript.yaml", lambda text: "language: [unclosed\n  - : :\n\t{{{\n")
        self.assert_unknown_and_rest_intact(done, "typescript.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_catalog_entry_with_no_version_gives_unknown_and_the_export_still_succeeds(self):
        done = self.export_with_catalog_edit("python.yaml", lambda text: re.sub(r"\n +version: \d+", "", text, count=1))
        self.assert_unknown_and_rest_intact(done, "python.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_rules_of_an_unreadable_catalog_file_are_folded_into_other_rules_and_not_named(self):
        done = self.export_with_catalog_edit("python.yaml", lambda text: "language: [unclosed\n  - : :\n\t{{{\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(data["catalog_version"], "unknown")
        self.assertEqual(data["rules"], EXPECTED_ROWS[:2])
        self.assertEqual(data["other_rules"], {"rules": 2, "accepted": 2, "skipped": 1, "deferred": 1, "deviations": 1})
        self.assertNotIn("py-dead", done.stdout)
        self.assertNotIn("py-sql", done.stdout)
        note = [line for line in done.stderr.splitlines() if line.startswith("note:")]
        self.assertEqual(len(note), 1, done.stderr)
        self.assertIn("python.yaml", note[0])


def catalog_pairs(folder):
    """Every `id@version` of the catalog files in folder, read with a regular expression and not by the script's parser:
    an entry starts at `- id: X` and its `version: N` sits one level in."""
    found = []
    for path in sorted(folder.glob("*.yaml")):
        entry, indent = None, ""
        for line in path.read_text(encoding="utf-8").splitlines():
            start = re.match(r"^(\s*)- id:\s+(\S+)\s*$", line)
            if start:
                indent, entry = start.group(1), start.group(2)
                continue
            version = re.match(rf"^{indent}  version:\s+(\d+)\s*$", line)
            if version and entry:
                found.append(f"{entry}@{version.group(1)}")
                entry = None
    return found


class TheCatalogDigest(CountsCase):
    def export_with_skill_copy(self, edit=None):
        if not (self.root / ledger.DEFAULT_FILE).exists():
            self.record_session()
        copy = self.scratch / f"skill-copy-{len(list(self.scratch.glob('skill-copy-*')))}"
        shutil.copytree(SKILL, copy, ignore=shutil.ignore_patterns("__pycache__"))
        if edit:
            edit(copy)
        return copy, subprocess.run(
            [sys.executable, "-B", str(copy / "scripts" / "export_counts.py"), "--repo", str(self.root), "--date", "2026-11-19"],
            capture_output=True, text=True,
        )

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_is_the_first_12_hex_digits_of_sha256_over_the_sorted_id_at_version_lines_joined_by_newlines(self):
        pairs = catalog_pairs(CATALOG)
        self.assertGreater(len(pairs), 50)
        expected = hashlib.sha256("\n".join(sorted(pairs)).encode("utf-8")).hexdigest()[:12]
        self.record_session()
        done = self.counts()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["catalog_version"], expected)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_order_of_entries_in_a_catalog_file_does_not_change_it(self):
        def reverse_entries(copy):
            path = copy / "assets" / "catalog" / "llm-review.yaml"
            head, *entries = path.read_text(encoding="utf-8").split("\n- id:")
            self.assertGreater(len(entries), 2)
            path.write_text(head + "".join("\n- id:" + entry.rstrip("\n") for entry in reversed(entries)) + "\n", encoding="utf-8")

        _, same = self.export_with_skill_copy()
        _, reordered = self.export_with_skill_copy(reverse_entries)
        self.assertEqual(same.returncode, 0, same.stderr)
        self.assertEqual(reordered.returncode, 0, reordered.stderr)
        self.assertEqual(json.loads(reordered.stdout)["catalog_version"], json.loads(same.stdout)["catalog_version"])
        self.assertEqual(json.loads(reordered.stdout)["rules"], EXPECTED_ROWS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_catalog_folder_gives_unknown_and_the_rules_are_not_named(self):
        _, done = self.export_with_skill_copy(lambda copy: shutil.rmtree(copy / "assets" / "catalog"))
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertEqual(data["catalog_version"], "unknown")
        self.assertEqual(data["rules"], [])
        self.assertEqual(data["other_rules"], {"rules": 4, "accepted": 3, "skipped": 3, "deferred": 1, "deviations": 1})
        self.assertEqual(len([line for line in done.stderr.splitlines() if line.startswith("note:")]), 1, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_catalog_folder_with_no_catalog_file_gives_unknown_too(self):
        def empty_it(copy):
            for path in (copy / "assets" / "catalog").glob("*.yaml"):
                path.unlink()

        _, done = self.export_with_skill_copy(empty_it)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["catalog_version"], "unknown")
        self.assertIn("note: catalog_version is written as unknown", done.stderr)


class TheRowsAreSortedByIdWhateverOrderTheLedgerFileHas(CountsCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_rows_come_out_sorted_from_a_ledger_whose_rules_are_in_reverse_order(self):
        self.record_session()
        path = self.root / ledger.DEFAULT_FILE
        lines = path.read_text().split("\n")
        start = lines.index("rules:") + 1
        end = next(i for i in range(start, len(lines)) if lines[i] and not lines[i].startswith(" "))
        items, current = [], []
        for line in lines[start:end]:
            if line.startswith("  - ") and current:
                items.append(current)
                current = []
            current.append(line)
        items.append(current)
        order = [next(l for l in item if l.lstrip(" -").startswith("id:")).split(":")[1].strip() for item in items]
        self.assertEqual(order, sorted(order))
        reversed_text = lines[:start] + [line for item in reversed(items) for line in item] + lines[end:]
        path.write_text("\n".join(reversed_text))
        shown = [next(l for l in item if l.lstrip(" -").startswith("id:")).split(":")[1].strip() for item in reversed(items)]
        self.assertNotEqual(shown, sorted(shown), "the control: the file really is out of order")
        done = self.counts()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([row["id"] for row in json.loads(done.stdout)["rules"]], sorted(order))
        self.assertEqual(json.loads(done.stdout)["rules"], EXPECTED_ROWS)


class TheDate(CountsCase):
    def counts(self, *args):
        return self.cli("export_counts.py", "--repo", str(self.root), *args)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_day_that_is_not_a_real_day_written_year_month_day_is_refused_and_nothing_is_written(self):
        self.record_session()
        for bad in ("2026-02-30", "2026-13-01", "20261119", "2026-1-19", "tomorrow", "2026-11-19T00:00", " 2026-11-19", "\uff12\uff10\uff12\uff16-\uff11\uff11-\uff11\uff19", "2026/11/19"):
            with self.subTest(bad):
                done = self.cli("export_counts.py", "--repo", str(self.root), "--date", bad, "--write")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(b"refused: --date", done.stderr)
                self.assertIn(b"YYYY-MM-DD", done.stderr)
                self.assertEqual(done.stdout, b"")
                self.assertFalse(self.exists(DEFAULT_OUT))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_real_day_is_written_as_given(self):
        self.record_session()
        for good in ("2026-02-28", "2024-02-29", "2026-12-31"):
            with self.subTest(good):
                done = self.counts("--date", good)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout)["exported"], good)


class OnlyShownUntilApproved(CountsCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_dry_run_prints_the_exact_file_and_writes_nothing(self):
        self.record_session()
        shown = self.counts()
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertFalse(self.exists(DEFAULT_OUT))
        self.assertIn(b"dry run", shown.stderr)
        self.counts("--write")
        self.assertEqual(shown.stdout, self.read(DEFAULT_OUT))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_writing_says_where_and_tells_the_user_to_read_it_and_share_it_by_hand(self):
        self.record_session()
        done = self.counts("--write")
        out = (done.stdout + done.stderr).decode().lower()
        self.assertIn(str(self.root / DEFAULT_OUT).lower(), out)
        self.assertIn("read it", out)
        self.assertIn("share it by hand", out)
        self.assertIn("never sends it", out)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_out_writes_where_asked_and_nothing_else(self):
        self.record_session()
        target = self.root / "shared-counts.json"
        done = self.counts("--write", "--out", str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(target.read_text())["rules"], EXPECTED_ROWS)
        self.assertFalse(self.exists(DEFAULT_OUT))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_directory_or_symlink_is_not_overwritten(self):
        self.record_session()
        (self.root / "adir").mkdir()
        (self.root / "real.txt").write_text("keep me")
        (self.root / "link.json").symlink_to(self.root / "real.txt")
        for target in ("adir", "link.json"):
            with self.subTest(target):
                done = self.counts("--write", "--out", str(self.root / target))
                self.assertEqual(done.returncode, 1)
                self.assertIn(b"refused:", done.stderr)
        self.assertEqual((self.root / "real.txt").read_text(), "keep me")


class Refusals(CountsCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_ledger_is_refused(self):
        done = self.counts("--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"refused:", done.stderr)
        self.assertFalse(self.exists(DEFAULT_OUT))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_older_ledger_format_is_refused_with_the_migrate_message(self):
        self.put_ledger(make_ledger(instructed("py-flow-001")))
        path = self.root / ledger.DEFAULT_FILE
        path.write_text(path.read_text().replace(_config.SCHEMA_FORMAT, _config.SCHEMA_FORMAT.replace("@5", "@4")))
        done = self.counts("--write")
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"migrate an older version first", done.stderr)
        self.assertFalse(self.exists(DEFAULT_OUT))


class Local(CountsCase):
    """No network call and no started program, whatever the script catches: the interpreter's audit hook ends the run."""

    def audited(self, script, *args, allow_programs=()):
        return auditrun.run(SKILL / "scripts" / script, "--repo", str(self.root), *args, allow_programs=allow_programs)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counts_export_makes_no_network_call_and_starts_no_program(self):
        self.record_session()
        for args in (("--date", "2026-11-19"), ("--date", "2026-11-19", "--write")):
            with self.subTest(args):
                done = self.audited("export_counts.py", *args)
                self.assertEqual(done.process.returncode, 0, done.process.stderr)
                self.assertNotIn(b"AUDIT-FORBIDDEN", done.process.stderr)
        self.assertEqual(self.written()["rules"], EXPECTED_ROWS)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_agents_md_export_makes_no_network_call_and_starts_no_program(self):
        self.put_ledger(make_ledger(rule(id="py-err-001"), judged()))
        # the redundancy note starts ruff, and git to list the files; nothing else, and no socket
        done = self.audited("export.py", "--include-model-judged", "agent-test-001", "--write", allow_programs=("ruff", "git"))
        self.assertEqual(done.process.returncode, 0, done.process.stderr)
        self.assertIn(b"agent-test-001", self.read("AGENTS.md"))


if __name__ == "__main__":
    unittest.main()
