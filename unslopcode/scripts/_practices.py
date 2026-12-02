"""Load and apply the practice definitions of assets/conventions.yaml. No I/O beyond reading those files.

A practice names a place where a repository may do one thing in several ways (how test
files are named, how a caught exception is called) and the expressions that tell the ways
apart. A site is one file name or one line that shows one of those ways. Adding a practice
is adding an entry to the data file, or to a file given with `--practices`.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Pattern, Tuple

import inventory
import miniyaml
import schemalite

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "assets" / "conventions.schema.json"
DEFAULT_DATA = Path(__file__).resolve().parents[1] / "assets" / "conventions.yaml"
LOCAL_SLOT = "{local_modules}"
VALUE_LIMIT = 40


class DataError(Exception):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__("\n".join(self.problems))


class Variant(NamedTuple):
    name: str
    source: str
    regex: Pattern
    phrase: str


class Practice(NamedTuple):
    id: str
    title: str
    languages: Tuple[str, ...]
    over: str
    classes: Tuple[str, ...]
    subject: str
    only: Optional[Pattern]
    by: str
    variants: Tuple[Variant, ...]
    match: Optional[Pattern]
    ignore: Optional[Pattern]
    related_checks: Tuple[str, ...]
    instruction: str
    min_sites: int
    min_files: int
    min_share: int
    uses_local: bool


def case_of(name: str) -> Optional[str]:
    """The letter case of an identifier; None when it cannot show one (`run`, `x`, non-ASCII)."""
    core = name.strip("_$")
    if not core or not re.fullmatch(r"[A-Za-z0-9_$-]+", core):
        return None
    has_lower, has_upper = bool(re.search(r"[a-z]", core)), bool(re.search(r"[A-Z]", core))
    if "-" in core:
        return "kebab-case" if "_" not in core and not has_upper else "mixed"
    if "_" in core:
        if has_lower and has_upper:
            return "mixed"
        return "snake_case" if has_lower else "SCREAMING_SNAKE_CASE"
    if not has_upper:
        return None
    if not has_lower:
        return "SCREAMING_SNAKE_CASE" if len(core) > 1 else None
    return "camelCase" if core[0].islower() else "PascalCase"


def _compile(text: str, where: str, groups: Optional[int] = None) -> Pattern:
    try:
        pattern = re.compile(text.replace(LOCAL_SLOT, "x"), re.DOTALL)
    except re.error as error:
        raise DataError(f"{where}: not a valid regular expression ({error})") from None
    if groups is not None and pattern.groups != groups:
        raise DataError(f"{where}: needs exactly {groups} capture group(s), has {pattern.groups}")
    return pattern


def _check(entry: dict, where: str) -> None:
    problems = []
    by, over = entry["by"], entry["over"]
    if by == "variants":
        if "variants" not in entry:
            problems.append(f"{where}: by variants needs a variants list")
        if "match" in entry:
            problems.append(f"{where}: match belongs to by case and by value; by variants lists its own")
    else:
        if "match" not in entry:
            problems.append(f"{where}: by {by} needs a match expression with one capture group")
        if "variants" in entry:
            problems.append(f"{where}: variants belong to by variants only")
    if over == "lines" and "subject" in entry:
        problems.append(f"{where}: subject applies to paths only")
    if "{variant}" not in entry["instruction"]:
        problems.append(f"{where}.instruction: must hold {{variant}}")
    names = [variant["name"] for variant in entry.get("variants", [])]
    if len(set(names)) != len(names):
        problems.append(f"{where}.variants: names must differ")
    if problems:
        raise DataError(problems)


def build(entry: dict, where: str) -> Practice:
    _check(entry, where)
    variants = tuple(
        Variant(v["name"], v["match"], _compile(v["match"], f"{where}.variants[{i}].match"), v.get("phrase", v["name"]))
        for i, v in enumerate(entry.get("variants", []))
    )
    uses_local = LOCAL_SLOT in json.dumps(entry)
    return Practice(
        id=entry["id"], title=entry["title"], languages=tuple(entry["languages"]), over=entry["over"],
        classes=tuple(entry.get("classes", ["source"])), subject=entry.get("subject", "path"),
        only=_compile(entry["only"], f"{where}.only") if "only" in entry else None,
        by=entry["by"], variants=variants,
        match=_compile(entry["match"], f"{where}.match", 1) if "match" in entry else None,
        ignore=_compile(entry["ignore"], f"{where}.ignore") if "ignore" in entry else None,
        related_checks=tuple(entry.get("related_checks", [])), instruction=entry["instruction"],
        min_sites=entry.get("min_sites", 10), min_files=entry.get("min_files", 3),
        min_share=entry.get("min_share", 80), uses_local=uses_local,
    )


def load(paths: List[Path]) -> List[Practice]:
    """Every practice in `paths`, validated; one DataError lists all the problems found."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    practices: List[Practice] = []
    seen: Dict[str, str] = {}
    problems: List[str] = []
    for path in paths:
        try:
            data = miniyaml.loads(Path(path).read_text(encoding="utf-8").replace("\r\n", "\n"))
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{path}: cannot be read ({error.__class__.__name__})")
            continue
        except miniyaml.YamlError as error:
            problems.append(f"{path}: {error}")
            continue
        errors = schemalite.validate(schema, data)
        if errors:
            problems += [f"{path}: {error}" for error in errors]
            continue
        for index, entry in enumerate(data["practices"]):
            where = f"{path}: practices[{index}] ({entry['id']})"
            if entry["id"] in seen:
                problems.append(f"{where}: id already defined in {seen[entry['id']]}")
                continue
            seen[entry["id"]] = str(path)
            try:
                practices.append(build(entry, where))
            except DataError as error:
                problems += error.problems
    if problems:
        raise DataError(problems)
    return practices


