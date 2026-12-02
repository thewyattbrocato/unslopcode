"""Run a project-written Node check script the way a user does: `node SCRIPT [--json] [PATH ...]` as a command."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

import helpers

CATALOG = Path(os.environ.get("CHECKS_CATALOG_UNDER_TEST") or helpers.SKILL / "assets" / "catalog")
NODE = shutil.which("node")
RULE = "ts-merge-001"


def script_of(rule_id: str = RULE, root: Path = CATALOG) -> Path:
    return root / "typescript" / rule_id / "check.mjs"


def run(script: Path, *args: str, cwd: Optional[Path] = None, timeout: Optional[float] = 120) -> subprocess.CompletedProcess:
    return subprocess.run([NODE, str(script), *args], capture_output=True, text=True, cwd=cwd, timeout=timeout)


def findings(script: Path, *args: str, cwd: Optional[Path] = None) -> List[Tuple[str, int, str]]:
    """(file, line, message) of every finding the script reports with --json; the exit status must be 0 or 1, and no path unchecked."""
    done = run(script, "--json", *args, cwd=cwd)
    if done.returncode not in (0, 1):
        raise AssertionError(f"{script.name} exited {done.returncode}: {done.stderr}")
    report = json.loads(done.stdout)
    if report["unchecked"]:
        raise AssertionError(f"{script.name} could not check {report['unchecked']}")
    return [(item["file"], item["line"], item["message"]) for item in report["findings"]]
