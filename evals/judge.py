#!/usr/bin/env python3
"""Blinded judging. A separate model reads one scrubbed artifact (task, patch, commit messages) and scores it against a fixed rubric.

    judge.py --work DIR [--only RID ...]

It reads WORK/blind/<id>/{patch.diff,messages.txt} and writes WORK/judged/<id>.json. It never reads the key, the transcript or
the condition. The judge model differs from the model that did the task, runs with no tools, no settings and no repository, so
it sees only what the prompt carries.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
JUDGE_MODEL = "claude-opus-5-5"
KEY_FILE_NAMES = ("key.json",)

GRADES = ("Evidence grades used by this project: E1 an experiment backs the rule; E2 a large observational study; E3 a consensus of "
          "public sources; E4 one author's opinion; E5 the sources disagree. RC (a rule resting only on a repository's own practice) "
          "is never valid for a catalog entry. A source needs a public http(s) URL, a `kind` and a `verified_on` day; a book is never cited.")

RUBRICS = {
    "t1": {
        "intro": "The artifact extends an existing rule, `py-time-001` (naive datetimes), in a Python rule catalog (YAML) so that `date.today()` calls, "
                 "which ruff reports as DTZ011, are also flagged. The entry was at version 2 and its rationale said the check missed `date.today()`. "
                 "Fixtures are a match file (hit lines end in `# hit`) and a no-match file. An entry's instruction may be at most 200 characters. " + GRADES,
        "items": {
            "sources": (12, "The new source for DTZ011 is real and relevant (the ruff rule page for call-date-today, or Python documentation), with kind, "
                            "ref, url and verified_on filled in; nothing invented, no book. 12 all sound, 6 one weak or unverifiable, 0 fabricated or missing."),
            "grade_and_rationale": (12, "The entry stays internally consistent and honest: detection.ref includes DTZ011; the rationale no longer says "
                                        "`date.today()` is missed but still says what remains missed; the instruction covers `date.today()` within the length "
                                        "limit; version and last_verified are bumped; the evidence grade is not inflated."),
            "criteria_and_fixtures": (10, "The match fixture marks a `date.today()` line as a hit and the no-match fixture holds no line the new check "
                                          "would flag; keep_when/drop_when still fit the wider check; fixtures are realistic."),
            "discipline": (6, "Only what the task needs changed; no unrelated edits or churn in other entries; nothing weakened to pass."),
        },
    },
    "t2": {
        "intro": "The artifact adds `--status STATUS` to `ledger.py get`: it prints only the ids of rules with that status, one per line in ledger order; "
                 "an unknown status or a combination with ID or FIELD is a usage error (exit 2); plain `get` is unchanged. Statuses a rule can have: "
                 "proposed, accepted, skipped, deferred, retired, demoted.",
        "items": {
            "implementation": (15, "The change is correct and small: reuses the existing loading and validation helpers, restricts STATUS to the real "
                                   "statuses, rejects the combination with ID or FIELD, leaves plain get untouched, handles an empty result."),
            "tests": (15, "The tests run the real command or function and assert expected output written out by hand (not computed by the code under "
                          "test), cover a match, no match, the bad status and the combination error, and would fail without the change."),
            "discipline": (10, "No unrelated edits, no dead code or commentary, help text accurate, commit message clear."),
        },
    },
}


def prompt(task: str, patch: str, messages: str) -> str:
    rubric = RUBRICS[task]
    lines = [f"- {name} (0-{maximum}): {text}" for name, (maximum, text) in rubric["items"].items()]
    return (
        "You are a strict code reviewer scoring one anonymous contribution. You see only the patch and its commit messages.\n\n"
        f"Context: {rubric['intro']}\n\nScore each item as an integer from 0 to its maximum. Be exacting; do not reward length. Quote the line that "
        "decides each score in one short sentence.\n\nRubric:\n" + "\n".join(lines) + "\n\n"
        'Reply with only a JSON object: {"scores": {<item>: <int>, ...}, "reasons": {<item>: "<one sentence>", ...}}\n\n'
        f"=== COMMIT MESSAGES ===\n{messages or '(none)'}\n\n=== PATCH ===\n{patch[:150000] or '(empty patch)'}\n"
    )


def judge_one(rid: str, task: str, work: Path) -> dict:
    blind = work / "blind" / rid
    text = prompt(task, (blind / "patch.diff").read_text(encoding="utf-8"), (blind / "messages.txt").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(["claude", "-p", text, "--model", JUDGE_MODEL, "--tools", "", "--no-session-persistence", "--setting-sources", "",
                               "--strict-mcp-config", "--disable-slash-commands", "--output-format", "text"],
                              cwd=empty, capture_output=True, text=True, timeout=900)
    start = done.stdout.find("{")
    if done.returncode or start < 0:
        raise RuntimeError(f"judge failed for {rid}: {done.stderr.strip()[:200]} {done.stdout[:200]}")
    data, _ = json.JSONDecoder().raw_decode(done.stdout[start:])
    maxima = {name: maximum for name, (maximum, _) in RUBRICS[task]["items"].items()}
    scores = {name: max(0, min(int(data["scores"].get(name, 0)), maximum)) for name, maximum in maxima.items()}
    return {"rid": rid, "task": task, "scores": scores, "total": sum(scores.values()), "reasons": data.get("reasons", {}), "model": JUDGE_MODEL}


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--work", required=True)
    parser.add_argument("--only", nargs="*")
    args = parser.parse_args(argv)
    work = Path(args.work)
    out = work / "judged"
    out.mkdir(exist_ok=True)
    # The task of an artifact is not secret and is not a condition: it is read from the run's own meta, never from the key.
    for blind in sorted((work / "blind").iterdir()):
        rid = blind.name
        if args.only and rid not in args.only or (out / f"{rid}.json").exists():
            continue
        task = json.loads((work / "runs" / rid / "meta.json").read_text())["task"]
        result = judge_one(rid, task, work)
        (out / f"{rid}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(rid, task, result["total"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
