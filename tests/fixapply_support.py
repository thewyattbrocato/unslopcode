"""Shared setup for the apply tests: a fake fix tool, committed repositories, real plans from fixplan.py, and an oracle in plain git.

The fake `ruff` is a small program that behaves like the pinned tool where it matters here: it reports sites as JSON,
applies the safe ones with `--fix`, ignores the unsafe ones unless it is wrongly given `--unsafe-fixes`, and can misbehave on
purpose (change a line outside a site, write another file, change a mode, hang, print without end). Its rule finds three kinds
of line: `# UNUSED ...` and `unused_value_<n> = ...` are safe to delete, `# UNSAFE ...` is an unsafe fix, `# DISPLAY ...` is
shown only. A site of the second kind is a public name, which ranks it riskier than a comment. It logs every command line it
is given, so a test can say what the apply command actually ran.

The oracle is written from the rules in references/batched-fixes.md and from plain git, not from fixapply.py: expected file
contents are worked out here from the lines a test planted, and every before/after comparison reads the tree and the log
with git commands of its own.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from helpers import SCRIPTS
from fixplan_support import FixCase, git
from _applystate import FOLDER as STATE_FOLDER
from _config import LEDGER_DIR

FIXAPPLY = SCRIPTS / "fixapply.py"
RULE = "rule-x-001"
LEDGER_FILE = f"{LEDGER_DIR}/rules.yaml"

FAKE_RUFF = r'''#!{python}
import json, os, re, sys, time
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
if args == ["--version"]:
    path = os.path.join(here, "ruff.version")
    print(open(path).read().strip() if os.path.exists(path) else "ruff 9.9.9")
    sys.exit(0)
with open(os.path.join(here, "ruff.argv"), "a") as log:
    log.write(json.dumps(args) + "\n")
path = os.path.join(here, "ruff.behaviour")
behaviour = json.load(open(path)) if os.path.exists(path) else {{}}
SAFE = re.compile(rb"^(# UNUSED.*|unused_value_\w+ = .*)$")
UNSAFE = re.compile(rb"^# UNSAFE.*$")
DISPLAY = re.compile(rb"^# DISPLAY.*$")
positional, after_dash = [], False
for item in args[1:]:
    if after_dash:
        positional.append(item)
    elif item == "--":
        after_dash = True
skip = False
for index, item in enumerate(args[1:]):
    if skip:
        skip = False
    elif item in ("--select", "--output-format"):
        skip = True
    elif not item.startswith("-") and not after_dash:
        positional.append(item)
def files():
    for target in positional or ["."]:
        if os.path.isdir(target):
            for folder, dirs, names in os.walk(target):
                dirs[:] = sorted(d for d in dirs if d != ".git")
                for name in sorted(names):
                    if name.endswith(".py"):
                        yield os.path.join(folder, name)
        elif os.path.exists(target):
            yield target
def hits(name):
    for number, line in enumerate(open(name, "rb").read().splitlines(), 1):
        if SAFE.match(line):
            yield number, "safe"
        elif UNSAFE.match(line):
            yield number, "unsafe"
        elif DISPLAY.match(line):
            yield number, "display_only"
if "--fix" not in args:
    if behaviour.get("report_sleep_at_call") == sum(1 for _ in open(os.path.join(here, "ruff.argv"))):
        time.sleep(behaviour["report_sleep"])
    out = []
    for name in files():
        texts = open(name, "rb").read().splitlines()
        for number, label in hits(name):
            edit = {{"content": behaviour.get("report_content", ""), "location": {{"row": number, "column": 1}}, "end_location": {{"row": number + behaviour.get("report_rows", 1), "column": 1}}}}
            if behaviour.get("report_insert") and texts[number - 1].startswith(b"unused_value_"):
                edit = {{"content": "\n", "location": {{"row": number, "column": 1}}, "end_location": {{"row": number, "column": 1}}}}
            out.append({{"cell": None, "code": "ZZ100", "filename": os.path.abspath(name), "message": "m", "noqa_row": number,
                        "location": {{"row": number, "column": 1}}, "end_location": {{"row": number, "column": 2}}, "url": "https://example.invalid/r",
                        "fix": {{"applicability": label, "message": "Remove", "edits": [edit]}}}})
    print(json.dumps(out))
    sys.exit(0)
if behaviour.get("only_for") and behaviour["only_for"] not in [os.path.normpath(p) for p in positional]:
    behaviour = {{}}
if behaviour.get("env_file"):
    json.dump(sorted(os.environ), open(behaviour["env_file"], "w"))
if behaviour.get("print"):
    sys.stdout.write(behaviour["print"])
    sys.stdout.flush()
if behaviour.get("sleep"):
    time.sleep(behaviour["sleep"])
if behaviour.get("flood"):
    while True:
        sys.stdout.write("x" * 65536)
        sys.stdout.flush()
unsafe_too = "--unsafe-fixes" in args
for name in ([] if behaviour.get("noop") else files()):
    data = open(name, "rb").read()
    out = []
    for number, line in enumerate(data.splitlines(keepends=True), 1):
        bare = line.rstrip(b"\r\n")
        if behaviour.get("rewrite") and SAFE.match(bare):
            out.append(behaviour["rewrite"].encode())
            continue
        if SAFE.match(bare) or (unsafe_too and UNSAFE.match(bare)):
            if behaviour.get("grow"):
                out.extend(b"grown_%d = %d\n" % (i, i) for i in range(behaviour["grow"]))
            continue
        out.append(line)
    new = b"".join(out)
    if new != data:
        open(name, "wb").write(new)
if behaviour.get("sleep_after"):
    time.sleep(behaviour["sleep_after"])
for name, number in behaviour.get("extra_delete", []):
    lines = open(name, "rb").read().splitlines(keepends=True)
    del lines[number - 1]
    open(name, "wb").write(b"".join(lines))
for name, text in behaviour.get("append", []):
    with open(name, "ab") as handle:
        handle.write(text.encode())
for name, mode in behaviour.get("chmod", []):
    os.chmod(name, mode)
for name in behaviour.get("create", []):
    open(name, "w").write("# made by the tool\n")
for name in behaviour.get("delete_file", []):
    os.unlink(name)
for name, target in behaviour.get("symlink", []):
    os.unlink(name)
    os.symlink(target, name)
for name in behaviour.get("stage", []):
    os.system("git add -- " + name)
sys.exit(behaviour.get("exit", 0))
'''

PYTHON_SHIM = "#!/bin/sh\nexec {python} \"$@\"\n"


def module_text(name: str, unsafe: int = 0, values: int = 0, unused: int = 2, keep: int = 3, crlf: bool = False) -> str:
    """A small importable module: `keep` lines that stay, `unused` safe comment sites, `values` safe public-name sites, `unsafe` unsafe ones."""
    lines = [f"# module {name}"]
    lines += [f"VALUE_{i} = {i}" for i in range(keep)]
    lines += [f"# UNUSED {name} {i}" for i in range(unused)]
    lines += [f"unused_value_{name}_{i} = {i}" for i in range(values)]
    lines += [f"# UNSAFE {name} {i}" for i in range(unsafe)]
    lines += ["", f"def {name}_total():", f"    return {keep}"]
    return ("\r\n" if crlf else "\n").join(lines) + ("\r\n" if crlf else "\n")


def fixed(text: bytes) -> bytes:
    """The oracle's expected content after the safe fix: every safe-site line removed, nothing else touched."""
    import re
    safe = re.compile(rb"^(# UNUSED.*|unused_value_\w+ = .*)$")
    return b"".join(line for line in text.splitlines(keepends=True) if not safe.match(line.rstrip(b"\r\n")))