def local_modules(files: List[str]) -> List[str]:
    """Top-level Python package and module names of the repository's own code."""
    names = set()
    for path in files:
        if not path.endswith(".py"):
            continue
        parts = path[:-3].split("/")
        names.add(parts[0])
        if parts[0] == "src" and len(parts) > 2:
            names.add(parts[1])
    return sorted(name for name in names if re.fullmatch(r"[A-Za-z_]\w*", name))


def bind_local(practice: Practice, modules: List[str]) -> Practice:
    """Fill the {local_modules} slot of a practice's expressions with the repository's own module names."""
    if not practice.uses_local:
        return practice
    alternation = "|".join(re.escape(name) for name in modules) or "(?!)"
    variants = tuple(
        v._replace(regex=re.compile(v.source.replace(LOCAL_SLOT, alternation), re.DOTALL)) for v in practice.variants
    )
    return practice._replace(variants=variants)


def reads_file(practice: Practice, path: str, language: Optional[str], path_class: str) -> bool:
    if language not in practice.languages or path_class not in practice.classes:
        return False
    return practice.only is None or bool(practice.only.search(path))


def subject_of(practice: Practice, path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    if practice.subject == "basename":
        return base
    if practice.subject == "stem":
        return base.split(".", 1)[0]
    return path


def classify(practice: Practice, text: str) -> Tuple[Optional[str], bool]:
    """(variant name, ignored): the way `text` does the thing, or None when it shows none."""
    if practice.by == "variants":
        for variant in practice.variants:
            if variant.regex.search(text):
                return variant.name, False
        return None, False
    found = practice.match.search(text)
    if not found or found.group(1) is None:
        return None, False
    name = found.group(1)
    if practice.ignore and practice.ignore.search(name):
        return None, True
    if practice.by == "case":
        case = case_of(name)
        return (case, False) if case else (None, True)
    return name[:VALUE_LIMIT], False


def phrase_of(practice: Practice, variant: str) -> str:
    for candidate in practice.variants:
        if candidate.name == variant:
            return candidate.phrase
    return variant


def extension_language(path: str) -> Optional[str]:
    return inventory.LANGUAGES.get(os.path.splitext(path)[1].lower())
