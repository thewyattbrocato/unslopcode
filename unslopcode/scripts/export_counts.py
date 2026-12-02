"""Write the decision counts as a small JSON file the user can read and share by hand.

    export_counts.py [--repo DIR] [--file LEDGER] [--out PATH] [--overwrite] [--date YYYY-MM-DD] [--write]

Without --write nothing is written: the exact file goes to stdout, so the user reads what would be shared.
--write puts it at --out (default: counts.json in the repository's ledger folder, <repo>/.<name>/), says where, and
asks the user to read it and share it by hand. This script never sends anything and makes no network call.

The output path must resolve inside the repository, so --out can never write elsewhere. A file that exists is kept unless
--overwrite is given, and even then only a counts file this command wrote is replaced (it is told by its own keys).
Never written: a folder, a symlink or anything below one, the ledger, AGENTS.md, CLAUDE.md, anything under .git, a file of
the skill or the file demote.py writes. The file is written to a temporary file in its own folder and renamed into place.
A refusal says why, exits 1 and changes nothing.

The file holds, per catalog rule id, how many times the user accepted, skipped and deferred it and how many of the
skips were deliberate deviations, taken from the ledger's own counts (rules@3), plus a fingerprint of the catalog
the ids come from ("unknown" when a catalog file cannot be read or there is none; the export still succeeds), the ledger format
number and the day of the export. Rules that are not in the built-in
catalog (the user's own, a pack's) are never named: one `other_rules` entry adds up how many there are and their
counts. A rule with no decision has no row.

The file is built only from the fields below; nothing else in the ledger or the repository is read into it, so
no code, path, repository name or address, branch or author name, note, reason, title or waiver owner can reach it.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import catalog
import ledger
from _config import DEFAULT_SKILLS_DIR, DEMOTED_SKILL
from export import AGENTS, CLAUDE

COUNTS_FORMAT = 1
FILE_KEYS = frozenset({"catalog_version", "counts_format", "exported", "ledger_schema", "other_rules", "rules"})
FILE_MAX_BYTES = 100_000  # a counts file is far smaller; a bigger file is not one
SKILL_DIR = Path(__file__).resolve().parents[1]
GUARDED_NAMES = frozenset({AGENTS.casefold(), CLAUDE.casefold()})
COUNT_FIELDS = ("accepted", "skipped", "deferred", "deviations")
CATALOG_DIGEST_LENGTH = 12
DIGEST_UNKNOWN = "unknown"
OUT_NAME = "counts.json"
SHARE_NOTE = "Read it, then share it by hand if you choose to; this script never sends it anywhere."


class CountsError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


def catalog_versions() -> Tuple[Dict[str, Optional[int]], List[str]]:
    """Rule id -> version of every entry in the built-in catalog files, and a problem for what could not be read.

    Never raises: a file that cannot be read, or an entry with no id or no integer version, is a problem.
    """
    versions: Dict[str, Optional[int]] = {}
    problems: List[str] = []
    try:
        paths = sorted(catalog.CATALOG_DIR.glob("*.yaml"))
    except Exception:
        return versions, ["the catalog folder cannot be read"]
    if not paths:
        return versions, ["the catalog folder is missing or holds no catalog file"]
    for path in paths:
        try:
            data = ledger.load(path)
            entries = list(data.get("entries", []) if isinstance(data, dict) else data)
        except Exception:
            problems.append(f"{path.name} cannot be read as a catalog file")
            continue
        for entry in entries:
            rule_id = entry.get("id") if isinstance(entry, dict) else None
            if not isinstance(rule_id, str):
                problems.append(f"{path.name} has an entry with no id")
                continue
            version = entry.get("version")
            if type(version) is not int:
                problems.append(f"{path.name}: {rule_id} has no integer version")
            versions[rule_id] = version if type(version) is int else None
    return versions, problems


def catalog_fingerprint(versions: Dict[str, Optional[int]], problems: List[str]) -> str:
    """A short digest of the sorted `id@version` pairs, so two files can tell whether their ids mean the same rules.

    "unknown" when the catalog could not be read in full: a digest of part of it would claim a catalog it is not.
    """
    if problems:
        return DIGEST_UNKNOWN
    text = "\n".join(f"{rule_id}@{versions[rule_id]}" for rule_id in sorted(versions))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:CATALOG_DIGEST_LENGTH]


def decision_counts(rule: dict) -> Dict[str, int]:
    """Only the four counts of a rule, each a non-negative integer; a proposed rule has none."""
    found = rule.get("counts") if isinstance(rule.get("counts"), dict) else {}
    return {field: found[field] if type(found.get(field)) is int and found[field] > 0 else 0 for field in COUNT_FIELDS}


def build(data: dict, versions: Dict[str, Optional[int]], digest: str, day: str) -> dict:
    rows, other = [], {"rules": 0, **{field: 0 for field in COUNT_FIELDS}}
    for rule in sorted(data["rules"], key=lambda r: r["id"]):
        counts = decision_counts(rule)
        if not any(counts.values()):
            continue
        if rule["id"] in versions:
            rows.append({"id": rule["id"], **counts})
        else:
            other["rules"] += 1
            for field in COUNT_FIELDS:
                other[field] += counts[field]
    return {
        "counts_format": COUNTS_FORMAT,
        "catalog_version": digest,
        "ledger_schema": ledger.CURRENT_VERSION,
        "exported": day,
        "rules": rows,
        "other_rules": other,
    }


def render(document: dict) -> str:
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def parse_day(text: str) -> str:
    try:
        return datetime.date.fromisoformat(text).isoformat() if len(text) == 10 else ""
    except ValueError:
        return ""


def target_path(args, root: Path) -> Tuple[Path, bool]:
    if args.out:
        return Path(os.path.abspath(args.out)), False
    return root / ledger.DEFAULT_FILE.parent / OUT_NAME, True


def inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def same_file(first: Path, second: Path) -> bool:
    try:
        return first == second or os.path.samefile(first, second)
    except OSError:
        return False


def written_by_this_command(path: Path) -> bool:
    """True when the file is JSON whose keys are exactly the ones this command writes; no other file looks like that."""
    try:
        if not path.is_file() or path.stat().st_size > FILE_MAX_BYTES:
            return False
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return False
    return isinstance(data, dict) and set(data) == FILE_KEYS and type(data["counts_format"]) is int


def target_problem(path: Path, root: Path, source: Path, overwrite: bool, default: bool) -> Optional[str]:
    """Why the file may not be written at `path`, or None. Nothing is created or changed to find out."""
    for part in (path, *path.parents):  # a link below the repository, in the folder chain or as the file itself
        if part.is_symlink() and inside(Path(os.path.realpath(part.parent)), root):
            return f"{path}: {part} is a symlink; refusing to write through a symlink"
    real = Path(os.path.realpath(path.parent)) / path.name
    if not inside(real.parent, root):
        return f"{path}: outside the repository {root}; the counts file is written inside the repository only"
    if any(part.casefold() == ".git" for part in real.relative_to(root).parts):
        return f"{path}: refusing to write inside .git"
    if path.name.casefold() in GUARDED_NAMES:
        return f"{path}: refusing to write over or create an {AGENTS} or {CLAUDE}"
    if inside(real, SKILL_DIR):
        return f"{path}: refusing to write inside the skill's own folder"
    ledgers = [source, root / ledger.DEFAULT_FILE]
    if any(same_file(real, Path(os.path.realpath(one))) for one in ledgers):
        return f"{path}: refusing to write over the rules ledger"
    if same_file(real, root / DEFAULT_SKILLS_DIR / DEMOTED_SKILL / "SKILL.md"):
        return f"{path}: refusing to write over the skill file that demote.py writes"
    if path.is_dir():
        return f"{path}: is a folder, not a file"
    if path.exists():
        if not path.is_file():
            return f"{path}: is not a regular file"
        if not overwrite:
            return f"{path}: already exists; it is kept. Choose another --out, or pass --overwrite to replace a counts file this command wrote"
        if not written_by_this_command(path):
            return f"{path}: exists and was not written by this command; it is kept even with --overwrite"
    if not default and not path.parent.is_dir():
        return f"{path}: the folder {path.parent} does not exist"
    return None


def write(path: Path, text: str, make_folder: bool) -> None:
    """Only after target_problem() found nothing: make the default folder, then temporary file and atomic rename."""
    try:
        if make_folder:
            path.parent.mkdir(exist_ok=True)
        ledger.write_atomic(path, text.encode("utf-8"))
    except OSError as error:
        raise CountsError(f"{path}: cannot write it: {error.strerror or error}") from None


def run(args) -> int:
    day = parse_day(args.date) if args.date else datetime.date.today().isoformat()
    if not day:
        raise CountsError(f"--date {args.date!r} is not a day written YYYY-MM-DD")
    root = Path(args.repo).resolve()
    source = Path(args.file) if args.file else root / ledger.DEFAULT_FILE
    versions, problems = catalog_versions()
    if problems:
        print(f"note: catalog_version is written as {DIGEST_UNKNOWN}: {'; '.join(problems)}", file=sys.stderr)
    text = render(build(ledger.load_valid(source), versions, catalog_fingerprint(versions, problems), day))
    path, default = target_path(args, root)
    if not args.write:
        sys.stdout.write(text)
        print(f"dry run: nothing written; rerun with --write to write it to {path}", file=sys.stderr)
        print(SHARE_NOTE, file=sys.stderr)
        return 0
    problem = target_problem(path, root, source, args.overwrite, default)
    if problem:
        raise CountsError(problem)
    write(path, text, default)
    print(f"wrote {path}")
    print(SHARE_NOTE, file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="export_counts.py", description=__doc__.split("\n")[0])
    parser.add_argument("--repo", default=".", help="repository root (default: current directory)")
    parser.add_argument("--file", help="ledger path (default: <repo>/<ledger dir>/rules.yaml)")
    parser.add_argument(
        "--out", help=f"where --write puts the file, inside the repository only (default: {OUT_NAME} in <repo>/{ledger.DEFAULT_FILE.parent})",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="with --write, replace a file that exists, but only a counts file this command wrote; never any other file",
    )
    parser.add_argument("--date", help="the export day, YYYY-MM-DD (default: today)")
    parser.add_argument("--write", action="store_true", help="write the file; the default only prints it")
    return parser


def main(argv: list) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except (ledger.LedgerError, CountsError) as error:
        for problem in error.problems:
            print(f"refused: {problem}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