def test_module(name: str, log: Optional[str] = None, body: str = "") -> str:
    record = f"        with open({log!r}, 'a') as handle:\n            handle.write('{name}\\n')\n" if log else ""
    return (f"import unittest\nimport {name}\n\n\nclass T(unittest.TestCase):\n    def test_{name}(self):\n{record}"
            f"        self.assertEqual({name}.VALUE_0, 0)\n{body}")


def tree_files(root) -> Dict[str, tuple]:
    """Every path under root except .git: relative name -> (kind, permission bits, bytes or link target). Independent of git."""
    found = {}
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        for name in sorted(names):
            path = os.path.join(folder, name)
            info = os.lstat(path)
            rel = os.path.relpath(path, root)
            if stat.S_ISLNK(info.st_mode):
                found[rel] = ("link", 0, os.readlink(path))
            else:
                found[rel] = ("file", stat.S_IMODE(info.st_mode), Path(path).read_bytes())
    return found


def log_lines(root) -> List[str]:
    return git(root, "log", "--format=%H %s").stdout.decode().splitlines()


def head_of(root) -> str:
    return git(root, "rev-parse", "HEAD").stdout.decode().strip()


def tree_of(root, revision="HEAD") -> str:
    return git(root, "rev-parse", f"{revision}^{{tree}}").stdout.decode().strip()


def status_of(root) -> str:
    return git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout.decode()


def git_dir_of(root) -> Path:
    return Path(root) / ".git"


