"""Run a project-written check script the way a user or detect does: through its command line."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import helpers
import catalog

CATALOG = Path(os.environ.get("CHECKS_CATALOG_UNDER_TEST") or helpers.SKILL / "assets" / "catalog")


def script_of(rule_id: str, root: Path = CATALOG) -> Path:
    return root / "python" / rule_id / "check.py"


def run(script: Path, *args: str, cwd: Optional[Path] = None, timeout: Optional[float] = 120) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", "-B", str(script), *args], capture_output=True, text=True, cwd=cwd,
                          timeout=timeout)


def findings(script: Path, *args: str, cwd: Optional[Path] = None) -> List[Tuple[str, int, str]]:
    """(file, line, message) of every finding the script reports with --json; the exit status must be 0 (clean)
    or 1 (findings), never 2 (inconclusive), and every file it was given must have been checked."""
    done = run(script, "--json", *args, cwd=cwd)
    if done.returncode not in (0, 1):
        raise AssertionError(f"{script.name} exited {done.returncode}: {done.stderr}")
    report = json.loads(done.stdout)
    if report["unchecked"]:
        raise AssertionError(f"{script.name} could not check {report['unchecked']}")
    return [(item["file"], item["line"], item["message"]) for item in report["findings"]]


def lines(script: Path, path: Path, *args: str) -> List[int]:
    return sorted(line for _, line, _ in findings(script, *args, str(path)))


def marked(path: Path) -> List[int]:
    return sorted(catalog.marked_lines(path))


def execute(directory: Path, name: str) -> str:
    """What the real interpreter prints when it runs `name` in `directory`: the oracle for what code does."""
    done = subprocess.run([sys.executable, "-B", name], capture_output=True, text=True, cwd=directory, timeout=60)
    if done.returncode != 0:
        raise AssertionError(f"{name} did not run: {done.stderr}")
    return done.stdout.strip()
