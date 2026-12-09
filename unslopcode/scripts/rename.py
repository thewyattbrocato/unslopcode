"""Apply the NAME constant in _config.py to everything derived from it.

Edit NAME, then run this script: it renames the skill directory and rewrites
each place listed in TARGETS and every use of the old name in the public pages
listed in PUBLIC_FILES. TARGETS and PUBLIC_FILES are the only places, besides the
constant itself, where selfcheck.py tolerates the name.

    rename.py [--dry-run]

--dry-run does every check the real run does, says what would change, and
changes nothing. The script takes no other argument; --help prints this usage
and renames nothing.
"""
from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

import _config
from validate_skill import validate_name

# (path relative to the skill directory, pattern whose groups are: 1 prefix, 2 name);
# the name is the end of each match, and a file may have several entries.
TARGETS = (
    (Path("SKILL.md"), re.compile(r"^(name: )(\S+)$", re.MULTILINE)),
    (Path("SKILL.md"), re.compile(r"(\bas in /)([a-z0-9-]+)(?=\.$)", re.MULTILINE)),
)

# The public pages: the landing page, the brand pages and the brand images, which have to say the product's name,
# the one-page site built from them, and the release scan's allowlist, which names a fixture path inside the skill folder
# (a path relative to the repository root, as a glob), and the recorded evaluation under evals/, whose tasks and
# frozen pre-registration say what the product is called. The name may appear anywhere in them, each use is rewritten
# here, and selfcheck.py tolerates the current name in them and nowhere else outside TARGETS.
PUBLIC_FILES = ("README.md", "docs/BRAND.md", "release/scan-allowlist.txt", "assets/*.svg",
                "assets/brand/*.svg", "site/*.html", "site/*.txt", "site/*.xml", "site/assets/*.svg",
                "evals/*", "evals/*/*", "evals/*/*/*")


def is_public(relative: Path) -> bool:
    """True for a path (relative to the repository root) that PUBLIC_FILES lists."""
    parts = relative.parts
    for pattern in PUBLIC_FILES:
        wanted = pattern.split("/")  # a `*` stands for part of one path component, never for a folder
        if len(wanted) == len(parts) and all(fnmatch.fnmatchcase(part, want) for part, want in zip(parts, wanted)):
            return True
    return False


def public_files(root: Path) -> list:
    """The files under root that PUBLIC_FILES lists, sorted."""
    return sorted(path for path in root.rglob("*") if path.is_file() and ".git" not in path.relative_to(root).parts
                  and is_public(path.relative_to(root)))


def use_of(name: str) -> "re.Pattern":
    """A use of the name as a word: not inside a longer name, such as a sibling project's `<name>-eval`."""
    return re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rename.py",
        description="Apply NAME from _config.py: rename the skill directory and rewrite the places in TARGETS.",
    )
    parser.add_argument("--dry-run", action="store_true", help="say what would change and change nothing")
    return parser


def main(argv: list) -> int:
    args = build_parser().parse_args(argv)
    skill_dir = Path(__file__).resolve().parents[1]
    new = _config.NAME
    errors = validate_name(new, None)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    if skill_dir.name == new:
        print(f"already named {new}")
        return 0
    destination = skill_dir.with_name(new)
    if destination.exists():
        print(f"{destination} already exists", file=sys.stderr)
        return 1
    rewrites = {}
    for relative, pattern in TARGETS:
        text = rewrites.get(skill_dir / relative)
        if text is None:
            text = (skill_dir / relative).read_text(encoding="utf-8")
        text, count = pattern.subn(lambda m: m[1] + new, text, count=1)
        if count != 1:
            print(f"{relative}: no match for the rename table", file=sys.stderr)
            return 1
        rewrites[skill_dir / relative] = text
    root = skill_dir.parent
    public = {}
    for path in public_files(root):
        text = path.read_text(encoding="utf-8")
        changed, count = use_of(skill_dir.name).subn(new, text)
        if count:
            public[path] = changed
    if args.dry_run:
        print(f"would rename {skill_dir.name} -> {new}")
        for path in rewrites:
            print(f"would rewrite {path.relative_to(skill_dir)}")
        for path in public:
            print(f"would rewrite {path.relative_to(root)}")
        return 0
    for path, text in {**rewrites, **public}.items():
        path.write_text(text, encoding="utf-8")
    skill_dir.rename(destination)
    print(f"renamed {skill_dir.name} -> {new}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
