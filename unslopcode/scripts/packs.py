"""Show the org packs the repository carries and which rules they require, against the ledger. Read-only.

    packs.py [--repo DIR] [--file LEDGER] [--user-packs DIR] [--date YYYY-MM-DD] [--json]

Packs are read from <repo>/.<name>/packs/*.yaml and, when --user-packs names a folder, from that folder; nowhere else.
A pack marks catalog rules required. Each required rule is shown with the packs that require it and why, and where it
stands in the ledger as of --date (default: today): accepted, waived (a waiver stands through its expiry day) or
pending (not decided, set aside without a waiver, or set aside by a waiver that has expired, which makes it required
again). An id a pack names that is not in the catalog is reported and ignored. Exit status is 1 when a pack cannot be
read as written; the packs that could be read are still shown. This script reads and prints: it never downloads,
runs or writes a pack, a ledger or anything else, and makes no network call. See references/org-packs.md.
"""
from __future__ import annotations

import argparse
import datetime
import json
import sys
from pathlib import Path
from typing import Optional

import _packs
import ledger
from _config import LEDGER_DIR

PROVISIONAL = ("The pack format and what `required` does to a skip, a deviation and a waiver are provisional owner-delegated "
               "defaults that the owner may change.")


def ledger_entries(root: Path, file: Optional[str]) -> dict:
    """Rule id -> its ledger entry, {} when there is no ledger yet; a ledger that cannot be read is an error."""
    path = Path(file) if file else root / ledger.DEFAULT_FILE
    if not path.exists():
        return {}
    return {rule["id"]: rule for rule in ledger.load_valid(path)["rules"]}


def standing_text(entry: Optional[dict], today: str, state: str) -> str:
    waiver = entry.get("waiver") if entry else None
    if state == "accepted":
        return "accepted in the ledger"
    if state == "waived":
        return f"waived by {waiver['owner']} until {waiver['expiry']} ({waiver['reason']})"
    if entry is None:
        return "not in the ledger yet: accept it or record a waiver"
    return (f"status {entry['status']}: accept it or record a waiver" + _packs.expired_text(entry, today))


def build(root: Path, args) -> dict:
    today = _packs.valid_day(args.date) if args.date else datetime.date.today().isoformat()
    packset = _packs.load(root, Path(args.user_packs) if args.user_packs else None)
    entries = ledger_entries(root, args.file)
    required = []
    for rule_id in sorted(packset.required):
        entry = entries.get(rule_id)
        state = _packs.standing(entry, today)
        waiver = entry.get("waiver") if entry else None
        required.append({
            "id": rule_id,
            "packs": [{"name": req.pack, "reason": req.reason} for req in packset.required[rule_id]],
            "standing": state,
            "waiver": waiver,
            "_text": standing_text(entry, today, state),
        })
    return {
        "date": today,
        "packs": [{"name": pack.name, "publisher": pack.publisher, "file": pack.label} for pack in packset.packs],
        "required": required,
        "ignored": packset.ignored,
        "notices": packset.notices,
        "problems": packset.problems,
        "provisional": PROVISIONAL,
    }


def print_text(report: dict) -> None:
    print(PROVISIONAL)
    if not report["packs"] and not report["problems"]:
        print(f"no org packs found (looked in {LEDGER_DIR}/packs and any --user-packs folder)")
    for pack in report["packs"]:
        print(f"pack {pack['name']} by {pack['publisher']} ({pack['file']})")
    for entry in report["required"]:
        who = "; ".join(f"{item['name']}: {item['reason']}" for item in entry["packs"])
        print(f"\n{entry['id']}  required by {who}\n  {entry['_text']}")
    for item in report["ignored"]:
        print(f"ignored: {item['id']} named by {item['pack']} is {item['why']}")
    for note in report["notices"]:
        print(f"notice: {note}")


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="packs.py", description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".", help="repository root (default: current directory)")
    parser.add_argument("--file", help="ledger path (default: <repo>/<ledger dir>/rules.yaml)")
    parser.add_argument("--user-packs", metavar="DIR", help="also read the packs in this user-level folder")
    parser.add_argument("--date", metavar="DATE", help="the day to judge waivers by, YYYY-MM-DD (default: today)")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        report = build(Path(args.repo).resolve(), args)
    except (_packs.PackError, ledger.LedgerError) as error:
        for problem in error.problems:
            print(f"refused: {problem}", file=sys.stderr)
        return 1
    for problem in report["problems"]:
        print(f"refused: {problem}", file=sys.stderr)
    if args.json:
        print(json.dumps({key: value for key, value in report.items() if key != "required"} | {
            "required": [{key: value for key, value in entry.items() if key != "_text"} for entry in report["required"]]}, indent=2, sort_keys=True))
    else:
        print_text(report)
    return 1 if report["problems"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
