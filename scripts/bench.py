"""Time the slow paths of the skill on a pinned corpus, so a before and an after run measure the same work.

    python3 scripts/bench.py [--rev REV] [--runs N] [--json]

The corpus is the tracked files of REV (default CORPUS_REV, this repository as first published), unpacked with
`git archive` into a temporary folder; nothing in the working tree is scanned, so adding files here does not move the
numbers. The code timed is the working tree's. Each case runs N times (default 5) after one warm-up run and reports the
minimum and the median wall time and the minimum CPU time, in seconds. Cases:

  check:<id>        one catalog check script over the whole corpus, as detect.py runs it
  detect            detect.py with the Python catalog, end to end (tools that are not installed are skipped)
  miniyaml-loads    miniyaml.loads on every catalog file, in process
  miniyaml-dumps    miniyaml.dumps of those documents, in process

Standard library only; it never connects to anything.
"""
from __future__ import annotations

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = sorted(ROOT.glob("*/SKILL.md"))[0].parent
CORPUS_REV = "5b76901"
CHECKS = ("py-err-005", "py-cplx-003", "py-init-001")


def unpack(rev: str, dest: str) -> None:
    archive = subprocess.run(["git", "-C", str(ROOT), "archive", rev], stdout=subprocess.PIPE, check=True).stdout
    subprocess.run(["tar", "-x", "-C", dest], input=archive, check=True)
    # detect.py reads the tracked files, so the corpus is made a repository of its own.
    git = ["git", "-C", dest, "-c", "user.name=bench", "-c", "user.email=bench@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(git + ["init", "-q"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "corpus"], check=True, stdout=subprocess.DEVNULL)


def cpu_seconds() -> float:
    """CPU time of this process and of the child processes it has finished (the checks run as children)."""
    own, children = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return own.ru_utime + own.ru_stime + children.ru_utime + children.ru_stime


def timed(run, runs: int) -> dict:
    """Wall time, which moves with the machine's load, and CPU time, which moves much less."""
    run()
    wall, cpu = [], []
    for _ in range(runs):
        start, start_cpu = time.perf_counter(), cpu_seconds()
        run()
        wall.append(time.perf_counter() - start)
        cpu.append(cpu_seconds() - start_cpu)
    return {"min": round(min(wall), 4), "median": round(statistics.median(wall), 4),
            "cpu_min": round(min(cpu), 4), "runs": runs}


def command(argv: list, cwd: str):
    def run():
        subprocess.run(argv, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    return run


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--rev", default=CORPUS_REV)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(SKILL / "scripts"))
    import miniyaml

    results = {}
    with tempfile.TemporaryDirectory() as corpus:
        unpack(args.rev, corpus)
        for check in CHECKS:
            script = SKILL / "assets" / "catalog" / "python" / check / "check.py"
            results[f"check:{check}"] = timed(command([sys.executable, "-I", "-B", str(script), "--json", "."], corpus), args.runs)
        catalog = SKILL / "assets" / "catalog" / "python.yaml"
        results["detect"] = timed(command([sys.executable, "-B", str(SKILL / "scripts" / "detect.py"), ".",
                                           "--checks", str(catalog)], corpus), args.runs)
    texts = [path.read_text(encoding="utf-8") for path in sorted((SKILL / "assets" / "catalog").glob("*.yaml"))]
    documents = []
    for text in texts:
        try:
            documents.append(miniyaml.loads(text))
        except miniyaml.YamlError:
            continue
    results["miniyaml-loads"] = timed(lambda: [miniyaml.loads(text) for text in texts if text], args.runs)
    results["miniyaml-dumps"] = timed(lambda: [miniyaml.dumps(document) for document in documents], args.runs)
    if args.json:
        print(json.dumps({"rev": args.rev, "python": sys.version.split()[0], "cases": results}, indent=2, sort_keys=True))
    else:
        print(f"corpus {args.rev}, python {sys.version.split()[0]}, {args.runs} runs after one warm-up")
        for name, row in results.items():
            print(f"{name:22} min {row['min']:8.4f}s  median {row['median']:8.4f}s  cpu {row['cpu_min']:8.4f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
