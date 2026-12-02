"""Shared setup for the batch-plan tests: committed throwaway repositories, tool shims, a tree hash and an oracle.

The oracle is written from the rules in references/batched-fixes.md, not from fixplan.py: it takes facts a test
planted on purpose (which sites exist, whether the tool marks each fix safe, which module is tested, how many lines a
fix changes, whether a site is public API) and says what the plan must contain.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Dict, List, Optional

from helpers import SCRIPTS
import _config
import ledger
import samples

FIXPLAN = SCRIPTS / "fixplan.py"
# GIT_OPTIONAL_LOCKS=0 (some agents and editors set it) stops `git status` writing the index, which the hash tests rely on.
GIT_ENV = dict({k: v for k, v in os.environ.items() if k != "GIT_OPTIONAL_LOCKS"}, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_TERMINAL_PROMPT="0",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com",
               # No background work after a commit: `git maintenance run --auto --detach` would hold .git/objects/maintenance.lock
               # and may pack objects while a test hashes the tree, which moves the hash with nothing having touched the repository.
               GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="maintenance.auto", GIT_CONFIG_VALUE_0="false",
               GIT_CONFIG_KEY_1="gc.auto", GIT_CONFIG_VALUE_1="0")

SHIM = """#!{python}
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
if sys.argv[1:] == ["--version"]:
    print({version!r})
    sys.exit(0)
with open(os.path.join(here, {name!r} + ".argv"), "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
sys.stdout.write(open(os.path.join(here, {name!r} + ".out")).read())
sys.exit({code})
"""


def git(root, *args, check=True):
    """A git call for test setup; it keeps a hostile .git/config from running its programs during setup."""
    off = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.pager=cat"]
    return subprocess.run(["git", *off, "-C", str(root), *args], capture_output=True, env=GIT_ENV, check=check)


def hostile_config(root, **entries):
    """Append git config entries to the repository's .git/config without starting git, so setup never runs them."""
    lines = []
    for key, value in entries.items():
        section, _, name = key.rpartition(".")
        head, _, sub = section.partition(".")
        header = f'[{head} "{sub}"]' if sub else f"[{head}]"
        lines += [header, f"\t{name} = {value}"]
    with open(Path(root) / ".git" / "config", "a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def build_repo(directory: Path, files: Dict[str, object], symlinks: Optional[Dict[str, str]] = None,
               commit: bool = True, modes: Optional[Dict[str, int]] = None) -> Path:
    for relative, content in files.items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else str(content).encode("utf-8"))
    for relative, target in (symlinks or {}).items():
        (directory / relative).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, directory / relative)
    subprocess.run(["git", "init", "-q", str(directory)], check=True, env=GIT_ENV)
    git(directory, "add", "-A")
    if commit:
        git(directory, "commit", "-q", "-m", "fixture")
    for relative, mode in (modes or {}).items():
        os.chmod(directory / relative, mode)
    return directory


def hash_tree(root) -> str:
    """One hash over everything a read-only tool must leave alone, and nothing that moves on its own.

    Every path under root, the .git folder too: its type, mode, and content or link target. No modification times, and
    not the bytes of .git/index: a plain `git status` rewrites the index to refresh its cached file times, which is not a
    change anyone made. The index is represented by what it holds (`git ls-files -s`), which that refresh leaves alone.
    """
    digest = hashlib.sha256()
    git_dir = os.path.join(root, ".git")
    for folder, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(names) + sorted(dirs):
            path = os.path.join(folder, name)
            if path in (os.path.join(git_dir, "index"), os.path.join(git_dir, "index.lock")):
                continue
            info = os.lstat(path)
            record = [os.path.relpath(path, root), stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode)]
            if stat.S_ISLNK(info.st_mode):
                record.append(os.readlink(path))
            elif stat.S_ISREG(info.st_mode):
                record.append(hashlib.sha256(Path(path).read_bytes()).hexdigest())
            digest.update(repr(record).encode("utf-8", "surrogateescape") + b"\n")
    if os.path.isdir(git_dir):
        listed = git(root, "ls-files", "-s", "-z", check=False)
        digest.update(b"index\0" + listed.stdout)
    return digest.hexdigest()


