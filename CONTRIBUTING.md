# Contributing

Read `VISION.md` first: it is the contribution policy, including what we take
and what we refuse. The license is Apache-2.0 (`LICENSE`); your contribution is
submitted under it.

## Sign your commits (DCO)

Contributions need a Developer Certificate of Origin sign-off, no CLA. The
sign-off says you wrote the change, or have the right to submit it, under the
project license, and that the contribution and your sign-off become a permanent
public record. The text is Developer Certificate of Origin, version 1.1, at
https://developercertificate.org/.

Add the sign-off with `git commit -s`. It appends a line with your name and email
as set in git:

```
Signed-off-by: Your Name <you@example.com>
```

Forgot it? Run `git commit --amend -s` for the last commit.

The project owner's own local commits are exempt from the sign-off. Outside
contributions are not.

## Label agent-made work

A commit made with a coding agent carries one trailer line that names the tool
and the person who approved that commit: the project owner for the owner's own
work, the contributor for their own commits.

```
Assisted-by: <tool name>, approved by <approver>
```

Never add a co-author trailer (`Co-authored-by`) for an agent. A test written
with an agent is labelled agent-written: it carries one comment line above it,
`# Assisted-by: <tool name>, approved by <approver>`, and the commit carries the
trailer.

A test that already has an older label keeps it until someone touches that test; a touched test gets the label above.

An agent-made commit from an outside contributor is reviewed by a maintainer and carries the same `Assisted-by` trailer,
naming the contributor as approver.

## Write tests that can fail

Write the test first and see it fail on the problem before you make the change
that fixes it. A test runs a real interface (a script as a command, a script's
`main`, a function a script exposes) and asserts what it did, against an expected
value that does not come from the code under test. A test that only reads source
text, such as one that searches a file for a string, is not accepted.

## Run the checks

Python 3.10 or newer, standard library only:

```
make check
```

It runs the Agent Skills validator (a stdlib port of skills-ref), the unit tests, `selfcheck.py` and `make site-check`.
A change needs it green. After any README edit run `make site`, which rebuilds the generated `site/` folder that
`make site-check` compares with the README. Tests you write with an agent must be labelled as agent-written.

Without ruff, ast-grep, eslint, vulture, knip and node on PATH the catalog fixture tests skip, and the run
ends with an `INCOMPLETE` line saying how many. Put all six tools on PATH, and run
`make check REQUIRE_TOOLS=1` before you rely on a pass: that makes a skipped tool test a
failure. With any one of the six missing it still fails: the vulture rules need vulture, the TypeScript fixtures of
the knip rules need knip and the tests of the Node check need node. A test that depends on a tool skips through `tests/toolskip.py`;
a skip worded any other way is not counted.

`make check` is sized for CI: the test harnesses that plant one-place edits in throwaway copies of the project
(`tests/test_*mutants*.py`) run only their one cheap control there, so a harness that stopped working is still noticed.
`make mutants` runs every planted-edit run, one process at a time and slowly; `make check-full` runs `make check`
and then `make mutants`. Run `make mutants` when you change a script a harness plants edits in, or add a mutant.
`make help` lists the targets.

## Rules

A new rule needs:

- at least one public source with an http(s) URL, such as a standard, tool
  documentation, a paper or a public talk; a book is never cited, though it may
  inform your own private notes; each source also needs a `kind` and a
  `verified_on` day or `unverified` (`docs/REFERENCE.md`, "Sources: kind and
  `verified_on`");
- an honest evidence grade, E1 to E5;
- a check that can fail (`detection.method` and `detection.ref`) with
  must-match and must-not-match fixtures; a model-judged rule uses
  `detection.method: llm-review` and still needs fixtures;
- your own words: no wording from a share-alike, non-commercial or
  unlicensed source (such a source appears at most as a link).

A model-judged rule can only be advisory, so it is not exported unless the user
picks it by id with `export.py --include-model-judged`: then it is one prose
line labelled as unchecked, inside the export budget.

No copyrighted book text is accepted: no quotations, no passages, no page
locators. `selfcheck.py` fails on them.

Keep pull requests small: one rule or one feature.

Every pull request runs two automatic checks: a scan of the lines the pull request adds, and of its paths, commit messages, title and body, for private home and temporary folders and email addresses, and a check that
each commit is signed off by its author. They run from the pull request's own checkout, so they cannot stand alone, and the scan is
a first filter that does not catch private terms or names; a green result is not a clearance. The project owner merges every outside pull
request and scans it with the private patterns first, and any pull request that changes `scripts/`, `release/`, `.github/` or a workflow file is reviewed by
the project owner as a change to the guard, whatever the checks say.

A small change that matches `VISION.md` can be accepted by a maintainer.
A large change that could change what the project is goes to the project owner
for approval.

## Releases

The maintainer cuts releases. A release is a version tag on the default branch; the release workflow then runs the same
checks as CI, builds the skill folder into a zip with a checksum file, and attaches both to a GitHub release. You do not
need to do anything for a release: a change that is merged ships with the next one.
