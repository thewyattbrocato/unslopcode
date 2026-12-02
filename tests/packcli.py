"""Fixtures and a command-line runner for the org-pack tests.

Not a test module: the test_packs_*.py files use it. A pack is written here as literal text built by hand (never by the
code under test), a ledger with ledger.save (the fixture side), and everything under test runs through the command line.
The pack ids come from the built-in catalog: py-err-003 and py-err-004 (instructed), py-err-001 (enforced),
agent-test-001 and agent-doc-001 (model-judged). py-nope-001 has the shape of a rule id and is in no catalog.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Optional, Sequence, Tuple

from exportcli import CliCase, instructed, judged  # first: it puts the skill's scripts on sys.path
import _config
import ledger
from samples import ledger as make_ledger, rule

PACK_FOLDER = Path(_config.LEDGER_DIR) / "packs"
ORG = "org/backend@1.4.0"
OTHER = "org/security@2.0.1"
REASON = "Queries built from strings were behind two incidents."
EARLY = "Prefer early returns over nested conditionals."


def pack_text(name: str = ORG, rules: Sequence[Tuple[str, bool, str]] = (("py-err-003", True, REASON),),
              publisher: str = "Acme Platform Team", version: int = 1, newline: str = "\n") -> str:
    """One pack file written out by hand; strings are quoted with json.dumps, which the YAML subset reads as it is."""
    lines = [f"pack_version: {version}", f"name: {json.dumps(name)}", f"publisher: {json.dumps(publisher)}"]
    if rules:
        lines.append("rules:")
        for rule_id, required, reason in rules:
            lines += [f"  - id: {rule_id}", f"    required: {'true' if required else 'false'}", f"    reason: {json.dumps(reason)}"]
    else:
        lines.append("rules: []")
    return newline.join(lines) + newline


class PackCase(CliCase):
    """A repository folder, a ledger path, and helpers to put packs in the two places the skill reads."""

    def setUp(self):
        super().setUp()
        self.packs = self.root / PACK_FOLDER
        self.user = self.scratch / "user-packs"
        self.today = "2026-11-19"

    def put_pack(self, text, name: str = "org.yaml", folder: Optional[Path] = None) -> Path:
        folder = folder or self.packs
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
        return path

    def ledger_path(self) -> Path:
        return self.root / ledger.DEFAULT_FILE

    def put_rules(self, *rules: dict, **fields) -> None:
        data = make_ledger(*rules)
        if "instructed_max" in fields:
            data["budget"]["instructed_max"] = fields.pop("instructed_max")
        data.update(fields)
        self.put_ledger(data)

    def ledger_bytes(self) -> Optional[bytes]:
        path = self.ledger_path()
        return path.read_bytes() if path.exists() else None

    def ledger_rule(self, rule_id: str) -> dict:
        return ledger.find_rule(ledger.load_valid(self.ledger_path()), rule_id)

    def run_packs(self, *args: str, cwd: Optional[Path] = None, timeout: int = 60) -> subprocess.CompletedProcess:
        return subprocess.run(
            [self.python(), "-B", str(self.script("packs.py")), "--repo", str(self.root), *args],
            capture_output=True, cwd=cwd, timeout=timeout,
        )

    def shown(self, *args: str) -> dict:
        """packs.py --json, which must exit 0."""
        done = self.run_packs("--json", "--date", self.today, *args)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return json.loads(done.stdout)

    def required_ids(self, *args: str) -> list:
        return [entry["id"] for entry in self.shown(*args)["required"]]

    def set_status(self, rule_id: str, status: str, *args: str, date: Optional[str] = None) -> subprocess.CompletedProcess:
        return self.cli("ledger.py", "--file", str(self.ledger_path()), "set", rule_id, status, "--date", date or self.today, *args)

    def waive(self, rule_id: str, *args: str, date: Optional[str] = None) -> subprocess.CompletedProcess:
        return self.cli("ledger.py", "--file", str(self.ledger_path()), "waive", rule_id, "--date", date or self.today, *args)

    def export_on(self, date: Optional[str] = None, *args: str) -> subprocess.CompletedProcess:
        return self.export("--date", date or self.today, *args)

    @staticmethod
    def python() -> str:
        import sys
        return sys.executable

    @staticmethod
    def script(name: str) -> Path:
        from helpers import SKILL
        return SKILL / "scripts" / name


def accepted_instructed(rule_id: str, instruction: Optional[str] = None) -> dict:
    return instructed(rule_id, instruction or f"Instruction for {rule_id}.")


def stderr_of(done: subprocess.CompletedProcess) -> str:
    return done.stderr.decode("utf-8", "replace")


def stdout_of(done: subprocess.CompletedProcess) -> str:
    return done.stdout.decode("utf-8", "replace")


__all__ = ["PackCase", "pack_text", "accepted_instructed", "stderr_of", "stdout_of", "instructed", "judged", "rule",
           "make_ledger", "ORG", "OTHER", "REASON", "EARLY", "PACK_FOLDER"]
