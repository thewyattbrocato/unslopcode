"""Sample repositories and a way to run redundancy.py on them, with ruff itself as the oracle.

Not a test module: test_redundancy*.py use it. Fixtures are written by hand, so the expected file and line of every
fact is known from the text that was written. The oracle side never calls the skill's code: it asks the real ruff
binary two ways, what its settings say is enabled (`--show-settings`) and whether it reports the rule's catalog
fixture under the repository's own configuration (an actual run).
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional, Set

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import miniyaml
from gitrepo import build_repo
from helpers import SKILL

SCRIPT = SKILL / "scripts" / "redundancy.py"
PYTHON_CATALOG = SKILL / "assets" / "catalog" / "python.yaml"
TYPESCRIPT_CATALOG = SKILL / "assets" / "catalog" / "typescript.yaml"
BARE_EXCEPT = "def load(path):\n    try:\n        return open(path).read()\n    except:\n        return None\n"
PYPROJECT = '[tool.ruff.lint]\nselect = ["E722"]\n'
WORKFLOW = (
    "name: ci\non: [push]\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n"
    "      - uses: actions/checkout@v4\n      - run: ruff check .\n"
)
NOT_RUFF = "E902"  # an io-error rule no catalog entry names: a select that names only it selects none of the catalog


def line_of(text: str, needle: str) -> int:
    """The 1-based number of the first line of `text` that holds `needle`: where the fixture put it."""
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    raise AssertionError(f"{needle!r} is not in the fixture")


def catalog_entries(path: Path = PYTHON_CATALOG) -> List[dict]:
    data = miniyaml.loads(path.read_text(encoding="utf-8"))
    return data["entries"] if isinstance(data, dict) else data


def ruff_entries() -> List[dict]:
    """Every entry of the real Python catalog that a ruff rule backs, in file order."""
    return [entry for entry in catalog_entries() if entry["detection"]["method"] == "ruff"]


def codes_of(entry: dict) -> List[str]:
    return [part.strip() for part in entry["detection"]["ref"].split(",") if part.strip()]


def toml_list(codes: List[str]) -> str:
    return "[" + ", ".join(f'"{code}"' for code in codes) + "]"


def ruff_enabled(root: Path) -> Set[str]:
    """The rule codes ruff's own settings dump lists as enabled for the repository (the oracle, parsed here)."""
    done = subprocess.run(["ruff", "check", "--show-settings", "--no-cache", "."], cwd=root, capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    block = done.stdout.split("linter.rules.enabled = [", 1)[1].split("\n]", 1)[0]
    return set(re.findall(r"\(([A-Z]+[0-9]+)\)", block))


def ruff_default_enabled(root: Path) -> Set[str]:
    done = subprocess.run(["ruff", "check", "--isolated", "--show-settings", "--no-cache", "."], cwd=root, capture_output=True, text=True)
    block = done.stdout.split("linter.rules.enabled = [", 1)[1].split("\n]", 1)[0]
    return set(re.findall(r"\(([A-Z]+[0-9]+)\)", block))


def ruff_fires(root: Path, relative: str, codes: List[str]) -> bool:
    """Whether a real ruff run under the repository's own configuration reports any of `codes` in the file."""
    done = subprocess.run(["ruff", "check", "--no-cache", "--exit-zero", "--output-format", "json", relative],
                          cwd=root, capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return any(item.get("code") in codes for item in json.loads(done.stdout or "[]"))


class RedundancyCase(unittest.TestCase):
    """A temporary scratch folder per test, repositories built in it and the script run as a command."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.count = 0

    def repo(self, files: Dict[str, str]) -> Path:
        self.count += 1
        root = self.scratch / f"repo{self.count}"
        root.mkdir()
        return build_repo(root, {"src/app.py": BARE_EXCEPT, **files})

    def run_screen(self, root: Path, *args: str, catalog: Path = PYTHON_CATALOG, env: Optional[dict] = None,
                   checks: bool = True) -> subprocess.CompletedProcess:
        command = [sys.executable, "-B", str(SCRIPT), str(root)] + (["--checks", str(catalog)] if checks else []) + list(args)
        return subprocess.run(command, capture_output=True, text=True, env={**os.environ, **(env or {})})

    def screen(self, root: Path, *args: str, **kwargs):
        done = self.run_screen(root, *args, **kwargs)
        self.assertTrue(done.stdout.strip(), f"no report: {done.stderr}")
        return done, json.loads(done.stdout)

    def rule(self, report: dict, rule_id: str) -> dict:
        found = [rule for rule in report["rules"] if rule["id"] == rule_id]
        self.assertEqual(len(found), 1, f"{rule_id} is not reported exactly once")
        return found[0]
