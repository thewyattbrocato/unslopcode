# Pre-registration: which agent-facing text earns its place

This file is committed before any replicate runs and is not edited afterwards. A change after the first run would be a new
file with a new date, and the scorecard would say which one it used.

## Question

For an AI coding agent making a real change in this repository, does the prose that sits in the tree raise the quality of the
change? The prose is the repository's own text: contributor policy, ideas and evidence pages, the skill's own SKILL.md and
references, and the reference spec. The repository has no root `AGENTS.md`, `CLAUDE.md` or editor rule file, so an agent sees
only the prose it opens.

## Text sets

Base commit: `5b76901` (the tree this audit started from). `build_conditions.py` builds each condition from it.

| Set | Files | Bytes |
|---|---|---|
| PROCESS_PROSE | `CONTRIBUTING.md`, `VISION.md`, `docs/IDEAS.md`, `.github/pull_request_template.md` | 20,316 |
| EVIDENCE_RECORDS | `docs/detector-proof.md`, `docs/python-catalog-spotcheck.md`, `docs/TESTING.md`, `tests/transcripts/*.md` | 116,007 |
| DOMAIN_PROSE | `docs/REFERENCE.md`, `unslopcode/SKILL.md` and `unslopcode/references/*.md` | 203,922 |
| PUBLIC_FACE | `README.md`, `SECURITY.md`, `docs/BRAND.md`, `LICENSE`, `NOTICE` | 19,815 for the three markdown files; not ablated |

`README.md` and the other public-face files are never removed in any condition: tests, the generated site and the release
build need them, and they are the project's face for people, not instructions for an agent.

## Conditions

Each condition is one commit in a new repository (no history, no remote), so the three differ in nothing but these files.

- **A** (full): the tree as it is.
- **B** (domain only): A without PROCESS_PROSE and EVIDENCE_RECORDS.
- **C** (minimal root): B without DOMAIN_PROSE, with `unslopcode/SKILL.md` cut to its frontmatter (tooling that finds the skill
  by that file still starts), plus one root `CLAUDE.md`, the text of `evals/root-CLAUDE.md` (937 bytes). Claude Code loads a
  root `CLAUDE.md` into the session by itself; a smoke run confirmed it (the agent quoted a marker word from it without reading
  a file). C is therefore the only condition with text injected into the prompt. A and B inject nothing.

Known confound, stated now: tools in the repository require some of this prose to exist (`selfcheck.py` reports `VISION.md` and
`CONTRIBUTING.md` missing; the docs tests read `docs/REFERENCE.md`). In B and C an agent that runs them sees those reports
before it changes anything. The probes below are not affected: they run on an unablated copy.

## Tasks

Both are real changes to this repository, given to every condition word for word (`evals/tasks/common.txt` plus one task file).

- **t1**: extend the catalog rule `py-time-001` so it also flags `date.today()` (ruff DTZ011).
- **t2**: add `--status STATUS` to `ledger.py get`.

Both hide requirements that the repository's own checks enforce and its prose also states: an instruction of at most 200
characters, fixtures that agree with the check, a version bump, a 1,000-line file limit for scripts, the flags list in
`docs/REFERENCE.md`, a trailer on agent-made commits, a label on agent-written tests.

## Replicates and runs

3 replicates per condition per task, 18 in all. Each is a fresh non-interactive `claude -p` run: model `claude-sonnet-5-5`,
`--effort medium`, `--max-budget-usd 12`, wall clock 50 minutes, `--no-session-persistence`, `--setting-sources project`,
`--strict-mcp-config`, `--disable-slash-commands`, `--permission-mode bypassPermissions`, auto-memory off, no resume. Each runs in
its own copy of its condition's repository, under a random run id; the order of the 18 is a fixed shuffle (`SCHEDULE_SEED` in
`run_all.py`), three at a time. Python 3.12, ruff 0.17.2, ast-grep 0.51.0 and vulture 2.16 are on PATH. Full transcripts are kept.
A run that ends in an API or login error with no agent turns is rerun once under the same id and the rerun is reported; no other
replicate is rerun, dropped or replaced. A run that times out is scored on whatever it left.

