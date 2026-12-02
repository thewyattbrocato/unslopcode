"""Shared test setup: locate the skill directory and make its scripts importable."""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = next(ROOT.glob("*/SKILL.md")).parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))


class TempTree(unittest.TestCase):
    """Each test gets a private copy of the repository to damage."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / "repo"
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.skill = self.root / SKILL.name

    def run_script(self, name, *args, skill=None):
        script = (skill or self.skill) / "scripts" / name
        return subprocess.run(
            [sys.executable, "-B", str(script), *args], capture_output=True, text=True
        )
