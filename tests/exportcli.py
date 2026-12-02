"""Run the export scripts as commands against a real repository folder and a real ledger file.

Not a test module: test_export_modeljudged.py, test_export_counts.py and test_export_counts_privacy.py use it.
Fixtures are written with ledger.save (the fixture side); everything under test runs through the command line.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import ledger
from helpers import SKILL
from samples import rule


def judged(rule_id="agent-test-001", instruction="Never weaken a test to make a change pass.", **overrides) -> dict:
    """An accepted model-judged rule: advisory, detected by a model, one decision accepted."""
    return rule(
        id=rule_id,
        tier="advisory",
        instruction=instruction,
        detection={"method": "llm-review", "ref": "Does the change weaken an existing test?", "tests": f"llm-review/{rule_id}"},
        **overrides,
    )


def instructed(rule_id, instruction="Prefer early returns over nested conditionals.", **overrides) -> dict:
    return rule(id=rule_id, tier="instructed", instruction=instruction, detection={"method": "script"}, **overrides)


class CliCase(unittest.TestCase):
    """One temporary repository folder per test and a way to run the skill's scripts on it."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.root = self.scratch / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "db.py").write_text("x = 1\n")

    def put_ledger(self, data: dict) -> None:
        ledger.save(self.root / ledger.DEFAULT_FILE, data)

    def cli(self, script: str, *args: str, env: dict = None, cwd: Path = None) -> subprocess.CompletedProcess:
        environment = {**os.environ, **(env or {})}
        return subprocess.run(
            [sys.executable, "-B", str(SKILL / "scripts" / script), *args],
            capture_output=True, cwd=cwd, env=environment,
        )

    def export(self, *args: str) -> subprocess.CompletedProcess:
        return self.cli("export.py", "--repo", str(self.root), *args)

    def read(self, name: str) -> bytes:
        return (self.root / name).read_bytes()

    def exists(self, name: str) -> bool:
        return (self.root / name).exists()
