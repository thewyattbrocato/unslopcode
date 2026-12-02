"""Validate a skill directory against the Agent Skills specification.

A stdlib port of the rules in the reference validator (skills-ref, agentskills.io).
The reference tool needs third-party packages (strictyaml, click) and Python 3.11;
this project installs nothing and supports Python 3.10, so the same checks and
error messages are reimplemented here.

Known differences from the reference: the frontmatter fence must be a line of
its own, and the YAML subset is plain or quoted scalars plus one level of
`key: value` children under a key. Block scalars and flow style are rejected.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Optional

MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024
MAX_COMPATIBILITY_LENGTH = 500
ALLOWED_FIELDS = frozenset(
    {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}
)

_PAIR = re.compile(r"^([\w-]+):(?:\s+(.*))?$")
_SINGLE_QUOTED = re.compile(r"^'((?:[^']|'')*)'$")
_COMMENT = re.compile(r"\s+#.*$")


class ParseError(Exception):
    pass


def _scalar(text: str, number: int) -> str:
    if text.startswith('"'):
        try:
            value = json.loads(text)
        except ValueError:
            raise ParseError(f"line {number}: invalid double-quoted string") from None
        return value
    if text.startswith("'"):
        match = _SINGLE_QUOTED.match(text)
        if not match:
            raise ParseError(f"line {number}: invalid single-quoted string")
        return match.group(1).replace("''", "'")
    if text[0] in "|>":
        raise ParseError(f"line {number}: block scalars are not supported; use one line")
    if text[0] in "[{&*!%@`":
        raise ParseError(f"line {number}: unsupported YAML syntax; quote the value")
    text = _COMMENT.sub("", text)
    if ": " in text:
        raise ParseError(f"line {number}: quote values that contain ': '")
    return text


def _put(mapping: dict, key: str, value, number: int) -> None:
    if key in mapping:
        raise ParseError(f"line {number}: duplicate key '{key}'")
    mapping[key] = value


def _parse_mapping(lines: list) -> dict:
    result: dict = {}
    open_key: Optional[str] = None
    for number, raw in enumerate(lines, start=2):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        pair = _PAIR.match(stripped)
        if not pair:
            raise ParseError(f"line {number}: expected 'key: value'")
        key, text = pair.group(1), pair.group(2)
        value = _scalar(text, number) if text else ""
        if raw[0] in " \t":
            if open_key is None:
                raise ParseError(f"line {number}: unexpected indentation")
            if result[open_key] == "":
                result[open_key] = {}
            _put(result[open_key], key, value, number)
        else:
            _put(result, key, value, number)
            open_key = None if text else key
    return result


def parse_frontmatter(content: str) -> dict:
    lines = content.splitlines()
    if not lines or lines[0].rstrip() != "---":
        raise ParseError("SKILL.md must start with YAML frontmatter (---)")
    for end in range(1, len(lines)):
        if lines[end].rstrip() == "---":
            return _parse_mapping(lines[1:end])
    raise ParseError("SKILL.md frontmatter not properly closed with ---")


def validate_name(name, skill_dir: Optional[Path]) -> list:
    if not name or not isinstance(name, str) or not name.strip():
        return ["Field 'name' must be a non-empty string"]
    errors = []
    name = unicodedata.normalize("NFKC", name.strip())
    if len(name) > MAX_NAME_LENGTH:
        errors.append(
            f"Skill name '{name}' exceeds {MAX_NAME_LENGTH} character limit ({len(name)} chars)"
        )
    if name != name.lower():
        errors.append(f"Skill name '{name}' must be lowercase")
    if name.startswith("-") or name.endswith("-"):
        errors.append("Skill name cannot start or end with a hyphen")
    if "--" in name:
        errors.append("Skill name cannot contain consecutive hyphens")
    if not all(c.isalnum() or c == "-" for c in name):
        errors.append(
            f"Skill name '{name}' contains invalid characters. "
            "Only letters, digits, and hyphens are allowed."
        )
    if skill_dir is not None:
        dir_name = unicodedata.normalize("NFKC", skill_dir.name)
        if dir_name != name:
            errors.append(f"Directory name '{skill_dir.name}' must match skill name '{name}'")
    return errors


def validate_description(description) -> list:
    if not description or not isinstance(description, str) or not description.strip():
        return ["Field 'description' must be a non-empty string"]
    if len(description) > MAX_DESCRIPTION_LENGTH:
        return [
            f"Description exceeds {MAX_DESCRIPTION_LENGTH} character limit "
            f"({len(description)} chars)"
        ]
    return []


def validate_compatibility(compatibility) -> list:
    if not isinstance(compatibility, str):
        return ["Field 'compatibility' must be a string"]
    if len(compatibility) > MAX_COMPATIBILITY_LENGTH:
        return [
            f"Compatibility exceeds {MAX_COMPATIBILITY_LENGTH} character limit "
            f"({len(compatibility)} chars)"
        ]
    return []


def validate_metadata(metadata: dict, skill_dir: Optional[Path] = None) -> list:
    errors = []
    extra = set(metadata) - ALLOWED_FIELDS
    if extra:
        errors.append(
            f"Unexpected fields in frontmatter: {', '.join(sorted(extra))}. "
            f"Only {sorted(ALLOWED_FIELDS)} are allowed."
        )
    if "name" in metadata:
        errors.extend(validate_name(metadata["name"], skill_dir))
    else:
        errors.append("Missing required field in frontmatter: name")
    if "description" in metadata:
        errors.extend(validate_description(metadata["description"]))
    else:
        errors.append("Missing required field in frontmatter: description")
    if "compatibility" in metadata:
        errors.extend(validate_compatibility(metadata["compatibility"]))
    return errors


def validate(skill_dir: Path) -> list:
    """Return the validation errors for a skill directory; empty means valid."""
    skill_dir = Path(skill_dir)
    if not skill_dir.exists():
        return [f"Path does not exist: {skill_dir}"]
    if not skill_dir.is_dir():
        return [f"Not a directory: {skill_dir}"]
    skill_md = next(
        (p for p in (skill_dir / "SKILL.md", skill_dir / "skill.md") if p.exists()), None
    )
    if skill_md is None:
        return ["Missing required file: SKILL.md"]
    try:
        metadata = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
    except ParseError as error:
        return [str(error)]
    return validate_metadata(metadata, skill_dir)


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="validate_skill.py", description="Validate a skill directory against the Agent Skills specification.")
    parser.add_argument("skill_dir", help="the skill directory (the one that holds SKILL.md)")
    args = parser.parse_args(argv)
    errors = validate(Path(args.skill_dir))
    if errors:
        print(f"Validation failed for {args.skill_dir}:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(f"Valid skill: {args.skill_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
