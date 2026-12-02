"""Sample ledgers for the ledger tests. The format id always comes from _config."""
from __future__ import annotations

import copy

import _config


def counts(accepted=0, skipped=0, deferred=0, deviations=0) -> dict:
    return {"accepted": accepted, "skipped": skipped, "deferred": deferred, "deviations": deviations}


def rule(**overrides) -> dict:
    """One valid accepted, enforced rule; keyword arguments replace top-level fields."""
    base = {
        "id": "py-err-001",
        "version": 1,
        "title": "Do not swallow errors in except blocks",
        "status": "accepted",
        "tier": "enforced",
        "severity": "high",
        "scope": {"paths": ["src/**"], "exclude": ["src/generated/**"], "languages": ["python"]},
        "instruction": "Never leave an except block empty; handle, re-raise, or log the error with context.",
        "rationale": "Silent failures make a failed load look like success and move the bug far from its cause.",
        "sources": [
            {
                "kind": "tool-rule",
                "ref": "ruff S110 try-except-pass",
                "url": "https://docs.astral.sh/ruff/rules/try-except-pass/",
            }
        ],
        "evidence_grade": "E3",
        "last_verified": "2026-11-07",
        "origin": "built-in",
        "detection": {"method": "ruff", "ref": "S110", "baseline": 3, "last_count": 3},
        "decision": {"date": "2026-11-08", "note": "Accepted; fix the two service sites now."},
        "history": [{"date": "2026-11-08", "summary": "added as accepted"}],
        "counts": counts(accepted=1),
    }
    base.update(overrides)
    return base


def ledger(*rules) -> dict:
    return {
        "format": _config.SCHEMA_FORMAT,
        "school": {"default": "neutral", "overrides": {"function-size": "deep-modules"}},
        "budget": {"instructed_max": 15, "proposals_per_session": 5},
        "export": {"targets": ["agents-md"], "check_command": "ruff check src"},
        "packs": [],
        "rules": list(rules),
    }


def skipped_contested() -> dict:
    return rule(
        id="ts-fn-001",
        title="Keep functions under 20 lines",
        status="skipped",
        tier="advisory",
        severity="low",
        scope={"paths": ["src/**"]},
        instruction="Split functions longer than 20 lines.",
        rationale="Proposed from one 40-line handler; the repo prefers fewer, deeper functions.",
        sources=[{"kind": "repo-convention", "ref": "handlers in src/, most longer than 20 lines"}],
        contested={"positions": ["very short functions", "deep modules"], "chosen": "deep modules (do not adopt)"},
        evidence_grade="E5",
        origin="repo",
        detection={"method": "eslint", "ref": "max-lines-per-function"},
        decision={"date": "2026-11-08", "note": "Not for this repo."},
        history=[],
        counts=counts(skipped=1),
    )


def deferred_and_retired() -> list:
    return [
        rule(
            id="py-sql-001",
            title="Use parameterized queries",
            status="deferred",
            decision={"date": "2026-11-08", "revisit_after": "2027-01-15"},
            history=[
                {"date": "2026-11-08", "summary": "added as accepted"},
                {"date": "2026-11-08", "summary": "status accepted -> deferred"},
            ],
            counts=counts(accepted=1, deferred=1),
        ),
        rule(
            id="py-old-001",
            title="Superseded naming rule",
            status="retired",
            tier="advisory",
            superseded_by="py-err-001",
            history=[{"date": "2026-11-09", "summary": "retired in favour of py-err-001"}],
            counts=counts(accepted=1),
        ),
    ]


def positive_samples() -> dict:
    return {
        "empty": ledger(),
        "one rule": ledger(rule()),
        "contested and skipped": ledger(rule(), skipped_contested()),
        "deferred and retired": ledger(rule(), *deferred_and_retired()),
        "model-judged advisory": ledger(
            rule(id="py-judge-001", tier="advisory", detection={"method": "llm-review"})
        ),
        "proposed without a decision": ledger(
            {k: v for k, v in rule(id="py-new-001", status="proposed").items() if k not in ("decision", "counts")}
        ),
    }


def mutated(data: dict, edit) -> dict:
    """Deep copy of data after edit(copy) has changed it."""
    result = copy.deepcopy(data)
    edit(result)
    return result


def v0_ledger() -> dict:
    """The layout before the fields added in 4.4: no packs, origin, evidence_grade, last_verified."""
    data = ledger(rule(), skipped_contested())
    del data["packs"]
    data["format"] = _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@0"
    for old in data["rules"]:
        for added in ("origin", "evidence_grade", "last_verified", "counts"):
            del old[added]
    return data


# Assisted-by: Claude Code (agent worker), approved by the project owner
def v1_ledger() -> dict:
    """The layout before the book source kind was removed."""
    data = ledger(
        rule(
            sources=[
                {"kind": "book", "ref": "Example book citation", "note": "kept as written"},
                {
                    "kind": "tool-rule",
                    "ref": "ruff S110 try-except-pass",
                    "url": "https://docs.astral.sh/ruff/rules/try-except-pass/",
                },
                {"kind": "book", "ref": "Second example citation", "url": "https://example.com/second"},
            ]
        ),
        skipped_contested(),
    )
    data["format"] = _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@1"
    data["school"] = {"default": "small-functions", "overrides": {"function-size": "deep-modules", "naming": "none"}}
    data["rules"][1]["sources"] = [{"kind": "book", "ref": "Example book citation"}]
    data["rules"][1]["history"] = [{"date": "2026-11-08", "summary": "added as skipped"}]
    for old in data["rules"]:
        del old["counts"]
    return data


def counts_of(data: dict, rule_id: str) -> dict:
    return next(entry for entry in data["rules"] if entry["id"] == rule_id)["counts"]


# Assisted-by: Claude Code (agent worker), approved by the project owner
def v2_ledger() -> dict:
    """The layout before decision counts and before waiver.who became waiver.owner.

    py-err-001 went deferred, accepted, skipped, accepted, so its history shows
    two accepted, one skipped and one deferred decision. ts-fn-001 was skipped
    with no history. py-new-001 was never decided.
    """
    history = [
        {"date": "2026-10-01", "summary": "added as deferred"},
        {"date": "2026-10-05", "summary": "status deferred -> accepted"},
        {"date": "2026-10-09", "summary": "status accepted -> skipped"},
        {"date": "2026-11-08", "summary": "status skipped -> accepted"},
        {"date": "2026-11-08", "summary": "tier enforced -> instructed"},
    ]
    proposed = {k: v for k, v in rule(id="py-new-001", status="proposed", history=[]).items() if k != "decision"}
    data = ledger(rule(history=history), skipped_contested(), proposed)
    data["format"] = _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@2"
    for old in data["rules"]:
        del old["counts"]
    data["rules"][0]["waiver"] = {"who": "platform team", "reason": "migration in flight", "expiry": "2027-06-30"}
    return data


# Assisted-by: Claude Code (agent worker), approved by the project owner
def downgrade_to_v2(data: dict) -> dict:
    """Turn a current ledger, in place, into the rules@2 layout: no counts, the waiver key `who`."""
    for old in data["rules"]:
        old.pop("counts", None)
        waiver = old.get("waiver")
        if waiver and "owner" in waiver:
            waiver["who"] = waiver.pop("owner")
    data["format"] = _config.SCHEMA_FORMAT.rsplit("@", 1)[0] + "@2"
    return data
