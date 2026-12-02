"""Check that no keep_when statement applies to a worked example of a drop_when statement.

    listcheck.py [--no-detector] [--method METHOD ...] [--root DIR] [CATALOG ...]

A catalog entry with a drop_when list names, in its fixture directory (detection.tests), an
applies.json beside match.* and nomatch.*:

    {"keep": [REGEX, ...],
     "drop": [{"example": "drops/1.py", "applies": REGEX, "flagged": true}, ...]}

`keep` holds one regular expression per keep_when statement, in order, and `drop` one object per
drop_when statement, in order. `example` is a small source file in the fixture directory showing a
site that statement describes; `applies` is the statement as a predicate. A predicate applies to a file
when its pattern is found in the file's text. `flagged` (optional) says whether the entry's own detector
reports the example.

The check fails when
- the lists and applies.json do not line up, or a pattern does not compile;
- two keep predicates are the same pattern, so one keep_when statement is not modelled;
- no keep predicate applies to the match.* fixture, so the keep predicates describe nothing;
- a drop predicate does not apply to its own example;
- any keep predicate also applies to a drop example, so the keep statement would swallow the drop;
- `flagged` is given and the entry's detector (ruff, ast-grep or a check script) disagrees on the example.

An entry without a drop_when has nothing to check. A detector that is not installed is skipped and
reported; --no-detector skips every detector run. CATALOG names catalog files without the .yaml
suffix (default: python, typescript); --method keeps only entries whose
detection.method is one of those named.

Exit status: 0 every example checked, 1 a check failed, 2 nothing failed but a detector did not run.
Installs nothing and needs no network.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import _nodecheck
import catalog
import miniyaml

CATALOGS = ("python", "typescript")
HIT_MARK = re.compile(r"[ \t]*(?:#|//)[ \t]*hit\b.*$", re.IGNORECASE | re.MULTILINE)


def load_entries(name: str, root: Path) -> list:
    data = miniyaml.loads((root / f"{name}.yaml").read_text(encoding="utf-8"))
    return data["entries"] if isinstance(data, dict) else data


def fixture_text(path: Path) -> str:
    files = sorted(item for item in path.rglob("*") if item.is_file()) if path.is_dir() else [path]
    return "\n".join(HIT_MARK.sub("", file.read_text(encoding="utf-8")) for file in files)


def node_lines(entry: dict, path: Path, root: Path) -> set:
    """The lines a project-written Node check reports on one fixture, run as detect runs it (node --permission, no NODE_* variable)."""
    script = root / entry["detection"]["ref"]
    executable, _, note = _nodecheck.locate()
    if executable is None:
        raise catalog.ToolMissing(note.replace("skipped: ", "", 1))
    done = subprocess.run(_nodecheck.argv(executable, str(script), str(path.parent), path.name), capture_output=True, text=True,
                          cwd=path.parent, env=_nodecheck.clean_env())
    if done.returncode not in (0, 1):  # 0 clean, 1 findings; 2 is inconclusive, so the example was not fully checked
        raise RuntimeError(f"{script.name} exited {done.returncode}: {done.stderr.strip()}")
    try:
        return {item["line"] for item in json.loads(done.stdout)["findings"]}
    except (ValueError, KeyError, TypeError):
        raise RuntimeError(f"{script.name} printed output that is not a findings report") from None


def runner_for(entry: dict):
    detection = entry["detection"]
    if detection["method"] == "script" and detection["ref"].endswith(_nodecheck.SUFFIX):
        return node_lines
    return catalog.RUNNERS.get(detection["method"])


def compile_all(patterns: list) -> list:
    return [re.compile(pattern) for pattern in patterns]


def check_entry(entry: dict, root: Path, run_detector: bool) -> tuple:
    """Return (outcome, detail) for one entry; outcome is ok, fail or skip."""
    drops = entry.get("drop_when")
    if not drops:
        return "ok", "no drop_when, nothing to check"
    keeps = entry["keep_when"]
    folder = root / entry["detection"]["tests"]
    sidecar = folder / "applies.json"
    try:
        spec = json.loads(sidecar.read_text(encoding="utf-8"))
        keep_patterns = compile_all(spec["keep"])
        drop_specs = spec["drop"]
        drop_patterns = compile_all([item["applies"] for item in drop_specs])
        examples = [(folder / item["example"]).resolve() for item in drop_specs]
    except (OSError, ValueError, KeyError, TypeError, re.error) as error:
        return "fail", f"{sidecar.name}: {str(error)[:200]}"
    if len(keep_patterns) != len(keeps):
        return "fail", f"{sidecar.name} has {len(keep_patterns)} keep predicates for {len(keeps)} keep_when statements"
    if len(set(spec["keep"])) != len(keep_patterns):
        return "fail", f"{sidecar.name} gives two keep_when statements the same predicate, so one of them is not modelled"
    if len(drop_specs) != len(drops):
        return "fail", f"{sidecar.name} has {len(drop_specs)} drop examples for {len(drops)} drop_when statements"
    matches = sorted(folder.glob("match*"))
    if not matches:
        return "fail", f"{folder.name}: no match fixture"
    matched = "\n".join(fixture_text(item) for item in matches)
    if not any(pattern.search(matched) for pattern in keep_patterns):
        return "fail", "no keep predicate applies to the match fixture, so the keep predicates describe nothing"
    detector_missing = None
    for number, (spec_item, pattern, example) in enumerate(zip(drop_specs, drop_patterns, examples), start=1):
        if folder.resolve() not in example.parents or not example.is_file():
            return "fail", f"drop_when {number}: example {spec_item['example']!r} is not a file in the fixture directory"
        text = example.read_text(encoding="utf-8")
        if not pattern.search(text):
            return "fail", f"drop_when {number} does not apply to its own example {spec_item['example']}"
        for index, keep in enumerate(keep_patterns, start=1):
            if keep.search(text):
                return "fail", f"keep_when {index} also applies to the example of drop_when {number}, so it would swallow that drop"
        runner = runner_for(entry)
        if run_detector and runner and "flagged" in spec_item:
            try:
                reported = bool(runner(entry, example, root))
            except catalog.ToolMissing as missing:
                detector_missing = str(missing)
                continue
            except (RuntimeError, ValueError) as error:
                return "fail", f"drop_when {number}: the detector failed: {str(error)[:200]}"
            if reported != bool(spec_item["flagged"]):
                return "fail", (f"drop_when {number}: the detector {'reports' if reported else 'does not report'} the example, "
                                f"expected {'a report' if spec_item['flagged'] else 'none'}")
    if detector_missing:
        return "skip", f"{len(drops)} examples checked against the predicates; detector not run: {detector_missing}"
    return "ok", f"{len(drops)} drop examples checked"


def run(names: list, root: Path, run_detector: bool, methods: list) -> list:
    found = []
    for name in names:
        for entry in load_entries(name, root):
            if entry.get("keep_when") is None:
                continue
            if methods and entry["detection"]["method"] not in methods:
                continue
            found.append((entry["id"], *check_entry(entry, root, run_detector)))
    return found


def main(argv: list) -> int:
    args = list(argv)
    run_detector = "--no-detector" not in args
    args = [arg for arg in args if arg != "--no-detector"]
    root, methods = catalog.CATALOG_DIR, []
    while args and args[0].startswith("-"):
        flag = args.pop(0)
        if flag in ("-h", "--help"):
            print("usage: listcheck.py [--no-detector] [--method METHOD ...] [--root DIR] [CATALOG ...]\n\n" + __doc__)
            return 0
        if flag not in ("--root", "--method") or not args:
            print(__doc__, file=sys.stderr)
            return 1
        value = args.pop(0)
        if flag == "--root":
            root = Path(value)
        else:
            methods.append(value)
    results = run(args or list(CATALOGS), root, run_detector, methods)
    for rule_id, outcome, detail in results:
        print(f"{rule_id}: {outcome}: {detail}")
    outcomes = {outcome for _, outcome, _ in results}
    return 1 if "fail" in outcomes else 2 if "skip" in outcomes else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
