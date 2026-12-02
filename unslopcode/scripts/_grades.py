"""The evidence grades a rule can carry, and the corroboration a repo-convention proposal earns.

This is the one place that names the grades and sets the thresholds; the ledger schema repeats the list of grades (the
ledger guide has the table) and a test compares the schema's list with GRADES.

Grades. E1 to E5 grade a rule that rests on a source outside the repository. RC grades a rule that rests only on a
repository's own practice: it says the practice is consistent in that repository and nothing more. It does not say the
practice is good, and a repository can be consistently wrong. RC is never an E grade, so it cannot be read as one.

Corroboration is a reading of how well a repository's own history backs a practice as a shared habit, from the counts the
scan prints: the commits scanned, the authors who each added the practice more than a stray line, the commits that carried
it and the trend in its share of new sites. Its level is `strong`, `thin` or `none`. Only `strong` supports a proposal;
`thin` and `none` are never presented as support, and `none` is never proposed. Related tool hits are shown on the card and
do not change the level: a related check's hits say nothing about whether others follow the practice.
"""
from __future__ import annotations

from typing import NamedTuple, Optional

CATALOG_GRADES = ("E1", "E2", "E3", "E4", "E5")
REPO_CONVENTION_GRADE = "RC"
GRADES = CATALOG_GRADES + (REPO_CONVENTION_GRADE,)
REPO_CONVENTION_LABEL = "consistent in this repo"

# Thresholds. The proposal gate and the level both read these, nowhere else.
MIN_WINDOW_COMMITS = 10  # fewer commits cannot tell a habit from an import
MIN_AUTHORS = 2
MIN_AUTHOR_SITES = 3  # an author counts towards MIN_AUTHORS with this many sites in the practice, not one stray line
MIN_PRACTICE_COMMITS = 5  # commits that added a following site (by an author who reached MIN_AUTHOR_SITES); two commits are an import
TREND_MIN = 5  # sites added in each half of the window for a trend to be measured
TREND_STEP_PERCENT = 10  # points the share must move between halves to be rising or falling

_ENDING = {
    "strong": "It shows a shared habit in this repository, nothing more.",
    "thin": "Thin is not support.",
    "none": "None is not support.",
}


def supports(level: str) -> bool:
    """Only a strong corroboration supports a proposal."""
    return level == "strong"


class Corroboration(NamedTuple):
    level: str
    because: str
    reason: str  # why the practice is not proposed; empty when it is


def corroborate(verdict: str, verdict_reason: str, history_note: str, commits: int,
                authors: Optional[dict], trend: Optional[dict]) -> Corroboration:
    """The level for one practice, from its verdict and the history counts (`authors` and `trend` are None without history)."""
    if verdict != "consistent":
        return Corroboration("none", verdict_reason, verdict_reason)
    if authors is None or trend is None:
        return Corroboration("none", history_note,
                             f"{history_note}: author spread and trend are unknown, so this is a fact about the files and not a candidate")
    if commits < MIN_WINDOW_COMMITS:
        return Corroboration("none", f"only {commits} commits were scanned",
                             f"only {commits} commits were scanned; at least {MIN_WINDOW_COMMITS} are needed to tell a habit "
                             "from a one-off import (raise --max-commits if the history is longer)")
    if authors["substantial"] < MIN_AUTHORS:
        count = authors["substantial"]
        return Corroboration("none", f"{count} author(s) added {MIN_AUTHOR_SITES} or more sites in this way",
                             f"{count} author(s) added at least {MIN_AUTHOR_SITES} sites in this way within the {commits} commits "
                             f"scanned ({authors['following']} added any); one person's habit, or a few stray lines, "
                             "is not a repository convention")
    if authors["practice_commits"] < MIN_PRACTICE_COMMITS:
        count = authors["practice_commits"]
        return Corroboration("none", f"only {count} commits added a site in this way",
                             f"only {count} commits (of the {commits} scanned) added a site in this way, by authors with at least "
                             f"{MIN_AUTHOR_SITES} sites; at least {MIN_PRACTICE_COMMITS} are needed, since fewer look like an "
                             "import and not a habit")
    if trend["direction"] == "falling":
        return Corroboration("none", "its share of new sites is falling",
                             f"its share of added sites fell from {trend['older']['percent']}% to "
                             f"{trend['newer']['percent']}%; the repository may be moving away from it")
    known = trend["direction"] != "unknown"
    return Corroboration(
        "strong" if known else "thin",
        f"{authors['substantial']} authors each added {MIN_AUTHOR_SITES} or more sites in this way"
        + (f" and its share of new sites is {trend['direction']}" if known else "; the trend is not measurable"),
        "")


def card_line(level: str, because: str) -> str:
    """The line a card shows for a corroboration; thin and none say they are not support."""
    return f"Corroboration: {level} - {because}. {_ENDING[level]}"
