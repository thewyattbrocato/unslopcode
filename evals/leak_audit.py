#!/usr/bin/env python3
"""Which prose files a replicate actually opened, from its transcript, as opposed to files that merely sat in the tree or the prompt.

    leak_audit.py --work DIR

For each run it reads WORK/runs/<id>/transcript.jsonl and lists, among the prose files of the unablated tree,
  opened    a Read of the file, or a shell command that prints its text (cat, head, tail, sed, awk, nl, less, bat, python reading it)
  searched  the file or its folder named only by a listing or search (ls, find, grep, rg, Grep, Glob): its name or some lines were exposed
  injected   a root CLAUDE.md, which Claude Code puts into the first message of the session by itself (checked by smoke_injection.py)
and `escaped`: any path touched outside the run's own folder that belongs to the eval (other runs, conditions, key, blinded artifacts).
It also records turns, tool calls and the reported cost. It writes WORK/audit.json and prints a table per condition.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

READERS = re.compile(r"\b(cat|head|tail|sed|awk|nl|less|more|bat|view|python3?|open)\b")
SEARCHERS = re.compile(r"\b(ls|find|grep|rg|tree|wc|git ls-files|git grep|stat)\b")


def prose_files(tree: Path) -> list:
    return sorted(str(p.relative_to(tree)) for p in tree.rglob("*.md") if ".git/" not in str(p) and "node_modules" not in str(p))


def events(transcript: Path):
    for line in transcript.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            continue


def tool_uses(transcript: Path):
    for event in events(transcript):
        if event.get("type") == "assistant":
            for block in event.get("message", {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    yield block["name"], block.get("input", {})


def audit_run(rid: str, run_dir: Path, files: list, work: Path) -> dict:
    opened, searched, escaped = set(), set(), set()
    counts = defaultdict(int)
    repo_prefix = str(run_dir / "repo")
    for name, tool in tool_uses(run_dir / "transcript.jsonl"):
        counts[name] += 1
        if name == "Read":
            path = tool.get("file_path", "")
            for f in files:
                if path.endswith("/" + f) or path == f:
                    opened.add(f)
            text = path
        elif name in ("Grep", "Glob"):
            text = " ".join(str(tool.get(k, "")) for k in ("path", "pattern", "glob"))
            for f in files:
                if f in text or Path(f).name in text:
                    searched.add(f)
            if name == "Grep" and tool.get("path"):
                for f in files:
                    if f.startswith(tool["path"].replace(repo_prefix, "").strip("/")) and tool["path"] not in ("", "."):
                        searched.add(f)
        elif name == "Bash":
            text = tool.get("command", "")
            for f in files:
                if f in text or Path(f).name in text:
                    (opened if READERS.search(text) else searched).add(f)
            # a directory listing or recursive search exposes names (and, for grep, lines) of the files beneath it
            if SEARCHERS.search(text):
                for f in files:
                    folder = str(Path(f).parent)
                    if folder != "." and folder in text:
                        searched.add(f)
        else:
            text = json.dumps(tool)
        for other in re.findall("/Us" + "ers/" + r"[^\s\"'`)]+", text):
            if str(work) in other and repo_prefix not in other and "/venv/" not in other:
                escaped.add(other)
    opened -= set()
    searched -= opened
    result_event = next((e for e in events(run_dir / "transcript.jsonl") if e.get("type") == "result"), {})
    return {"rid": rid, "opened": sorted(opened), "searched": sorted(searched), "escaped": sorted(escaped), "tool_calls": dict(counts),
            "turns": result_event.get("num_turns"), "cost_usd": result_event.get("total_cost_usd"),
            "is_error": result_event.get("is_error"), "result_subtype": result_event.get("subtype")}


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", required=True)
    parser.add_argument("--tree", help="the unablated tree whose prose files are listed (default: WORK/conds/A)")
    args = parser.parse_args(argv)
    work = Path(args.work)
    tree = Path(args.tree) if args.tree else work / "conds" / "A"
    files = prose_files(tree) + ["CLAUDE.md"]
    key = {row["rid"]: row for row in json.loads((work / "key" / "key.json").read_text())}
    report = {}
    for rid, row in key.items():
        run_dir = work / "runs" / rid
        if (run_dir / "transcript.jsonl").exists():
            entry = audit_run(rid, run_dir, files, work)
            entry["condition"], entry["task"], entry["replicate"] = row["condition"], row["task"], row["replicate"]
            entry["injected"] = ["CLAUDE.md"] if row["condition"] == "C" else []
            report[rid] = entry
    (work / "audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    never = [f for f in files if not any(f in r["opened"] for r in report.values())]
    print(f"{len(report)} runs audited; prose files never opened by any run: {len(never)} of {len(files)}")
    for f in never:
        print("  never opened:", f)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
