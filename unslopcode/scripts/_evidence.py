"""What a catalog source must say about itself, and the evidence a decision records.

A catalog source has a `kind` from the short list SOURCE_KINDS and a `verified_on`: the day a person or an agent
opened the source and it backed the rule as the rule is worded, or the word `unverified` when nobody has.
The date says when that reading happened. It does not say the source is still current, and nothing here checks the page.

Sources are written inside the rule that cites them, so a rule cannot name a source that is not defined; what can be
wrong is a source that is incomplete, and a rule with none. Shared by catalog.py, selfcheck.py and ledger.py.
"""
from __future__ import annotations

import datetime
import re

SOURCE_KINDS = ("standard", "tool-rule", "doc", "paper", "talk")  # the closed list for a catalog source
UNVERIFIED = "unverified"
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def is_day(value) -> bool:
    """True for a real calendar date written YYYY-MM-DD."""
    if not isinstance(value, str) or not _DAY.fullmatch(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def verified_on_problem(value) -> str:
    """What is wrong with a verified_on value, or "" when it is a real date or the word unverified."""
    if is_day(value) or value == UNVERIFIED:
        return ""
    return f"verified_on {value!r} is not a date written YYYY-MM-DD or the word {UNVERIFIED}"


def catalog_source_problems(entry: dict) -> list:
    """Every way the sources of one catalog entry fall short; each message names the source and the field."""
    sources = entry.get("sources")
    if not isinstance(sources, list) or not sources:
        return ["sources: a rule cites at least one source, and this one has none"]
    problems = []
    for position, source in enumerate(sources):
        label = f"sources[{position}]"
        if not isinstance(source, dict):
            problems.append(f"{label}: is not a mapping")
            continue
        ref = source.get("ref")
        label += f" ({ref})" if isinstance(ref, str) and ref.strip() else ""
        if not isinstance(ref, str) or not ref.strip():
            problems.append(f"{label}: ref is missing, so the source names nothing")
        if source.get("kind") not in SOURCE_KINDS:
            problems.append(f"{label}: kind {source.get('kind')!r} is not one of {', '.join(SOURCE_KINDS)}")
        if "verified_on" not in source:
            problems.append(f"{label}: verified_on is missing; give the day the source was opened and backed the rule, or {UNVERIFIED}")
        else:
            problem = verified_on_problem(source["verified_on"])
            if problem:
                problems.append(f"{label}: {problem}")
    return problems


def evidence_of(rule: dict) -> list:
    """The evidence a decision on this rule relies on: each source that carries a verified_on, as {ref, verified_on}.

    A source with no verified_on (a repository's own practice, or a rule copied from a catalog before dates existed)
    is left out; nothing is invented for it.
    """
    found = []
    sources = rule.get("sources")
    for source in sources if isinstance(sources, list) else []:
        if not isinstance(source, dict) or "verified_on" not in source:
            continue
        ref = source.get("ref")
        if isinstance(ref, str) and ref.strip():
            found.append({"ref": ref, "verified_on": source["verified_on"]})
    return found
