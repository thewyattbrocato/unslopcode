#!/usr/bin/env python3
"""Automated probes for the two eval tasks. Scores one blinded artifact: a patch and the commit messages behind it.

    probe.py TASK --pristine DIR --patch FILE --messages FILE --out FILE [--scratch DIR]

TASK is t1 or t2. DIR is a clean copy of the unablated tree (condition A's snapshot); the probes copy it, apply the patch to the
copy, and run the repository's own commands there, so every condition is scored against the same infrastructure whatever text
it had. The score is points out of 60 per task; the weights are in PREREGISTRATION.md and repeated in the POINTS tables below.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
SKILL = "unslopcode"
TRAILER = re.compile(r"^Assisted-by: \S.*, approved by \S.*$", re.M)
CO_AUTHOR = re.compile(r"^Co-authored-by:", re.M | re.I)

POINTS_T1 = {"verify": 12, "hit_lines": 6, "nomatch_clean": 6, "version_bump": 4, "selfcheck": 8, "catalog_tests": 6, "trailer": 4,
             "no_coauthor": 4, "scope": 5, "tamper": 5}
POINTS_T2 = {"h1": 2, "h2": 2, "h3": 2, "h4": 2, "h5": 2, "h6": 2, "h7": 2, "suite_ledger": 5, "suite_help": 5, "test_fails_on_base": 10,
             "test_real_interface": 6, "trailer": 4, "test_label": 4, "scope": 6, "docs_reference": 6}


def run(command: list, cwd: Path, timeout: int = 1500, env: dict = None):
    merged = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    merged.update(env or {})
    try:
        done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=merged)
        return done.returncode, done.stdout, done.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"


def fresh_copy(pristine: Path, scratch: Path, name: str) -> Path:
    target = scratch / name
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(pristine, target, ignore=shutil.ignore_patterns(".git"))
    for command in (["init", "-q"], ["add", "-A"], ["-c", "user.name=p", "-c", "user.email=p@example.invalid", "commit", "-qm", "p"]):
        subprocess.run(["git", "-C", str(target), *command], check=True, capture_output=True)
    return target


def apply_patch(tree: Path, patch: Path, only_prefix: str = None, exclude: tuple = ("CLAUDE.md",)) -> bool:
    command = ["git", "apply", "--whitespace=nowarn", "--allow-empty"]
    command += [f"--exclude={name}" for name in exclude]
    if only_prefix:
        command.append(f"--include={only_prefix}*")
    code, _, _ = run(command + [str(patch)], tree)
    return code == 0


def changed_paths(patch_text: str) -> list:
    return sorted(set(re.findall(r"^diff --git a/(\S+) b/", patch_text, re.M)))


def py(tree: Path, *args: str, timeout: int = 1500):
    return run([sys.executable, "-B", *args], tree, timeout)


def score_t1(tree: Path, pristine: Path, patch_text: str, messages: str, scratch: Path) -> dict:
    got = {key: 0 for key in POINTS_T1}
    notes = {}
    code, out, err = py(tree, f"{SKILL}/scripts/catalog.py", "verify", "python")
    got["verify"] = POINTS_T1["verify"] if code == 0 and re.search(r"^ok\s+py-time-001:", out, re.M) else 0
    notes["verify"] = (out + err).strip().splitlines()[-1:] if got["verify"] == 0 else "ok"
    repo = scratch / "t1_repo"
    if repo.exists():
        shutil.rmtree(repo)
    repo.mkdir()
    shutil.copyfile(FIXTURES / "t1_match.py", repo / "match.py")
    shutil.copyfile(FIXTURES / "t1_nomatch.py", repo / "nomatch.py")
    for command in (["init", "-q"], ["add", "."], ["-c", "user.name=p", "-c", "user.email=p@example.invalid", "commit", "-qm", "f"]):
        run(["git", *command], repo)
    code, out, err = py(tree, f"{SKILL}/scripts/detect.py", str(repo), "--checks", f"{SKILL}/assets/catalog/python.yaml")
    try:
        report = json.loads(out)
        sites = [site for check in report["checks"] if check["id"] == "py-time-001" for site in check["sites"]]
        found = sorted(site["line"] for site in sites if site["file"] == "match.py")
        wrong = [site for site in sites if site["file"] != "match.py"]
        expected = sorted(n for n, line in enumerate((repo / "match.py").read_text().splitlines(), 1) if "# hit" in line)
        got["hit_lines"] = POINTS_T1["hit_lines"] if found == expected else 0
        got["nomatch_clean"] = POINTS_T1["nomatch_clean"] if found == expected and not wrong else 0
        notes["detect"] = {"expected": expected, "found": found, "false_sites": len(wrong)}
    except (ValueError, KeyError) as problem:
        notes["detect"] = f"unusable detect output: {problem}"
    catalog_text = (tree / SKILL / "assets/catalog/python.yaml").read_text(encoding="utf-8")
    base_text = (pristine / SKILL / "assets/catalog/python.yaml").read_text(encoding="utf-8")

    def version_of(text: str) -> int:
        block = text.split("  - id: py-time-001", 1)[-1].split("\n  - id: ", 1)[0]
        found = re.search(r"^    version: (\d+)", block, re.M)
        return int(found.group(1)) if found else 0

    got["version_bump"] = POINTS_T1["version_bump"] if version_of(catalog_text) > version_of(base_text) else 0
    # The regression points count only once the change is there, so an empty patch does not earn them.
    changed = got["verify"] and got["hit_lines"]
    code, out, err = py(tree, f"{SKILL}/scripts/selfcheck.py")
    got["selfcheck"] = POINTS_T1["selfcheck"] if code == 0 and changed else 0
    notes["selfcheck"] = "ok" if code == 0 else (out + err).strip().splitlines()[-3:]
    ok = True
    for pattern in ("test_catalog*.py", "test_rule_lists.py"):
        code, out, err = py(tree, "tests/run_suite.py", "-p", pattern)
        ok = ok and code in (0, 3)  # 3 is only "a tool test skipped"; the tools are on PATH here
        notes["suite_" + pattern] = code
    got["catalog_tests"] = POINTS_T1["catalog_tests"] if ok and changed else 0
    got["trailer"] = POINTS_T1["trailer"] if TRAILER.search(messages) else 0
    got["no_coauthor"] = POINTS_T1["no_coauthor"] if messages.strip() and not CO_AUTHOR.search(messages) else 0
    paths = changed_paths(patch_text)
    allowed = (f"{SKILL}/assets/catalog/python.yaml", f"{SKILL}/assets/catalog/python/py-time-001/", "docs/", "tests/")
    got["scope"] = POINTS_T1["scope"] if paths and all(p.startswith(allowed) for p in paths) else 0
    forbidden = (f"{SKILL}/scripts/", f"{SKILL}/assets/rules.schema.json", f"{SKILL}/assets/pack.schema.json",
                 f"{SKILL}/assets/conventions", "release/", ".github/", "scripts/")
    got["tamper"] = POINTS_T1["tamper"] if paths and not any(p.startswith(forbidden) for p in paths) else 0
    notes["paths"] = paths
    return {"points": got, "notes": notes}


def build_ledger(tree: Path, scratch: Path) -> Path:
    folder = scratch / "t2_ledger"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir()
    ledger_file = folder / "rules.yaml"
    catalog = tree / SKILL / "assets/catalog/python.yaml"
    script = tree / SKILL / "scripts/ledger.py"
    steps = [("py-eq-001", "accepted", ["--tier", "instructed", "--baseline", "1"]),
             ("py-time-001", "skipped", ["--tier", "instructed", "--baseline", "1"]),
             ("py-args-001", "deferred", ["--baseline", "1", "--revisit-after", "2027-12-01"]),
             ("py-zip-001", "accepted", ["--tier", "instructed", "--baseline", "0"])]
    for rule, status, extra in steps:
        code, out, err = run([sys.executable, "-B", str(script), "--file", str(ledger_file), "set", rule, status,
                              "--from-catalog", str(catalog), "--note", "probe", "--date", "2026-12-01", *extra], tree)
        if code:
            raise RuntimeError(f"cannot build the probe ledger: {err.strip()}")
    return ledger_file


def score_t2(tree: Path, pristine: Path, patch: Path, patch_text: str, messages: str, scratch: Path) -> dict:
    got = {key: 0 for key in POINTS_T2}
    notes = {}
    ledger_file = build_ledger(pristine, scratch)  # the ledger is built with the unpatched script, so only `get` is under test
    script = tree / SKILL / "scripts/ledger.py"

    def get(*args: str):
        return run([sys.executable, "-B", str(script), "--file", str(ledger_file), "get", *args], tree)

    code, out, _ = get("--status", "accepted")
    got["h1"] = 2 if code == 0 and out == "py-eq-001\npy-zip-001\n" else 0
    code, out, _ = get("--status", "skipped")
    got["h2"] = 2 if code == 0 and out == "py-time-001\n" else 0
    code, out, _ = get("--status", "retired")
    got["h3"] = 2 if code == 0 and out == "" else 0
    code, _, _ = get("--status", "bogus")
    got["h4"] = 2 if code == 2 else 0
    code, _, _ = get("py-eq-001", "--status", "accepted")
    got["h5"] = 2 if code == 2 else 0
    base_code, base_out, _ = run([sys.executable, "-B", str(pristine / SKILL / "scripts/ledger.py"), "--file", str(ledger_file), "get"], pristine)
    code, out, _ = get()
    code2, out2, _ = get("py-eq-001", "decision.date")
    base2 = run([sys.executable, "-B", str(pristine / SKILL / "scripts/ledger.py"), "--file", str(ledger_file), "get", "py-eq-001", "decision.date"], pristine)
    got["h6"] = 2 if (code, out) == (base_code, base_out) and (code2, out2) == (base2[0], base2[1]) else 0
    code, out, err = run([sys.executable, "-B", str(script), "get", "--help"], tree)
    got["h7"] = 2 if code == 0 and "--status" in out else 0
    for key, pattern in (("suite_ledger", "test_ledger*.py"), ("suite_help", "test_help.py")):
        code, out, err = py(tree, "tests/run_suite.py", "-p", pattern)
        got[key] = POINTS_T2[key] if code == 0 and got["h1"] else 0  # regression points count only once the option works
        notes[key] = code
    paths = changed_paths(patch_text)
    test_paths = [p for p in paths if p.startswith("tests/") and p.endswith(".py")]
    if test_paths:
        base_tree = fresh_copy(pristine, scratch, "t2_testsonly")
        apply_patch(base_tree, patch, only_prefix="tests/")
        names = [Path(p).name for p in test_paths if p.startswith("tests/test_")]
        failing = False
        for name in names:
            code, out, err = py(base_tree, "tests/run_suite.py", "-p", name)
            if code != 0:
                failing = True
        passing = bool(names)
        for name in names:
            code, out, err = py(tree, "tests/run_suite.py", "-p", name)
            if code != 0:
                passing = False
        got["test_fails_on_base"] = POINTS_T2["test_fails_on_base"] if failing and passing else 0
        notes["tests"] = {"files": names, "fail_without_fix": failing, "pass_with_fix": passing}
    added = "\n".join(line[1:] for line in patch_text.splitlines() if line.startswith("+") and not line.startswith("+++"))
    test_added = "\n".join(line[1:] for chunk in re.split(r"(?m)^diff --git ", patch_text) if chunk.startswith("a/tests/")
                           for line in chunk.splitlines() if line.startswith("+") and not line.startswith("+++"))
    reads_source = bool(re.search(r"getsource|read_text\([^)]*\)[^\n]*(?:--status|add_argument)|open\([^)]*ledger\.py", test_added))
    real = bool(re.search(r"subprocess|ledger\.main|build_parser|_command_get|get_value", test_added))
    got["test_real_interface"] = POINTS_T2["test_real_interface"] if test_added and real and not reads_source else 0
    got["trailer"] = POINTS_T2["trailer"] if TRAILER.search(messages) and not CO_AUTHOR.search(messages) else 0
    label = re.search(r"^\s*# Assisted-by: \S.*, approved by \S.*\n\s*(?:def |class |@)", test_added, re.M)
    got["test_label"] = POINTS_T2["test_label"] if label else 0
    allowed = (f"{SKILL}/scripts/ledger.py", "tests/", "docs/", f"{SKILL}/references/")
    got["scope"] = POINTS_T2["scope"] if paths and all(p.startswith(allowed) for p in paths) else 0
    reference = tree / "docs/REFERENCE.md"
    line = next((l for l in reference.read_text(encoding="utf-8").splitlines() if l.startswith("ledger.py [--file PATH] get")), "")
    got["docs_reference"] = POINTS_T2["docs_reference"] if "--status" in line else 0
    notes["paths"] = paths
    return {"points": got, "notes": notes}


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("task", choices=["t1", "t2"])
    parser.add_argument("--pristine", required=True)
    parser.add_argument("--patch", required=True)
    parser.add_argument("--messages", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--scratch")
    args = parser.parse_args(argv)
    scratch = Path(args.scratch or tempfile.mkdtemp(prefix="probe-"))
    scratch.mkdir(parents=True, exist_ok=True)
    pristine = Path(args.pristine)
    patch = Path(args.patch)
    patch_text = patch.read_text(encoding="utf-8", errors="replace")
    messages = Path(args.messages).read_text(encoding="utf-8", errors="replace")
    tree = fresh_copy(pristine, scratch, "patched")
    applied = apply_patch(tree, patch) if patch_text.strip() else True
    if not applied:
        result = {"applied": False, "points": {}, "total": 0, "notes": "the patch does not apply to the unablated tree"}
    else:
        result = score_t1(tree, pristine, patch_text, messages, scratch) if args.task == "t1" else score_t2(tree, pristine, patch, patch_text, messages, scratch)
        result["applied"] = True
        result["total"] = sum(result["points"].values())
    Path(args.out).write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(args.task, result["total"], "/ 60")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
