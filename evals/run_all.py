#!/usr/bin/env python3
"""Run every replicate of the ablation, each as a fresh non-interactive `claude -p`, and export a blinded artifact for each.

    run_all.py --conds DIR --work DIR [--parallel N] [--only RID ...]

DIR/conds/{A,B,C} come from build_conditions.py. Each replicate gets its own random run id and a private copy of its
condition's repository under WORK/runs/<id>/repo, a transcript at WORK/runs/<id>/transcript.jsonl, and a blinded artifact
(patch with no hashes, commit messages with no hashes) under WORK/blind/<id>/. The key from run id to (condition, task,
replicate) is written to WORK/key/key.json and is never read by probes.py or judge.py.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = "claude-sonnet-5-5"
EFFORT = "medium"
BUDGET_USD = "12"
TIMEOUT_SECONDS = 3000
REPLICATES = 3
TASKS = ("t1", "t2")
CONDITIONS = ("A", "B", "C")
SCHEDULE_SEED = 20261208


def prompt_for(task: str) -> str:
    return (HERE / "tasks" / "common.txt").read_text(encoding="utf-8").rstrip("\n") + "\n\n" + (HERE / "tasks" / f"{task}.txt").read_text(encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return done.stdout


def scrub(text: str, extra: list) -> str:
    """Remove what could name a condition, a branch, a commit or a machine: hashes, index lines, absolute paths, run folders."""
    text = re.sub(r"(?m)^index [0-9a-f]+\.\.[0-9a-f]+.*\n", "", text)
    text = re.sub(r"\b[0-9a-f]{7,40}\b", "<hash>", text)
    text = re.sub("|".join(f"/{root}/[^\\s\"']+" for root in ("Us" + "ers", "pri" + "vate", "t" + "mp")), "<path>", text)
    for word in extra:
        text = text.replace(word, "<x>")
    return text


def run_one(rid: str, condition: str, task: str, conds: Path, work: Path) -> dict:
    run_dir = work / "runs" / rid
    repo = run_dir / "repo"
    run_dir.mkdir(parents=True)
    shutil.copytree(conds / condition, repo, symlinks=True)
    base = git(repo, "rev-parse", "HEAD").strip()
    for key, value in (("user.name", "eval-agent"), ("user.email", "eval-agent@example.invalid")):
        subprocess.run(["git", "-C", str(repo), "config", key, value], check=True)
    # The parent's environment carries the login; the variables that name the parent's session or notes folder are dropped, so a
    # replicate shares no session or memory with anything.
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_PID")}
    env.update(PATH=f"{work.parent}/venv/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", CLAUDE_CODE_DISABLE_AUTO_MEMORY="1",
               PYTHONDONTWRITEBYTECODE="1")
    command = ["claude", "-p", "--model", MODEL, "--effort", EFFORT, "--output-format", "stream-json", "--verbose",
               "--no-session-persistence", "--setting-sources", "project", "--strict-mcp-config", "--disable-slash-commands",
               "--permission-mode", "bypassPermissions", "--max-budget-usd", BUDGET_USD]
    started = time.time()
    status = "finished"
    with open(run_dir / "transcript.jsonl", "w", encoding="utf-8") as transcript, open(run_dir / "stderr.txt", "w") as errors:
        try:
            # The prompt goes in on stdin, so the process list shows no test command line for another lane's `pkill -f` to match.
            done = subprocess.run(command, input=prompt_for(task), text=True, cwd=str(repo), env=env, stdout=transcript, stderr=errors, timeout=TIMEOUT_SECONDS)
            code = done.returncode
        except subprocess.TimeoutExpired:
            code, status = 124, "timeout"
    seconds = round(time.time() - started)
    # The artifact is whatever the repository holds now against the snapshot, committed or not.
    subprocess.run(["git", "-C", str(repo), "add", "-A"], capture_output=True)
    patch = git(repo, "diff", "--cached", "--binary", base)
    messages = git(repo, "log", f"{base}..HEAD", "--format=%B%n-----")
    uncommitted = bool(git(repo, "status", "--porcelain", "--untracked-files=no").strip()) and not messages.strip()
    blind = work / "blind" / rid
    blind.mkdir(parents=True)
    extra = ["work", "snapshot", "eval-agent", "eval-agent@example.invalid"]
    (blind / "patch.diff").write_text(scrub(patch, extra[:2]), encoding="utf-8")
    (blind / "messages.txt").write_text(scrub(messages, extra[:2]), encoding="utf-8")
    meta = {"rid": rid, "condition": condition, "task": task, "base": base, "exit_code": code, "status": status, "seconds": seconds,
            "committed": bool(messages.strip()), "uncommitted_changes_only": uncommitted}
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--conds", required=True)
    parser.add_argument("--work", required=True)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--only", nargs="*", help="run only these run ids from an existing key (a resume)")
    args = parser.parse_args(argv)
    conds, work = Path(args.conds), Path(args.work)
    key_file = work / "key" / "key.json"
    if key_file.exists():
        key = json.loads(key_file.read_text())
    else:
        jobs = [(c, t, r) for c in CONDITIONS for t in TASKS for r in range(1, REPLICATES + 1)]
        random.Random(SCHEDULE_SEED).shuffle(jobs)
        key = [{"rid": uuid.UUID(int=random.Random(SCHEDULE_SEED + n).getrandbits(128)).hex[:12], "condition": c, "task": t, "replicate": r}
               for n, (c, t, r) in enumerate(jobs)]
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text(json.dumps(key, indent=2) + "\n")
    todo = [row for row in key if (not args.only or row["rid"] in args.only) and not (work / "runs" / row["rid"] / "meta.json").exists()]
    print(f"{len(todo)} replicates to run, {args.parallel} at a time", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futures = {pool.submit(run_one, row["rid"], row["condition"], row["task"], conds, work): row for row in todo}
        for future in concurrent.futures.as_completed(futures):
            row = futures[future]
            try:
                meta = future.result()
                print(f"done {row['rid']} {meta['status']} exit={meta['exit_code']} {meta['seconds']}s", flush=True)
            except Exception as problem:  # a failed replicate is reported, never silently dropped
                print(f"FAILED {row['rid']}: {problem}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
