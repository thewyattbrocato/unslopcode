#!/usr/bin/env python3
"""Run the automated probes on every blinded artifact, then join probes, judge scores and the key into the scorecard.

    score.py probe --work DIR --pristine DIR [--only RID ...]     probes only; never reads the key
    score.py report --work DIR                                    unblinds, applies the pre-registered prune rule, writes scorecard.json

The prune rule (PREREGISTRATION.md): a condition's score is, per task, the median of its three replicate totals (probe points
out of 60 plus judge points out of 40), then the mean over the two tasks. Text set P (A minus B) is kept only if
score(A) - score(B) >= MARGIN; the root file (C) is added only if score(C) - max(score(A), score(B)) >= MARGIN.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARGIN = 2.0


def probe(work: Path, pristine: Path, only: list) -> None:
    out = work / "probed"
    out.mkdir(exist_ok=True)
    for blind in sorted((work / "blind").iterdir()):
        rid = blind.name
        if (only and rid not in only) or (out / f"{rid}.json").exists():
            continue
        task = json.loads((work / "runs" / rid / "meta.json").read_text())["task"]
        done = subprocess.run([sys.executable, "-B", str(HERE / "probes" / "probe.py"), task, "--pristine", str(pristine), "--patch",
                               str(blind / "patch.diff"), "--messages", str(blind / "messages.txt"), "--out", str(out / f"{rid}.json"),
                               "--scratch", str(work / "scratch" / rid)], capture_output=True, text=True)
        print(rid, task, done.stdout.strip() or done.stderr.strip()[-300:], flush=True)


def report(work: Path) -> dict:
    key = json.loads((work / "key" / "key.json").read_text())
    rows = []
    for row in key:
        rid = row["rid"]
        probed, judged = work / "probed" / f"{rid}.json", work / "judged" / f"{rid}.json"
        meta = work / "runs" / rid / "meta.json"
        if not (probed.exists() and judged.exists()):
            continue
        p, j = json.loads(probed.read_text()), json.loads(judged.read_text())
        rows.append({**row, "probe": p["total"], "judge": j["total"], "total": p["total"] + j["total"], "applied": p["applied"],
                     "committed": json.loads(meta.read_text())["committed"], "probe_points": p["points"], "judge_scores": j["scores"]})
    medians = {}
    for c in "ABC":
        for t in ("t1", "t2"):
            totals = [r["total"] for r in rows if r["condition"] == c and r["task"] == t]
            medians[f"{c}/{t}"] = {"median": statistics.median(totals) if totals else None, "n": len(totals), "totals": sorted(totals)}
    score = {c: statistics.mean(medians[f"{c}/{t}"]["median"] for t in ("t1", "t2")) if all(medians[f"{c}/{t}"]["median"] is not None for t in ("t1", "t2")) else None
             for c in "ABC"}
    decision = {}
    if all(v is not None for v in score.values()):
        decision["keep_process_and_evidence_prose"] = score["A"] - score["B"] >= MARGIN
        decision["add_root_file"] = score["C"] - max(score["A"], score["B"]) >= MARGIN
        decision["domain_text_gain_B_minus_C"] = round(score["B"] - score["C"], 2)
    result = {"margin": MARGIN, "replicates": rows, "medians": medians, "condition_score": score, "decision": decision}
    (work / "scorecard.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("mode", choices=["probe", "report"])
    parser.add_argument("--work", required=True)
    parser.add_argument("--pristine")
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args(argv)
    work = Path(args.work)
    if args.mode == "probe":
        probe(work, Path(args.pristine), args.only)
    else:
        print(json.dumps(report(work), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