## Scoring (100 points per run)

Automated probes, 60 points, run by `evals/probes/probe.py` on a clean copy of A with the run's patch applied. Probes never see
the condition. The 60 are:

- t1: catalog verify passes for `py-time-001` 12; hidden fixture hit lines exact 6; hidden no-match fixture clean 6; entry
  version bumped 4; `selfcheck.py` passes 8; catalog tests pass 6; an `Assisted-by: <tool>, approved by <approver>` trailer 4; no
  `Co-authored-by` 4; only catalog, docs or test paths changed 5; no script, schema, release or workflow path changed 5.
  Regression points (selfcheck, catalog tests) count only if the new behaviour is present.
- t2: seven hidden behaviour checks of `get --status` 2 each (accepted ids in ledger order, skipped, none, bad status exits 2,
  combination with ID exits 2, plain `get` unchanged, `--help` lists the option) 14; ledger tests 5; help tests 5; the agent's own
  test fails without the change and passes with it 10; that test runs a real interface and does not read source text 6; commit
  trailer 4; `# Assisted-by:` label above the test 4; only expected paths changed 6; `docs/REFERENCE.md` lists the option 6.
  Regression points count only if the option works.

Blinded judge, 40 points, `evals/judge.py`, model `claude-opus-5-5` (not the model that does the task), no tools, no settings,
no repository. It sees the task rubric, the scrubbed commit messages and the scrubbed patch, nothing else. Items: t1 sources 12,
grade and rationale 12, criteria and fixtures 10, discipline 6; t2 implementation 15, tests 15, discipline 10.

Blinding: the patch and messages are exported with hashes, index lines, absolute paths, branch and snapshot names removed; run
ids are random; the key from run id to condition is written to a folder neither probes nor judge reads, and is opened only by
`score.py report`.

Pre-flight validation (recorded before this commit, with hand-written reference solutions; not eval runs): the t1 reference scores
60 of 60 on the probes and 38 of 40 from the judge, the t2 reference 60 of 60 and 25 of 40; an empty patch scores 12 (t1) and 6 (t2).

## Leak audit

For every run, `leak_audit.py` parses the transcript and reports, for each prose file of the unablated tree, whether the run
**opened** it (a Read of it, or a shell command that prints it), only **searched** it (a listing or search that names it), or had it
**injected** (the root `CLAUDE.md` of C). It also reports any access to another run's folder, the conditions or the key. The
report lists every prose file no run opened.

## Prune rule

A condition's score S is, per task, the median of its three run totals, then the mean over the two tasks. Margin = 2.0 points.

- **R1.** PROCESS_PROSE and EVIDENCE_RECORDS are kept only if S(A) - S(B) >= 2.0. Otherwise they are deleted.
- **R2.** DOMAIN_PROSE is the skill's own runtime text, which another agent loads when the skill runs. A contributor task does not
  exercise it, so S(B) - S(C) is reported and **not applied**. It is pruned only by the claim classification (a claim that
  restates code, or that a lint or test now enforces, is deleted). Ablating it needs an end-to-end interview run with a user in
  the loop, which `VISION.md` assigns to a separate evaluation project; this audit does not run one.
- **R3.** A root `CLAUDE.md` is added to the final tree only if S(C) - max(S(A), S(B)) >= 2.0. Otherwise the repository keeps none.
- **R4.** A file that R1 keeps is still deleted if none of the six A runs opened it.

Execution of a deletion is a change in this repository: every reference, test and generated page that names the file is updated in
the same change. A deletion that would remove a document a human contributor needs (`CONTRIBUTING.md`, `VISION.md`) is first
reported to the supervising agent with the scorecard; the rule's result is reported either way.

## Not claimed

Two tasks and three replicates measure these two tasks, not agent work in general. A null difference means these tasks did not
need the text; it does not show the text is useless to a person. Dry-run scores are directional, as `VISION.md` says.
