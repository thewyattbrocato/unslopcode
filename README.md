<p align="center">
  <img src="assets/brand/mark.svg" alt="unslopcode mark" width="96" height="96">
</p>

<h1 align="center">unslopcode</h1>

<p align="center"><strong>Proposes rules for your AI coding agent one at a time, each with a source and an honest evidence grade, and can apply a tool's own safe fixes in tested batches, with one command to undo them.</strong></p>

<p align="center">
  <a href="#install">Install</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#sample-output">Sample output</a> &middot;
  <a href="#what-the-evidence-says">Evidence</a> &middot;
  <a href="docs/REFERENCE.md">Reference</a>
</p>

## What it does

Point your coding agent at a repository and type `/unslopcode`. From there it:

- **Finds what to clean up.** It reads the repository (languages, tests, instruction files) and runs the checkers
  you already have installed. It installs nothing and makes no network call.
- **Proposes one rule at a time.** Each card names a public source, an evidence grade (E1 to E5, or RC when a rule
  only reflects your own repository's habits) and the places in your code where the rule applies.
- **Leaves every decision to you.** Accept, skip, defer, or keep your own convention and say why. Answers go to a
  ledger in your repository that you own and can review in git. For an accepted rule it can show a read-only plan of
  the sites the tool marks safe to fix and, only on your yes, apply them in batches: tests run before and after, each
  batch is one commit, a failed batch is put back, and one command undoes them. Other sites are fixed one per diff.
- **Writes the accepted rules where agents read them.** One managed block in `AGENTS.md`, shown as a diff first.
  A rule that no tool can check is labelled unchecked and is exported only if you pick it. When your own ruff
  configuration already selects a rule and your automation names a `ruff check`, the card and the export say so, so you
  can keep the block small; nothing is dropped, and the note claims no harm
  ([details](docs/REFERENCE.md#redundancy-screen)).

## Install

One command. It needs git and Python 3.10 or newer, and puts the skill in Claude Code's user skills folder,
`~/.claude/skills/unslopcode`.

```sh install
(
  dest="${SKILLS_DIR:-$HOME/.claude/skills}/unslopcode" &&
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/skill-install.XXXXXX") &&
  git clone --depth 1 https://github.com/thewyattbrocato/unslopcode "$tmp" &&
  mkdir -p "$(dirname "$dest")" && rm -rf "$dest.new" &&
  cp -R "$tmp/unslopcode" "$dest.new" &&
  rm -rf "$dest" && mv "$dest.new" "$dest"
  result=$?
  rm -rf "$tmp" "$dest.new"
  exit "$result"
)
```

Then open your repository in Claude Code and run `/unslopcode`.

**Update:** run the same command again. It replaces the folder with the current copy, so keep no edits inside it.

**Remove:**

```sh remove
rm -rf "${SKILLS_DIR:-$HOME/.claude/skills}/unslopcode"
```

Only Claude Code is named here, because its skills folder is the one this repository documents. For another agent
that loads Agent Skills from a folder, set `SKILLS_DIR` to that folder before the command.

**Platforms.** The install command is POSIX shell, and the recorded test runs (see the [testing page](docs/TESTING.md))
were made on macOS. A Linux CI workflow, `.github/workflows/ci.yml`, runs the same check on every push and pull request.
Its runs are not recorded on the testing page, so Linux is expected to work and is not shown there. Nothing here is tested
on Windows, and Windows is not supported.

## What it leaves in a repository

Removing the skill folder does not touch the repositories you ran it in. What a run can leave there:

- `.unslopcode/`: your rules ledger `rules.yaml`, the rule files and check scripts you accepted, an optional
  `counts.json` if you exported decision counts, and `packs/` if your organisation put packs there. Commit the ledger
  and the rule files: they are the decisions your team shares. `counts.json` is for you to read or share by hand, so
  commit it only if you want that; otherwise add `.unslopcode/counts.json` to `.gitignore`.
- A block in `AGENTS.md` between the two `unslopcode` marker comments, and an `@AGENTS.md` line in `CLAUDE.md` if you
  said yes to it. Delete the block, marker lines included, and that line.
- `.claude/skills/demoted-rules/`, only if you moved a rule into a skill.
- Fix commits. A fix to one site is made on a session branch named `unslopcode/<date>` that you approve first.
  A batched fix is committed on the branch you were on: one commit per batch, plus one that adds a dated note to the
  ledger. `git revert <sha>` undoes one commit; `fixapply.py undo <plan hash>` reverts a whole batched run.
- `.git/unslopcode-fixapply/`, inside the git directory and never committed: the state of batched fixes, which undo
  reads. Delete it once you no longer need to undo.

Deleting these ends everything the skill keeps. To stop one rule only, set it to `skipped` with `ledger.py` and export
again.

## What checkers it uses

It runs only what is already installed, and installs nothing:

- **ruff** reads Python files for most Python rules.
- **ast-grep** reads Python, TypeScript and JavaScript for the rules that match code shapes.
- **vulture** reads Python for unreachable code, unused arguments and unused functions, classes and methods. It parses
  files and never runs them. It marks unused functions at 60% confidence and says its values are rough, so those
  findings are advisory leads you check by hand, never an automatic removal.
- **eslint** reads TypeScript and JavaScript, only in a repository that has an eslint config (or a `package.json` `eslintConfig`) at its root, and only
  after you say yes, because loading that config runs repository code.
- Three Python checks that ship inside the skill need nothing installed.
- **knip** reads TypeScript and JavaScript for files and exports that nothing imports and for imports of packages
  that are not declared, only in a repository with a `package.json` at its root, and only after you say yes (the same
  yes as for eslint), because knip may load the repository's own configuration and plugins. It cannot always see the
  entry files, so those findings are leads you check, never an automatic removal.
- **node** runs one TypeScript and JavaScript check that ships inside the skill, for a merge conflict left in a file, only
  after you say yes (the same yes as for eslint), because running a check is running code. It is one file that uses
  Node's built-in modules only and runs under `node --permission`, so it cannot write a file or start a program, and
  on Node 25 and newer cannot reach the network. It needs Node 22.13 or newer.

With none of them installed the first session is thin: only those three Python checks run, and git-history practices
from your own repository and the model-judged rules, which no tool checks, are still offered. A check whose tool is
missing is listed as skipped with the command that installs it; a check skipped for another reason, such as eslint in
a repository with no eslint config at its root, is listed with that reason. Install ruff and ast-grep first, then vulture. A Python
repository needs no manifest for its tests to be found: in a repository with no `pyproject.toml`, `package.json`,
`Cargo.toml` or `go.mod`, a `pytest.ini`, a `setup.cfg` or `tox.ini` with a pytest section, or any test file
(`test_*.py`, `*_test.py` or `conftest.py`) is enough for the skill to propose a test command, which you approve
before it runs.

## How it works

![Flow of a session in six steps. 1 Detect reads the repository with tools already installed, read-only. 2 Propose shows one rule card at a time with its source, evidence grade and the sites in your code. 3 You decide: accept, skip, defer or keep your convention, then back to step 2 for the next rule. 4 Ledger records the answer in your repository. 5 Export writes accepted rules to one managed block in AGENTS.md after you see the diff. 6 Fix plan is optional: a read-only plan, then an apply command that commits each batch after the tests pass and prints one undo command.](assets/how-it-works.svg)

Every write waits for your yes, one write at a time. The scripts are standard-library Python, they never touch the
network, and the whole workflow is a short [`SKILL.md`](unslopcode/SKILL.md) your agent follows.

## Sample output

This is real output, not a mock-up. From a clone of this repository, these commands record one accepted rule in a
scratch ledger for the repository's invented sample project, print the rule, and preview what the export would
write to `AGENTS.md` and `CLAUDE.md`. Nothing is written to the sample. A test reruns the commands and compares
the result with the block below; `...` marks lines left out here.

```sh sample
LEDGER="$(mktemp -d)/rules.yaml"
python3 -B unslopcode/scripts/ledger.py --file "$LEDGER" set py-err-001 accepted \
  --from-catalog unslopcode/assets/catalog/python.yaml --tier instructed --date 2026-01-15 \
  --note "a bare except hides real bugs"
python3 -B unslopcode/scripts/ledger.py --file "$LEDGER" get py-err-001
python3 -u -B unslopcode/scripts/export.py --repo tests/sample_repos/inventory-sync --file "$LEDGER" 2>&1
```

```text sample-output
recorded py-err-001: accepted
id: py-err-001
title: "No bare except clauses"
status: accepted
...
decision:
  date: "2026-01-15"
  evidence:
    - ref: "ruff E722 bare-except"
      verified_on: "2026-11-17"
    - ref: "PEP 8, Programming Recommendations"
      verified_on: "2026-11-17"
    - ref: "Python docs, Exception hierarchy"
      verified_on: "2026-11-17"
  note: "a bare except hides real bugs"
...
evidence_grade: E3
...
instruction: "Never write a bare `except:`; name the exceptions you can handle."
...
sources:
  - kind: tool-rule
    ref: "ruff E722 bare-except"
    url: "https://docs.astral.sh/ruff/rules/bare-except/"
    verified_on: "2026-11-17"
  - kind: standard
    ref: "PEP 8, Programming Recommendations"
    url: "https://peps.python.org/pep-0008/#programming-recommendations"
    verified_on: "2026-11-17"
  - kind: doc
    ref: "Python docs, Exception hierarchy"
    url: "https://docs.python.org/3/library/exceptions.html#exception-hierarchy"
    verified_on: "2026-11-17"
tier: instructed
version: 1
--- /dev/null
+++ b/AGENTS.md
@@ -0,0 +1,5 @@
+<!-- unslopcode:begin -->
+Generated from `.unslopcode/rules.yaml`. Edit the ledger and export again; edits inside this block are overwritten.
+
+- Never write a bare `except:`; name the exceptions you can handle. (py-err-001)
+<!-- unslopcode:end -->
--- a/CLAUDE.md
+++ b/CLAUDE.md
@@ -1,3 +1,4 @@
...
+@AGENTS.md
dry run: nothing written; rerun with --write to apply
CLAUDE.md import proposed above; apply it with --write --with-claude-md
```

The rule arrives with its sources and an evidence grade (E3: a consensus of public sources backs it), and your
answer is recorded with the date and your words. The export is a dry run: it shows the one block your agent would
read every session, and the one-line import that lets Claude Code see it.

## What the evidence says

The test, fixture, planted-change and floor-run numbers below come from the recorded run on the [testing page](docs/TESTING.md). The citation audit and the detector count were recorded by hand; see that page and `docs/detector-proof.md`. To produce a run of your own, use
`python3 scripts/record_testing.py`; it needs `make`, `git` and Python 3.10 or newer, and takes an hour or more.

What exists:

- **A citation audit.** Every (rule, source) pair in the catalog as it stood at the audit was opened and read once by
  agents: 158 pairs across 60 rules. The catalog has since grown to 181 pairs across 67 rules, so those figures describe
  an earlier catalog; the [testing page](docs/TESTING.md) says which pairs were read a second time. Of the 158, 153 back their rule, 4 only in part, 1 not at all. Those five and three unsupported figures were
  reworded or removed, and a second reading of 57 changed pairs found no failures, except that one entry changed
  again after it and nobody has read the new wording. A person did not repeat it, and a different reader may differ.
- **Checks that can fail.** A rule with a runnable check ships fixture files the check must flag and fixture files it must leave
  alone. On the recorded run, the fixtures of 58 rules matched their marks with the real tools; 0 rules did not run.
- **Planted bugs.** The tests are themselves tested by changing the code on purpose. The
  [testing page](docs/TESTING.md) lists the planted changes of its last recorded run, including the ones no test caught;
  every planted change is defined in `scripts/mutants.json`.
- **A detector count.** On two public repositories the detector reported the same number of findings as running
  each tool directly. The reports were not reviewed for false positives
  ([details](docs/detector-proof.md)).

What does not exist:

- **No effect is claimed.** No evaluation has measured whether the skill makes an agent's code better, cleaner or
  faster, and none of this page says it does. The comparison that could show it is a separate project and has not
  been run. Scores from dry runs on invented repositories are directional only.
- **Grades are labels, not measurements.** E1 to E5 describe the kind of source behind a rule. RC means a practice is
  consistent in your repository, never that it is good.
- **Unchecked rules stay unchecked.** A rule judged by a model has no tool behind it, comes with no evidence from
  your code, is advisory, and is shown last and exported only if you ask.
- **Narrow coverage.** Python and TypeScript or JavaScript only. The false-positive spot check covers some Python
  rules and no TypeScript rule.

## More

- [Reference](docs/REFERENCE.md): every script, check and file format.
- [Vision](VISION.md): what is taken, what is refused, and why.
- [Testing](docs/TESTING.md): what is tested, how to reproduce it, and what is not proven.
- [Ideas](docs/IDEAS.md): the thinking behind the approach, with public sources.
- [Brand](docs/BRAND.md): the mark, palette and type.
- [Contributing](CONTRIBUTING.md): sign-off, labelling agent-written work, tests that can fail.

Licensed under the [Apache License 2.0](LICENSE). An independent project, not affiliated with any employer or
company.