class FixCase(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.bin = self.scratch / "bin"
        self.bin.mkdir()
        self.counter = 0

    def repo(self, files, symlinks=None, commit=True, modes=None) -> str:
        self.counter += 1
        directory = self.scratch / f"repo{self.counter}"
        directory.mkdir()
        return str(build_repo(directory, files, symlinks, commit, modes))

    def shim(self, name, output, code=0, version=None):
        path = self.bin / name
        path.write_text(SHIM.format(python=sys.executable, name=name, code=code, version=version or f"{name} 1.0.0"))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (self.bin / f"{name}.out").write_text(output if isinstance(output, str) else json.dumps(output))
        return path

    def argv_log(self, name):
        log = self.bin / f"{name}.argv"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def checks_file(self, *items) -> str:
        """items: dicts with id, method, ref, and optionally fix, scope, severity."""
        lines = []
        for item in items:
            lines += [f"- id: {item['id']}", f"  severity: {item.get('severity', 'low')}", "  detection:",
                      f"    method: {item['method']}", f"    ref: \"{item['ref']}\""]
            if item.get("fix"):
                lines.append(f"    fix: {item['fix']}")
            if item.get("scope"):
                lines.append("  scope:")
                for key, globs in item["scope"].items():
                    lines.append(f"    {key}:")
                    lines.extend(f"      - \"{glob}\"" for glob in globs)
        path = self.scratch / "checks.yaml"
        path.write_text("\n".join(lines) + "\n")
        (self.scratch / "rule.yml").write_text("id: r\n")
        return str(path)

    @staticmethod
    def ledger_file(status="accepted", rule_id="rule-x-001"):
        """The files that put a real, valid ledger into a repository with the rule in the given status."""
        extra = {"decision": {"date": "2026-11-08", "note": "x"}, "history": [{"date": "2026-11-08", "summary": "added"}]}
        if status == "proposed":
            extra = {"history": []}
        entry = samples.rule(id=rule_id, status=status, **extra)
        if status == "proposed":
            entry.pop("decision", None)
            entry["counts"] = samples.counts()
        elif status != "accepted":
            entry["counts"] = samples.counts(skipped=1)
        return {f"{_config.LEDGER_DIR}/rules.yaml": ledger.dumps(samples.ledger(entry))}

    def run_plan(self, root, *args, path_dirs=None, rule="rule-x-001", checks=None, plan_name="plan.json", env=None,
                 recorded=False, exclusive=False, timeout=None, cwd=None):
        """Run fixplan.py as a command. Returns (exit code, stdout, stderr, plan or None).

        Unless `recorded`, the ledger is not consulted (--allow-unrecorded); the ledger tests pass recorded=True.
        With `exclusive` the PATH holds only the shim folder and /usr/bin:/bin, so no real tool is found.
        With `timeout` (seconds) a run that has not finished by then is killed and the test fails; `cwd` is where it starts."""
        plan_path = self.scratch / plan_name
        if plan_path.exists():
            plan_path.unlink()
        dirs = [str(self.bin)] if path_dirs is None else [str(d) for d in path_dirs]
        rest = "/usr/bin:/bin" if exclusive else os.environ["PATH"]  # exclusive: only the shim folder and the system tools
        full_env = dict(env or os.environ, PATH=os.pathsep.join(dirs + [rest]), PYTHONDONTWRITEBYTECODE="1")
        gate = [] if recorded else ["--allow-unrecorded"]
        argv = [sys.executable, "-B", str(FIXPLAN), root, "--rule", rule, "--checks", checks, "--json", str(plan_path), *gate, *args]
        try:
            done = subprocess.run(argv, capture_output=True, text=True, env=full_env, timeout=timeout, cwd=cwd)
        except subprocess.TimeoutExpired:
            self.fail(f"fixplan.py did not finish in {timeout} seconds and was killed")
        plan = json.loads(plan_path.read_text()) if plan_path.exists() else None
        return done.returncode, done.stdout, done.stderr, plan


def ruff_item(root, path, code, row, fix=None, end_row=None, column=1):
    """One ruff JSON diagnostic as the pinned ruff prints it."""
    return {"cell": None, "code": code, "filename": os.path.join(root, path), "message": "m", "noqa_row": row,
            "location": {"row": row, "column": column}, "end_location": {"row": end_row or row, "column": column + 1},
            "fix": fix, "url": "https://example.invalid/rule"}


def delete_lines(first, last=None, applicability="safe"):
    """A ruff fix that deletes whole lines first..last."""
    return {"applicability": applicability, "message": "Remove",
            "edits": [{"content": "", "location": {"row": first, "column": 1}, "end_location": {"row": (last or first) + 1, "column": 1}}]}


def insert_text(row, column, content, applicability="safe"):
    """A ruff fix that only inserts `content` at row:column (start and end location equal), as the pinned ruff's W292 or D204 fix does. The planner lists such a fix as manual, never safe or batched, and demotes the other safe sites of its file."""
    where = {"row": row, "column": column}
    return {"applicability": applicability, "message": "Insert", "edits": [{"content": content, "location": dict(where), "end_location": dict(where)}]}


# ---- the oracle -------------------------------------------------------------------------------------------------

def oracle_risk(change_lines, public, tested):
    return 1 + 3 * min(change_lines, 10) + (25 if public else 0) + (0 if tested else 40)


def oracle_plan(sites, max_sites=20, max_lines=200):
    """sites: dicts with file, line, safe, tested, public, lines. Returns the expected batches and the leftovers.

    batches: a list of lists of (file, line), riskiest first; one_at_a_time and manual: sorted lists of (file, line).
    A file is never split between batches; a file that alone passes a cap is one-at-a-time; untested is one-at-a-time.
    """
    manual = sorted((s["file"], s["line"]) for s in sites if not s["safe"])
    safe = [s for s in sites if s["safe"]]
    for s in safe:
        s["risk"] = oracle_risk(s["lines"], s["public"], s["tested"])
    singles = [s for s in safe if not s["tested"]]
    groups: Dict[str, List[dict]] = {}
    for s in safe:
        if s["tested"]:
            groups.setdefault(s["file"], []).append(s)
    ordered = sorted(groups.items(), key=lambda kv: (-max(s["risk"] for s in kv[1]), -sum(s["risk"] for s in kv[1]), kv[0]))
    batches: List[List[dict]] = []
    sites_in, lines_in = 0, 0
    for name, members in ordered:
        count, lines = len(members), sum(s["lines"] for s in members)
        if count > max_sites or lines > max_lines:
            singles += members
            continue
        if not batches or sites_in + count > max_sites or lines_in + lines > max_lines:
            batches.append([])
            sites_in, lines_in = 0, 0
        batches[-1] += members
        sites_in += count
        lines_in += lines
    for batch in batches:
        batch.sort(key=lambda s: (-s["risk"], s["file"], s["line"]))  # inside a batch: riskiest first, then path, then line
    return {
        "batches": [[(s["file"], s["line"]) for s in batch] for batch in batches],
        "risk": {(s["file"], s["line"]): s["risk"] for s in safe},
        "one_at_a_time": sorted((s["file"], s["line"]) for s in singles),
        "manual": manual,
    }


def plan_batches(plan):
    return [[(s["file"], s["line"]) for s in batch["sites"]] for batch in plan["batches"]]


def have(tool):
    """Whether `tool` is on the PATH this run has; the real-tool tests skip without it."""
    return shutil.which(tool) is not None
