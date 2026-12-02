# Vision

This project is an Agent Skill.
Pointed at a codebase, it helps clean the code up and proposes coding rules for AI coding agents one at a time.
Each rule comes with a source and an evidence grade (E1 to E5, or RC for a rule that rests only on a repository's own practice).
A tool-checked rule also comes with the repository's own evidence and a check that can fail.
A model-judged rule says so plainly, comes with no repository evidence and is advisory by default.
The user decides rule by rule, and decisions go to a ledger the user owns.
A user who keeps a repository convention over a catalog rule records it as a deliberate deviation with a reason.
An org pack installed by the org's own tooling may mark a rule required.
The user can still waive a required rule, and the waiver records an owner, a reason and an expiry.
The pack format and how a required rule meets a skip, a deviation and a waiver are provisional owner-delegated defaults that the owner may change.
A model-judged rule is exported only when the user explicitly picks it, as one prose line inside the export budget, still labelled as unchecked.
Decisions are exported to a managed block in `AGENTS.md`.
Claude Code reads `CLAUDE.md`, so a one-line `@AGENTS.md` import there is recommended.
The first languages are Python and TypeScript/JavaScript.
Another agent host that reads `AGENTS.md` is named in the README only when a reviewed dry-run transcript backs it, and that is a compatibility claim, never an effectiveness claim.

## Local by default

The skill's own scripts use only the Python standard library and make no network calls.
The skill sends no telemetry.
It keeps counts of accepted, skipped and deferred decisions per rule id in the user's own ledger, and offers to demote a rule only on evidence.
Skipped means the user declined a rule, and a skipped rule is never proposed again in that repository.
Demoting a rule means moving it out of the always-on file, `AGENTS.md`, and into a skill.
The user can export the decision counts as a small file with no code, paths or repository names, read it, and share it by hand; the skill itself never sends it.
The skill never fetches an org pack.
The coding agent that runs the skill still sends file contents to its own model provider; that part is outside this project.

## What we take

- Rules with a source, an honest evidence grade, and must-match and must-not-match fixtures, or an honest model-judged label.
- Detector adapters for existing tools, run as separate processes.
- Standard-library checks the project writes for rules no installed tool covers, each with fixtures.
- Catalogs for new languages.
- Rules proposed from a repository's own consistent practice, labelled repo-convention and shown with counts, sample sites, spread across authors, the trend in recent commits and any hits from installed tools or catalog rules; the skill reports how widely and how steadily the practice is followed, not whether it looks deliberate, and never claims it is good.
- Batched fixes for an accepted rule: only fixes the tool marks safe, risk-ranked so the first diff shown holds the riskiest sites, one commit per batch, tests run before and after with a red run reverting the batch, a check that every changed line belongs to a reported site, sites in untested code handled one at a time, and safeguards that assume the user did not read the batch: a size cap per batch, an automatic revert when any check fails, and a summary that lists every batch with the single command that undoes it.
- Contributions drafted by a coding agent, when they are labelled agent-written, pass the checks and get an independent review.
- Bug fixes and new checks, each with a test that plants the problem and fails if the fix or check is undone.
- Changes backed by evidence: a measurement, a reproduction or a reviewed comparison.

## What we refuse

- Rules that are opinion without a source.
- Book text, paywalled material and anything with page locators.
- Books as public citations: a rule cites public sources such as standards, tool documentation, papers and public talks, and books inform only a private evidence trail.
- Rule text derived from share-alike or non-commercial sources; such a source appears at most as a link.
- Tests written by an agent and not labelled as agent-written.
- Claims of productivity multipliers.
- A published result from development fixtures presented as a finding.
- Scope creep into a general linter.
  The skill proposes and records rules and writes its own check only where no installed tool covers the rule.

## Evidence honesty

The before/after evaluation is a separate project, the evaluation project, kept apart so its fixtures stay blind to the agents that build and run the skill, and this repository never holds its seeded fixtures.
The maintainer may review the held-out fixtures before the pre-registration is frozen, and no agent under test or agent that builds the skill ever sees them.
No effectiveness evaluation has been run yet, so the project makes no claim that the skill improves code or speed.
Rubric scores from dry runs are directional only.
A claim that the skill helps is made only after a fixed, pre-registered comparison on fresh runs of held-out fixtures, and a null result is reported as plainly as a gain.
Counts from real sessions, such as unused imports removed with tests green before and after, may be shown as facts about that session and never as proof that the skill caused them.
A rule's rationale says what its check matches and what it misses, and claims nothing the check does not measure.
A check with no objective pass or fail says so instead of pretending to measure.
Tool-checked rules are proposed first, and a model-judged rule is shown only after them and only when the user asks to see it.

## Independence

This is an independent project.
It is not affiliated with, endorsed by or written on behalf of any employer or company.

## Contributing

Contributions are welcome under these rules; see `CONTRIBUTING.md`.
The license is Apache-2.0.
