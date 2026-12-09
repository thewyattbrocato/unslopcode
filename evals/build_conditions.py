#!/usr/bin/env python3
"""Build the three ablation conditions as clean one-commit repositories.

    build_conditions.py --repo REPO --base REV --out DIR

Each condition is `git archive REV` of REPO, with only the text under test changed, committed as one commit in a new
repository (no history, no remote), so the three differ in nothing but the files listed here.

    A  the tree as it is
    B  A without PROCESS_PROSE and EVIDENCE_RECORDS  (domain text only)
    C  B without DOMAIN_PROSE (SKILL.md kept as a frontmatter-only stub) plus the one-file root instructions
"""
from __future__ import annotations

import argparse
import io
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

PROCESS_PROSE = ["CONTRIBUTING.md", "VISION.md", "docs/IDEAS.md", ".github/pull_request_template.md"]
EVIDENCE_RECORDS = [
    "docs/detector-proof.md",
    "docs/python-catalog-spotcheck.md",
    "docs/TESTING.md",
    "tests/transcripts/inventory-sync.md",
    "tests/transcripts/invoice-api.md",
]
DOMAIN_PROSE = ["docs/REFERENCE.md", "unslopcode/references"]  # a directory is removed whole
SKILL = "unslopcode/SKILL.md"
IDENTITY = ["-c", "user.name=eval-agent", "-c", "user.email=eval-agent@example.invalid"]


def git(directory: Path, *args: str, env=None) -> str:
    done = subprocess.run(["git", *IDENTITY, "-C", str(directory), *args], capture_output=True, text=True, env=env)
    if done.returncode:
        sys.exit(f"git {' '.join(args)} failed: {done.stderr.strip()}")
    return done.stdout


def remove(root: Path, relative: str) -> None:
    target = root / relative
    if target.is_dir():
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()
    else:
        sys.exit(f"cannot remove {relative}: not in the tree")


def stub(skill: Path) -> None:
    """Frontmatter only: the tooling that finds the skill by its SKILL.md still works, and no instruction is left."""
    text = skill.read_text(encoding="utf-8")
    match = re.match(r"---\n.*?\n---\n", text, re.S)
    if not match:
        sys.exit("SKILL.md has no frontmatter")
    skill.write_text(match.group(0), encoding="utf-8")


def build(repo: Path, base: str, out: Path, label: str, root_file: Path) -> None:
    target = out / label
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    data = subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", base], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(target)
    if label in ("B", "C"):
        for relative in PROCESS_PROSE + EVIDENCE_RECORDS:
            remove(target, relative)
    if label == "C":
        for relative in DOMAIN_PROSE:
            remove(target, relative)
        stub(target / SKILL)
        shutil.copyfile(root_file, target / "CLAUDE.md")
    git(target, "init", "-q", "-b", "work")
    git(target, "add", "-A")
    env = {"GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z", "PATH": "/usr/bin:/bin"}
    git(target, "commit", "-q", "-m", "snapshot", env=env)
    print(label, git(target, "rev-parse", "HEAD").strip(), target)


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--root-file", default=str(Path(__file__).resolve().parent / "root-CLAUDE.md"))
    args = parser.parse_args(argv)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for label in "ABC":
        build(Path(args.repo), args.base, out, label, Path(args.root_file))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