class ApplyCase(FixCase):
    """A scratch folder with a fake ruff, a `python` for the test command, a home folder with a git identity, and a helper per command."""

    def setUp(self):
        super().setUp()
        self.fake_ruff = self.bin / "ruff"
        self.fake_ruff.write_text(FAKE_RUFF.format(python=sys.executable))
        self.fake_ruff.chmod(0o755)
        python = self.bin / "python"
        python.write_text(PYTHON_SHIM.format(python=sys.executable))
        python.chmod(0o755)
        self.home = self.scratch / "home"
        self.home.mkdir()
        self.set_identity(self.home)
        self.test_log = self.scratch / "tests.log"
        self.rule_file = None

    @staticmethod
    def set_identity(home: Path, name="Fixer", email="fixer@example.com"):
        (home / ".gitconfig").write_text(f"[user]\n\tname = {name}\n\temail = {email}\n")

    def behaviour(self, **values):
        (self.bin / "ruff.behaviour").write_text(json.dumps(values))

    def tool_commands(self) -> List[List[str]]:
        log = self.bin / "ruff.argv"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def fix_commands(self) -> List[List[str]]:
        return [argv for argv in self.tool_commands() if "--fix" in argv]

    def runs_logged(self) -> int:
        """How many times the repository's test command ran, from the line each run appends to a log outside the repository."""
        return len(self.test_log.read_text().splitlines()) if self.test_log.exists() else 0

    def standard_files(self, **modules) -> Dict[str, object]:
        """mod_<x>.py and tests/test_mod_<x>.py for each keyword, plus the ledger that accepts the rule. The first test logs each run."""
        files: Dict[str, object] = {}
        first = True
        for name, kwargs in modules.items():
            files[f"{name}.py"] = module_text(name, **kwargs)
            files[f"tests/test_{name}.py"] = test_module(name, str(self.test_log) if first else None)
            first = False
        files.update(self.ledger_file("accepted", RULE))
        files["pyproject.toml"] = "[project]\nname = 'kit'\nversion = '1'\n"  # a manifest, so inventory finds the test command
        return files

    def committed_repo(self, files=None, **kwargs) -> str:
        return self.repo(files if files is not None else self.standard_files(mod_a={}, mod_b={}), **kwargs)

    def plan(self, root, *args, name="plan.json"):
        """A real plan from fixplan.py for the repository, with the fake ruff. Returns the plan path and the plan."""
        checks = self.checks_file({"id": RULE, "method": "ruff", "ref": "ZZ100"})
        code, out, err, plan = self.run_plan(root, *args, checks=checks, rule=RULE, recorded=True, plan_name=name,
                                             env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        return str(self.scratch / name), plan

    def apply_env(self, **extra) -> dict:
        git_dir = os.path.dirname(shutil.which("git") or "/usr/bin/git")
        env = {"PATH": os.pathsep.join([str(self.bin), git_dir, "/usr/bin", "/bin"]), "HOME": str(self.home),
               "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8"}
        env.update(extra)
        return env

    def apply(self, plan_path, *args, flags=True, env=None, timeout=300, check_flags=("--yes-apply", "--run-tests")):
        argv = [sys.executable, "-B", str(FIXAPPLY), "apply", plan_path, *(check_flags if flags else ()), *args]
        return subprocess.run(argv, capture_output=True, text=True, env=env or self.apply_env(), timeout=timeout)

    def undo(self, digest, root, *args, env=None):
        argv = [sys.executable, "-B", str(FIXAPPLY), "undo", digest, "--repo", root, *args]
        return subprocess.run(argv, capture_output=True, text=True, env=env or self.apply_env(), timeout=300)

    @staticmethod
    def digest_of(plan_path) -> str:
        import hashlib
        return hashlib.sha256(Path(plan_path).read_bytes()).hexdigest()

    def state_of(self, root, plan_path) -> dict:
        return json.loads((git_dir_of(root) / STATE_FOLDER / f"{self.digest_of(plan_path)}.json").read_text())

    def snapshot(self, root) -> dict:
        """What an oracle compares before and after: every file outside .git, HEAD, its tree, the log and git's own status."""
        return {"files": tree_files(root), "head": head_of(root), "tree": tree_of(root), "log": log_lines(root), "status": status_of(root)}

    def assert_untouched(self, root, before):
        self.assertEqual(self.snapshot(root), before)

    def hook(self, root, name, text="#!/bin/sh\necho ran >> \"$(dirname \"$0\")/../hook-ran\"\nexit 1\n"):
        path = Path(root) / ".git" / "hooks" / name
        path.write_text(text)
        path.chmod(0o755)
        return Path(root) / ".git" / "hook-ran"
