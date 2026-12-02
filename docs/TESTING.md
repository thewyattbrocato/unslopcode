# Testing

Reproduce the test, fixture, mutation and Python 3.10 results with one command: `python3 scripts/record_testing.py`.
The citation audit and the defect rows are recorded by hand and are not part of that command.

This page is generated. Do not edit it by hand. `python3 scripts/gen_testing.py` rebuilds it from the
recorded results in `docs/results/`, and a test fails when the committed page differs from what the
generator prints. The numbers below are what the commands printed on the date in the first
table, on one machine. They are evidence that those commands passed there, nothing more.
The recorder refuses a tree with uncommitted changes, so the results describe a tree that matched a commit; the page names no commit, so a reader is never sent to one that this history does not hold.

## How the one command works

`record_testing.py` runs the real commands: `make check` without and with the analysis tools on `PATH`,
each fixture of every rule that has a runnable check, a planted-mutant run, and the unit tests under an
interpreter of the lowest supported Python. It writes `docs/results/results.json` and then regenerates
this page. It needs Python 3.10 or newer, `make` and `git`. `--tools-dir DIR` names a folder holding the
`ruff`, `ast-grep`, `eslint`, `vulture` and `knip` executables, which go on `PATH` for the run only; nothing is installed and
nothing uses the network. `--floor-python PATH` names a Python 3.10 interpreter for the floor run. Without a tool
or an interpreter, its rows say `not run` instead of passing. The slow part is the test suite, which runs many
times over; expect an hour or more. `--jobs 1` runs one mutant at a time, for a busy machine.

To check this page against the record without running anything: `python3 scripts/gen_testing.py --check`.

## What was recorded

| Item | Value |
|---|---|
| Date (UTC) | 2026-12-02 |
| Tree | a tree with no uncommitted change (the recorder refuses any other) |
| Python for the main runs | 3.14.8 |
| System | Darwin arm64 |
| ast-grep | version 0.51.0 |
| eslint | version 10.13.0 |
| knip | version 6.44.2 |
| ruff | version 0.17.2 |
| vulture | version 2.16 |

## Unit and behavioural tests

`make check` runs the Agent Skills validator, the unit tests, the repository's own check
(`selfcheck.py`: name, file size, no-network imports, the budget of `SKILL.md`, catalog completeness, the
book-text guard and prose hygiene) and the site check (the generated `site/` is byte for byte what the
build writes). Most tests run a script as a command, on temporary copies of the
repository or on small repositories built for the test; the others import a script and call its functions
directly. Each compares what comes out with an expected value that does not come from the code under test.
The rule in [CONTRIBUTING.md](../CONTRIBUTING.md#write-tests-that-can-fail) is that a test which only reads
source text is not accepted. A skipped test is not a pass: tests that need an analysis tool skip when it is not on `PATH`, which is
why the two rows differ.

| Run | Command | Result | Ran | Skipped | Failures | Errors | Self-check | Seconds |
|---|---|---|---|---|---|---|---|---|
| no analysis tool on PATH | `make check` | passed (run in 10 parallel shards, separate temporary folders) | 2659 | 193 | 0 | 0 | ok | 452.8 |
| analysis tools on PATH | `make check REQUIRE_TOOLS=1` | passed (run in 10 parallel shards, separate temporary folders) | 2659 | 49 | 0 | 0 | ok | 475.7 |

## Real-tool fixture reproduction

Each rule with a runnable check has a must-match fixture, where every line marked as a hit must be
reported, and a must-not-match fixture, where nothing may be reported. The table lists the lines marked
in the fixture against the lines the real tool reported when run on it. It ran with ast-grep 0.51.0, eslint 10.13.0, knip 6.44.2, ruff 0.17.2, vulture 2.16.
58 rules ran, 0 did not run, 0 fixture files did not match.

The model-judged entries have no tool to run, so nothing in this section shows that a model judges them
correctly.

| Rule | Fixture | Tool | Marked lines | Reported lines | Result |
|---|---|---|---|---|---|
| py-api-001 | match.py | ruff | 1, 9 | 1, 9 | ok |
| py-api-001 | nomatch.py | ruff | none | none | ok |
| py-args-001 | match.py | ruff | 1, 6, 11 | 1, 6, 11 | ok |
| py-args-001 | nomatch.py | ruff | none | none | ok |
| py-args-002 | match.py | ruff | 6, 7, 8, 9, 14, 15, 16 | 6, 7, 8, 9, 14, 15, 16 | ok |
| py-args-002 | nomatch.py | ruff | none | none | ok |
| py-async-001 | match.py | ruff | 10, 11, 12, 13, 14, 15, 16 | 10, 11, 12, 13, 14, 15, 16 | ok |
| py-async-001 | nomatch.py | ruff | none | none | ok |
| py-async-002 | match.py | ruff | 9, 10, 11, 16 | 9, 10, 11, 16 | ok |
| py-async-002 | nomatch.py | ruff | none | none | ok |
| py-cplx-001 | match.py | ruff | 1 | 1 | ok |
| py-cplx-001 | nomatch.py | ruff | none | none | ok |
| py-cplx-002 | match.py | ruff | 1 | 1 | ok |
| py-cplx-002 | nomatch.py | ruff | none | none | ok |
| py-cplx-003 | match.py | script | 4, 39, 55 | 4, 39, 55 | ok |
| py-cplx-003 | nomatch.py | script | none | none | ok |
| py-dead-001 | match.py | ruff | 1, 2 | 1, 2 | ok |
| py-dead-001 | nomatch.py | ruff | none | none | ok |
| py-dead-002 | match.py | ruff | 3, 11 | 3, 11 | ok |
| py-dead-002 | nomatch.py | ruff | none | none | ok |
| py-dead-003 | match.py | vulture | 1, 8 | 1, 8 | ok |
| py-dead-003 | nomatch.py | vulture | none | none | ok |
| py-dead-004 | match.py | vulture | 5, 13, 17 | 5, 13, 17 | ok |
| py-dead-004 | nomatch.py | vulture | none | none | ok |
| py-debug-001 | match.py | ruff | 2, 4 | 2, 4 | ok |
| py-debug-001 | nomatch.py | ruff | none | none | ok |
| py-debug-002 | match.py | ruff | 1, 5, 7 | 1, 5, 7 | ok |
| py-debug-002 | nomatch.py | ruff | none | none | ok |
| py-eq-001 | match.py | ruff | 1 | 1 | ok |
| py-eq-001 | nomatch.py | ruff | none | none | ok |
| py-err-001 | match.py | ruff | 5 | 5 | ok |
| py-err-001 | nomatch.py | ruff | none | none | ok |
| py-err-002 | match.py | ruff | 4, 11 | 4, 11 | ok |
| py-err-002 | nomatch.py | ruff | none | none | ok |
| py-err-003 | match.py | ruff | 9, 18 | 9, 18 | ok |
| py-err-003 | nomatch.py | ruff | none | none | ok |
| py-err-004 | match.py | ruff | 9 | 9 | ok |
| py-err-004 | nomatch.py | ruff | none | none | ok |
| py-err-005 | match.py | script | 22, 31, 40, 42, 51, 60, 69, 80 | 22, 31, 40, 42, 51, 60, 69, 80 | ok |
| py-err-005 | nomatch.py | script | none | none | ok |
| py-init-001 | match.py | script | 12, 17, 27, 40, 51, 60, 76 | 12, 17, 27, 40, 51, 60, 76 | ok |
| py-init-001 | nomatch.py | script | none | none | ok |
| py-net-001 | match.py | ruff | 6, 7, 8, 9, 10 | 6, 7, 8, 9, 10 | ok |
| py-net-001 | nomatch.py | ruff | none | none | ok |
| py-sec-001 | match.py | ruff | 10, 14, 18, 22 | 10, 14, 18, 22 | ok |
| py-sec-001 | nomatch.py | ruff | none | none | ok |
| py-sec-002 | match.py | ruff | 3, 7 | 3, 7 | ok |
| py-sec-002 | nomatch.py | ruff | none | none | ok |
| py-sec-003 | match.py | ruff | 7, 11, 15 | 7, 11, 15 | ok |
| py-sec-003 | nomatch.py | ruff | none | none | ok |
| py-shadow-001 | match.py | ruff | 4, 5, 6, 7, 8, 12 | 4, 5, 6, 7, 8, 12 | ok |
| py-shadow-001 | nomatch.py | ruff | none | none | ok |
| py-sql-001 | match.py | ruff | 2, 6, 11 | 2, 6, 11 | ok |
| py-sql-001 | nomatch.py | ruff | none | none | ok |
| py-str-001 | match.py | ruff | 2, 6, 7 | 2, 6, 7 | ok |
| py-str-001 | nomatch.py | ruff | none | none | ok |
| py-supp-001 | match.py | ruff | 2, 4 | 2, 4 | ok |
| py-supp-001 | nomatch.py | ruff | none | none | ok |
| py-test-001 | match.py | ast-grep | 4, 8, 13, 21 | 4, 8, 13, 21 | ok |
| py-test-001 | nomatch.py | ast-grep | none | none | ok |
| py-test-002 | match.sleep_test.py | ast-grep | 8, 14, 20 | 8, 14, 20 | ok |
| py-test-002 | nomatch.sleep_test.py | ast-grep | none | none | ok |
| py-test-003 | match.py | ruff | 11, 13, 18, 20, 25, 32, 33 | 11, 13, 18, 20, 25, 32, 33 | ok |
| py-test-003 | nomatch.py | ruff | none | none | ok |
| py-time-001 | match.py | ruff | 6, 7, 8, 9, 10, 11, 12 | 6, 7, 8, 9, 10, 11, 12 | ok |
| py-time-001 | nomatch.py | ruff | none | none | ok |
| py-type-001 | match.py | ruff | 4, 8, 12, 16, 21 | 4, 8, 12, 16, 21 | ok |
| py-type-001 | nomatch.py | ruff | none | none | ok |
| py-zip-001 | match.py | ruff | 2, 3, 4 | 2, 3, 4 | ok |
| py-zip-001 | nomatch.py | ruff | none | none | ok |
| ts-async-001 | match.ts | ast-grep | 6, 7, 12, 17, 18, 23 | 6, 7, 12, 17, 18, 23 | ok |
| ts-async-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-cx-001 | match.js | eslint | 1 | 1 | ok |
| ts-cx-001 | nomatch.js | eslint | none | none | ok |
| ts-dbg-001 | match.js | ast-grep | 2 | 2 | ok |
| ts-dbg-001 | match.ts | ast-grep | 2 | 2 | ok |
| ts-dbg-001 | match.tsx | ast-grep | 2 | 2 | ok |
| ts-dbg-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-dbg-001 | nomatch.tsx | ast-grep | none | none | ok |
| ts-dbg-002 | match.js | ast-grep | 2 | 2 | ok |
| ts-dbg-002 | match.ts | ast-grep | 2, 4, 5 | 2, 4, 5 | ok |
| ts-dbg-002 | nomatch.ts | ast-grep | none | none | ok |
| ts-dead-001 | match | knip | src/format.ts:1, src/format.ts:7 | src/format.ts:1, src/format.ts:7 | ok |
| ts-dead-001 | nomatch | knip | none | none | ok |
| ts-dead-002 | match.js | ast-grep | 3 | 3 | ok |
| ts-dead-002 | match.ts | ast-grep | 5, 8, 13, 16 | 5, 8, 13, 16 | ok |
| ts-dead-002 | nomatch.ts | ast-grep | none | none | ok |
| ts-dead-003 | match | knip | src/legacy.ts:1 | src/legacy.ts:1 | ok |
| ts-dead-003 | nomatch | knip | none | none | ok |
| ts-dep-001 | match | knip | src/index.ts:2, src/index.ts:3 | src/index.ts:2, src/index.ts:3 | ok |
| ts-dep-001 | nomatch | knip | none | none | ok |
| ts-err-001 | match.js | ast-grep | 4 | 4 | ok |
| ts-err-001 | match.ts | ast-grep | 4, 7 | 4, 7 | ok |
| ts-err-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-err-002 | match.js | ast-grep | 2 | 2 | ok |
| ts-err-002 | match.ts | ast-grep | 2, 3, 4, 5 | 2, 3, 4, 5 | ok |
| ts-err-002 | nomatch.ts | ast-grep | none | none | ok |
| ts-err-003 | match.js | eslint | 4, 5, 11, 15 | 4, 5, 11, 15 | ok |
| ts-err-003 | nomatch.js | eslint | none | none | ok |
| ts-merge-001 | match.ts | script | 3, 13 | 3, 13 | ok |
| ts-merge-001 | nomatch.ts | script | none | none | ok |
| ts-sec-001 | match.ts | ast-grep | 3, 4, 5 | 3, 4, 5 | ok |
| ts-sec-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-sec-002 | match.js | eslint | 4, 8, 12 | 4, 8, 12 | ok |
| ts-sec-002 | nomatch.js | eslint | none | none | ok |
| ts-sec-003 | match.ts | ast-grep | 6, 10, 14 | 6, 10, 14 | ok |
| ts-sec-003 | nomatch.ts | ast-grep | none | none | ok |
| ts-test-001 | match.js | ast-grep | 1 | 1 | ok |
| ts-test-001 | match.ts | ast-grep | 2, 3, 6 | 2, 3, 6 | ok |
| ts-test-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-test-002 | match.test.ts | ast-grep | 3, 6, 9 | 3, 6, 9 | ok |
| ts-test-002 | nomatch.test.ts | ast-grep | none | none | ok |
| ts-type-001 | match.ts | ast-grep | 1, 2, 3 | 1, 2, 3 | ok |
| ts-type-001 | nomatch.ts | ast-grep | none | none | ok |
| ts-type-002 | match.ts | ast-grep | 3, 4 | 3, 4 | ok |
| ts-type-002 | nomatch.ts | ast-grep | none | none | ok |
| ts-type-003 | match.ts | ast-grep | 2, 3 | 2, 3 | ok |
| ts-type-003 | nomatch.ts | ast-grep | none | none | ok |
| ts-type-004 | match.js | ast-grep | 1 | 1 | ok |
| ts-type-004 | match.ts | ast-grep | 1, 3, 6 | 1, 3, 6 | ok |
| ts-type-004 | nomatch.ts | ast-grep | none | none | ok |
| ts-type-006 | match.ts | ast-grep | 1, 2, 3, 4 | 1, 2, 3, 4 | ok |
| ts-type-006 | nomatch.ts | ast-grep | none | none | ok |
| ts-type-007 | match.ts | ast-grep | 3, 4, 5, 7, 9, 10 | 3, 4, 5, 7, 9, 10 | ok |
| ts-type-007 | nomatch.ts | ast-grep | none | none | ok |

## Mutation run

A mutant is one small change planted in a copy of the repository, such as a limit changed or a
comparison reversed. It is killed when a test that passes on the unchanged copy fails on the changed one.
Each mutant names the test modules asked first; a survivor is then run against the whole suite.
The mutants were written by the authors, so this measures how well the tests notice the changes the authors thought of, not every change.
Mutants in the skill's own scripts and mutants in the scripts that record and generate this page (`scripts/`) are counted
apart: the second kind were written with the tests that kill them, which says less.

Skill scripts: 42 planted, 42 killed, 0 survived.

Repository scripts: 106 planted, 105 killed, 0 survived, 1 not applied.

| Id | File | Change | Outcome | Killed by |
|---|---|---|---|---|
| M01 | `<skill>/scripts/detect.py` | a card lists up to five sites instead of three | killed | test_detect |
| M02 | `<skill>/scripts/detect.py` | the severity order is reversed, so low-severity checks rank first | killed | test_detect |
| M03 | `<skill>/scripts/detect.py` | checks with fewer hits rank first within a severity | killed | test_detect |
| M04 | `<skill>/scripts/inventory.py` | the hidden-Unicode scan loses the last bidirectional isolate code point | killed | test_inventory |
| M05 | `<skill>/scripts/inventory.py` | files under fixture directories are no longer classed as fixtures | killed | test_inventory |
| M06 | `<skill>/scripts/inventory.py` | files in sensitive directories are no longer classed as sensitive | killed | test_inventory |
| M07 | `<skill>/scripts/inventory.py` | the default file limit before the scope plan is one higher | killed | test_inventory |
| M08 | `<skill>/scripts/export.py` | the long-file warning for AGENTS.md starts at 250 lines | killed | test_export |
| M09 | `<skill>/scripts/export.py` | no blank line is left before an appended managed block | killed | test_export |
| M10 | `<skill>/scripts/export.py` | the instructed-rule budget refuses at the limit instead of above it | killed | test_export |
| M11 | `<skill>/scripts/export.py` | the begin and end markers may appear in the wrong order | killed | test_export |
| M12 | `<skill>/scripts/ledger.py` | a deferred rule no longer needs a revisit date | killed | test_ledger |
| M13 | `<skill>/scripts/ledger.py` | a retired rule with an empty history is accepted | killed | test_ledger |
| M14 | `<skill>/scripts/ledger.py` | a deviation may sit on a rule that is not skipped | killed | test_ledger_decisions |
| M15 | `<skill>/scripts/ledger.py` | a rule may be superseded by itself | killed | test_ledger |
| M16 | `<skill>/scripts/ledger.py` | a model-judged rule may be instructed, not only advisory | killed | test_ledger |
| M17 | `<skill>/scripts/miniyaml.py` | the words off, y and n are no longer treated as ambiguous in the YAML subset | killed | test_miniyaml |
| M18 | `<skill>/scripts/schemalite.py` | an empty string and a string of exactly the minimum length are both refused | killed | test_schemalite |
| M19 | `<skill>/scripts/schemalite.py` | a pattern only has to match the start of a string | killed | test_schemalite |
| M20 | `<skill>/scripts/validate_skill.py` | a skill name of 65 characters is accepted | killed | test_validate_skill |
| M21 | `<skill>/scripts/validate_skill.py` | two hyphens in a row in the skill name are accepted | killed | test_validate_skill |
| M22 | `<skill>/scripts/selfcheck.py` | a quoted span of 13 words passes the book-text guard | killed | test_selfcheck |
| M23 | `<skill>/scripts/selfcheck.py` | a code file of 1001 lines passes | killed | test_selfcheck |
| M24 | `<skill>/scripts/selfcheck.py` | SKILL.md may be one estimated token longer | killed | test_selfcheck |
| M25 | `<skill>/scripts/selfcheck.py` | the token estimate rounds down instead of up | killed | test_selfcheck |
| M26 | `<skill>/scripts/catalog.py` | a check that reports lines in its must-not-match fixture still passes | killed | test_catalog |
| M27 | `<skill>/scripts/catalog.py` | a check that reports extra lines in its must-match fixture still passes | killed | test_catalog |
| M28 | `scripts/gen_testing.py` | a failed run is shown as passed | killed | test_testing_page |
| M29 | `scripts/gen_testing.py` | a citation miss may be left out of the audit list | killed | test_testing_page |
| M30 | `scripts/gen_testing.py` | the share of supporting pairs is computed from the partial count | killed | test_testing_page |
| M31 | `scripts/gen_testing.py` | an absolute path under the home-folder prefix is accepted in the recorded data | killed | test_testing_page |
| M32 | `scripts/gen_testing.py` | check mode passes when the page is stale and fails when it is current | killed | test_testing_page |
| M33 | `scripts/gen_testing.py` | the page never counts a fixture file that did not match | killed | test_testing_page |
| M34 | `scripts/gen_testing.py` | audit verdicts that add up to fewer than the pairs are accepted | killed | test_testing_page |
| M35 | `scripts/gen_testing.py` | a closed row may leave out the plain description of the change | killed | test_testing_page |
| M36 | `scripts/gen_testing.py` | a mutant that could not be applied is left out of the summary line | killed | test_testing_page |
| M37 | `scripts/gen_testing.py` | absolute paths are no longer refused | killed | test_testing_page |
| M38 | `scripts/gen_testing.py` | a fixture file whose reported lines differ is shown as ok | killed | test_testing_page |
| M39 | `scripts/gen_testing.py` | a status other than pending or closed is accepted | killed | test_testing_page |
| M40 | `scripts/check_links.py` | a plain http link is accepted | killed | test_docs_links |
| M41 | `scripts/check_links.py` | a host outside the public allow list is accepted | killed | test_docs_links |
| M42 | `scripts/check_links.py` | credentials in a link are accepted | killed | test_docs_links |
| M43 | `scripts/check_links.py` | a port in a link is accepted | killed | test_docs_links |
| M44 | `scripts/check_links.py` | links inside fenced examples are checked too | killed | test_docs_links |
| M45 | `scripts/check_links.py` | a link with no text is accepted | killed | test_docs_links |
| M46 | `scripts/check_links.py` | a relative link to a missing file is accepted | killed | test_docs_links |
| M47 | `scripts/check_links.py` | the checker exits zero even when it found problems | killed | test_docs_links |
| M48 | `scripts/gen_testing.py` | a make check run that was not recorded is rendered as if it had counts | killed | test_testing_page |
| M49 | `scripts/gen_testing.py` | an empty fixture record is shown as a run with no rule in it | killed | test_testing_page |
| M50 | `scripts/gen_testing.py` | a mutation run that was not recorded is rendered as if it had mutants | killed | test_testing_page |
| M51 | `scripts/check_links.py` | a link with a title is no longer read as a link | killed | test_docs_links |
| M52 | `scripts/check_links.py` | a URL right after an opening angle bracket is not checked | killed | test_docs_links |
| M53 | `scripts/check_links.py` | a shop host is added to the allow list | killed | test_docs_links |
| M54 | `scripts/record_testing.py` | the run without tools keeps the directories that hold a tool | killed | test_testing_record |
| M55 | `scripts/record_testing.py` | the copy of a tool directory keeps the tools | killed | test_testing_record |
| M56 | `scripts/record_testing.py` | the tools directory is put at the end of PATH instead of the front | killed | test_testing_record |
| M57 | `scripts/record_testing.py` | a kill is accepted without the confirming second run | killed | test_testing_record |
| M58 | `scripts/record_testing.py` | the unittest summary reports failures as errors and errors as failures | killed | test_testing_record |
| M59 | `scripts/record_testing.py` | a tree with uncommitted changes is recorded under the last commit's name | killed | test_testing_record |
| M60 | `scripts/record_testing.py` | a directory that is not a git checkout is recorded | killed | test_testing_record |
| M61 | `scripts/record_testing.py` | the catalog count treats every rule as one source pair | killed | test_testing_record |
| M62 | `scripts/record_testing.py` | a mutant target that is not text crashes the run | killed | test_testing_record |
| M63 | `scripts/record_testing.py` | run-tests on a missing root crashes instead of refusing | killed | test_testing_record |
| M64 | `scripts/record_testing.py` | a mutant that asks for the page to be regenerated is not regenerated | killed | test_testing_record |
| M65 | `scripts/gen_testing.py` | the absolute-path guard no longer knows the system library prefix | killed | test_testing_page |
| M66 | `scripts/gen_testing.py` | a surviving mutant needs no test-gap row | killed | test_testing_page |
| M67 | `scripts/gen_testing.py` | one pair that does not support its claim is described in the plural | killed | test_testing_page |
| M68 | `scripts/gen_testing.py` | the page is written in place, so a reader can see half of it | killed | test_testing_page |
| M69 | `scripts/gen_testing.py` | mutants in the repository's own scripts are not counted | killed | test_testing_page |
| M70 | `scripts/gen_testing.py` | an audit of no pairs is accepted | killed | test_testing_page |
| M71 | `scripts/gen_testing.py` | re-audit counts that do not add up are accepted | killed | test_testing_page |
| M72 | `scripts/gen_testing.py` | the development measurement is no longer said not to be a finding | killed | test_testing_page |
| M73 | `scripts/gen_testing.py` | the page says a person repeated the audit | killed | test_testing_page |
| M74 | `scripts/gen_testing.py` | the two halves of the audit are said to be counted the same | killed | test_testing_page |
| M75 | `scripts/gen_testing.py` | the mutation run is said to cover every change | killed | test_testing_page |
| M76 | `scripts/gen_testing.py` | a skipped test is said to be a pass | killed | test_testing_page |
| M77 | `scripts/gen_testing.py` | the non-claim about other machines, systems and Pythons is dropped | killed | test_testing_page |
| M78 | `scripts/gen_testing.py` | the page says the numbers show that the skill works | killed | test_testing_page |
| M79 | `scripts/gen_testing.py` | the page says one command reproduces everything | killed | test_testing_page |
| M80 | `scripts/check_links.py` | a book-lending site is added to the allow list | killed | test_docs_links |
| M81 | `scripts/check_links.py` | a fence is closed by a fence line of the other character | killed | test_docs_links |
| M82 | `scripts/check_links.py` | a fence is closed by a shorter run of the same character | killed | test_docs_links |
| M83 | `scripts/check_links.py` | a line with text after the fence marks closes the fence | killed | test_docs_links |
| M84 | `scripts/check_links.py` | a line of backticks with more backticks after it opens a fence | killed | test_docs_links |
| M85 | `scripts/check_links.py` | a line indented four spaces or more opens a fence | killed | test_docs_links |
| M86 | `scripts/check_links.py` | a URL right after an opening parenthesis is not checked | killed | test_docs_links |
| M87 | `scripts/check_links.py` | a parenthesised link title is not read, so the link is read differently | killed | test_docs_links |
| M88 | `scripts/check_links.py` | a bare URL with an upper-case scheme is not checked | killed | test_docs_links |
| M89 | `scripts/check_links.py` | a link with an upper-case HTTPS scheme is called not https | killed | test_docs_links |
| M90 | `scripts/check_links.py` | a host is compared without folding its case | killed | test_docs_links |
| M91 | `scripts/check_links.py` | a bare URL keeps a trailing semicolon or colon | killed | test_docs_links |
| M92 | `scripts/check_links.py` | a bare URL keeps a trailing full stop or comma | killed | test_docs_links |
| M93 | `scripts/check_links.py` | a bare URL inside an inline link is counted and checked a second time | killed | test_docs_links |
| M94 | `scripts/check_links.py` | link text may hold an opening bracket, so unclosed brackets match in quadratic time | killed | test_docs_links |
| M95 | `scripts/check_links.py` | --hosts is accepted together with files | killed | test_docs_links |
| M96 | `scripts/check_links.py` | a fence of tildes is not recognised | killed | test_docs_links |
| M97 | `scripts/gen_testing.py` | a failed self-check is always shown as ok | killed | test_testing_page |
| M98 | `scripts/gen_testing.py` | every Python 3.10 floor run is shown as passed | not applied | - |
| M99 | `scripts/gen_testing.py` | the tree row shows the date | killed | test_testing_page |
| M100 | `scripts/gen_testing.py` | a surviving mutant shows None where a test is named | killed | test_testing_page |
| M101 | `scripts/gen_testing.py` | a page that could not be opened needs no row among the misses | killed | test_testing_page |
| M102 | `scripts/gen_testing.py` | a results file of any schema version is accepted | killed | test_testing_page |
| M103 | `scripts/gen_testing.py` | a fixture file with no marked line shows a dash, not none | killed | test_testing_page |
| M104 | `scripts/gen_testing.py` | a recorded file of the wrong shape ends in a traceback, not a refusal | killed | test_testing_page |
| M105 | `scripts/gen_testing.py` | check mode ends in a traceback on a page that is not text | killed | test_testing_page |
| M106 | `scripts/gen_testing.py` | every writer uses the same scratch file name | killed | test_testing_page |
| M107 | `scripts/gen_testing.py` | the absolute-path guard no longer knows process, device and build-machine folders | killed | test_testing_page |
| M108 | `scripts/gen_testing.py` | an absolute path with no file name after the folder is accepted | killed | test_testing_page |
| M109 | `scripts/gen_testing.py` | a file URL is accepted in the recorded data | killed | test_testing_page |
| M110 | `scripts/gen_testing.py` | a word that only starts like a system folder name is refused as a path | killed | test_testing_page |
| M111 | `scripts/gen_testing.py` | the audit no longer says a different reader may differ | killed | test_testing_page |
| M112 | `scripts/gen_testing.py` | the audit is called a sample | killed | test_testing_page |
| M113 | `scripts/gen_testing.py` | the page no longer says the repository-script mutants say less | killed | test_testing_page |
| M114 | `scripts/gen_testing.py` | the page says the tested commit holds the results | killed | test_testing_page |
| M115 | `scripts/gen_testing.py` | the page says the effectiveness evaluation is under way | killed | test_testing_page |
| M116 | `scripts/gen_testing.py` | the fixture section says it shows that a model judges the model-judged rules correctly | killed | test_testing_page |
| M117 | `scripts/gen_testing.py` | a kill no longer needs the test to pass on the unchanged copy | killed | test_testing_page |
| M118 | `scripts/gen_testing.py` | a Python 3.10 floor that was not run is called confirmed | killed | test_testing_page |
| M119 | `scripts/gen_testing.py` | the evidence grades are called independent ratings | killed | test_testing_page |
| M120 | `scripts/gen_testing.py` | the false-positive spot check is said to cover every rule | killed | test_testing_page |
| M121 | `scripts/gen_testing.py` | every test is said to run a script as a command | killed | test_testing_page |
| M122 | `scripts/gen_testing.py` | the rule about tests that read source text names no file | killed | test_testing_page |
| M123 | `scripts/gen_testing.py` | the re-read is not said to be by an agent | killed | test_testing_page |
| M124 | `scripts/record_testing.py` | a mutant that changes nothing is accepted | killed | test_testing_record |
| M125 | `scripts/record_testing.py` | a tool list in the caller's environment reaches the recorded runs | killed | test_testing_record |
| M126 | `scripts/record_testing.py` | a tool version is the first word of what the tool prints | killed | test_testing_record |
| M127 | `scripts/record_testing.py` | a tool version keeps the leading v of what the tool prints | killed | test_testing_record |
| M128 | `scripts/record_testing.py` | the floor runs are listed in another order | killed | test_testing_record |
| M129 | `scripts/record_testing.py` | a mutant id that is not text is accepted | killed | test_testing_record |
| M130 | `scripts/record_testing.py` | a mutant that names no test module is accepted | killed | test_testing_record |
| M131 | `scripts/record_testing.py` | zero jobs are accepted | killed | test_testing_record |
| M132 | `scripts/record_testing.py` | a dangling link in the tree stops the mutation run | killed | test_testing_record |
| M133 | `scripts/record_testing.py` | a catalog file that is not text ends in a traceback | killed | test_testing_record |
| M134 | `<skill>/scripts/detect.py` | the exit status of findings and of an inconclusive run are swapped | killed | test_detect_status |
| M135 | `<skill>/scripts/detect.py` | an inconclusive run is reported and counted as clean | killed | test_detect_status |
| M136 | `<skill>/scripts/detect.py` | the reason for files no check read is dropped, so the run looks clean | killed | test_detect_status |
| M137 | `<skill>/scripts/_toolrun.py` | a timeout is reported as an ordinary tool failure | killed | test_detect_status |
| M138 | `<skill>/scripts/detect.py` | files the detector settled as not source are put in front of the model | killed | test_detect_lists |
| M139 | `<skill>/scripts/detect.py` | sites outside the check's scope are put in front of the model | killed | test_detect_lists |
| M140 | `<skill>/scripts/detect.py` | a check no longer carries its keep and drop lists to the card | killed | test_detect_lists |
| M141 | `<skill>/scripts/detect.py` | a checks file detect cannot load exits 1, which means findings | killed | test_detect_status |
| M142 | `<skill>/scripts/selfcheck.py` | a detector-backed rule with no keep_when or drop_when is accepted | killed | test_rule_lists |
| M143 | `<skill>/scripts/selfcheck.py` | an empty keep_when or drop_when list is accepted | killed | test_rule_lists |
| M144 | `<skill>/scripts/selfcheck.py` | one statement may stand in both keep_when and drop_when | killed | test_rule_lists |
| M145 | `<skill>/scripts/catalog.py` | verify accepts a check script that exits 2, inconclusive, as a pass | killed | test_callers_inconclusive |
| M146 | `<skill>/scripts/conventions.py` | a hit count from an inconclusive detect run is shown as a plain count | killed | test_callers_inconclusive |
| M147 | `<skill>/assets/catalog/python/py-err-002/applies.json` | a keep_when predicate is widened to cover a drop_when example, so the keep statement would swallow the drop | killed | test_list_examples |
| M148 | `<skill>/assets/catalog/typescript/fixtures/ts-type-004/applies.json` | the second keep_when predicate of an entry is widened to cover a drop_when example, so that keep statement would swallow the drop | killed | test_list_examples |

After this record, planted change M98 was repaired (its planted text had gone stale, so it did not apply) and run alone with the same command: killed by test_testing_page. The table above shows the full pass as it was run; that pass was not repeated.

## Surviving mutants

Each of these changes left every test green, or could not be applied, so a test is missing or the change
makes no difference to behaviour. A mutant that survived has a test-gap row in the defects table below; one that
could not be applied needs none:

- M98 (`scripts/gen_testing.py`): every Python 3.10 floor run is shown as passed Not applied: the text to change was not found exactly once.

## Python 3.10 floor run

Not run: no Python 3.10 interpreter was available (python3 is 3.9.6).

The README says Python 3.10 or newer. Until this section shows a run, that is a claim without a run behind it.

## Citation audit

Every rule in the catalog cites public sources. Each (rule, source URL) pair was opened and read, and judged
on whether the page backs what the rule attributes to it. This was done once, 2026-11-17 and 2026-11-18, on the catalog as it stood then, by agents reading the page text.
A person did not repeat it. It needs a reader and the network, so it is recorded data and no command here re-runs it.

All 158 pairs across 60 rules were read, not a sample. 153 of 158 pairs support their claim (96.8%), 4 support it only in part, 1 does not support it, 0 could not be opened. The figure is the readers' judgement of every pair, so a different reader may differ.

The catalog when these results were recorded held 67 rules and 181 (rule, source) pairs; the audit above read the pairs of the catalog as it stood on the dates it names.

After a later change to the catalog, 57 pairs across 25 rules were read again, by an agent and not by a person: 45 back the rule itself and 12 back a side fact, a premise or an analogue, each labelled as such in its entry, 0 support in part, 0 do not support, 0 could not be opened. Scope: the pairs the change added or altered, and every pair of a rule whose wording changed; the other pairs were not read again, so the first reading stands for them; one entry, the long-function rule py-cplx-002 (now version 2), was changed again after that reading, when a cited source was removed and its rationale rewritten, and nobody has read that new wording.

Some of the supporting pairs carry a qualifier: the page backs a side fact, or the rule says more than the page.
The two halves of the audit counted those differently, so no combined figure is given:

| Half | Supporting pairs | With no qualifier | What counted as a qualifier |
|---|---|---|---|
| A (79 pairs) | 77 | 61 | a supporting pair is qualified when the rule also says something the page does not, or is stricter than the page |
| B (79 pairs) | 76 | 67 | a supporting pair is qualified when the page backs only a side fact or an analogue, such as a JavaScript rule cited for a Python rule |

### Every miss, by rule

| Rule | Verdict | What is wrong | Status |
|---|---|---|---|
| agent-scope-002 | partial | the cited review-guidance page is mostly about insisting that new complexity be cleaned up before a change is submitted; the one point on target is to file what cannot be fixed now as a bug, and the rule does not say which claim the page backs | closed: the entry now says what the page is cited for and that its main point leans the other way; the second reading judged the pair as supporting what it is cited for |
| py-sec-002 | does not support | the TypeScript style guide page backs the TypeScript twin rule; the rule's own note says it is not support for the Python rule | closed: the source that backed only a TypeScript twin rule was removed; the rule's other pairs were not changed |
| py-time-001 | partial | the rule says comparing a naive with an aware datetime raises TypeError; the page says ordering and subtraction raise it and equality returns false without raising | closed: the rule now says ordering and subtraction raise TypeError and equality does not; the second reading judged the pair as supporting |
| ts-dep-001 | partial | the study's rate is the share of recommended packages that do not exist, not the share of generated samples as the rule words it | closed: the wording now uses the study's unit, the share of recommended packages that do not exist; the second reading judged the pair as supporting |
| ts-err-002 | partial | the cited page is the general empty-function rule; nothing on it is about promise rejections or a catch handler, which the reasoning relies on | closed: reworded as an analogy from catch blocks, with a second source; the second reading judged the pairs as supporting in the narrow sense the entry states |

### Rules that state a figure no cited page carries

| Rule | What is wrong | Status |
|---|---|---|
| py-dead-001 | says dead code is among the most consistently reported traits of generated code; no cited page reports that | closed: the sentence was removed and the rationale now follows the cited page |
| py-err-002 | gives a count of pass-only except clauses in one assistant-written SDK; no cited page has it | closed: the count was removed |
| py-err-003 | gives a count of broad handlers in the same SDK; no cited page has it | closed: both counts were removed |

### Rules whose core instruction no cited source states

Every cited page was checked for what it says, and the pair verdicts above stand. These rules also give
an instruction that is the rule's own advice and not a claim any page makes:

| Rule | What is not on any page |
|---|---|
| agent-test-001 | never delete, skip, loosen or rewrite an existing test: follows from what a refactoring is, but no cited page says it; the entry's rationale now says it is the catalog's own advice |
| agent-api-001 | ask first before removing public API: the cited pages back treating removal as a breaking change done in stages, not asking first; the entry's rationale now says it is the catalog's own advice |
| agent-scope-001 | formatting-only edits belong in their own commits: the cited page covers separating refactorings, not formatting, and the rule says never; the entry's rationale now says it is the catalog's own advice |
| agent-test-002 | a test that fails before the change and passes after: the cited pages say tests belong with the change, not this formulation; the entry's rationale now says it is the catalog's own advice |

## Self-run defects

The skill was run on its own repository, and each defect or test gap found in this repository is one row, with how to
see it fail and the change that closed it. A row without a closing change is marked pending and is generated
that way: closing a defect is an edit of its row in `docs/results/defects.json` followed by
`python3 scripts/gen_testing.py`. The classes are detection (what the tool reports or hides), workflow
(what the skill tells the agent to run), gates (checks that pass when they should not), command line
(rough edges when a command is misused), adoption (the skill on a repository that uses it) and test gap
(a planted change no test noticed).

| Id | Class | Severity | Defect | How it fails | Status |
|---|---|---|---|---|---|
| S1 | detection | high | The catalog's own Python fixtures are counted as source files, so detection proposes them | run inventory and detect on this repository: 23 of 27 proposed rules list only fixture files as their sites | **pending** (generated row: no closing change recorded yet) |
| S2 | detection | high | Files the installed tool could not parse vanish from the detect report | two Python files that do not parse: ruff reports both, detect reports a clean tool, no skipped entry and no mention of them | **pending** (generated row: no closing change recorded yet) |
| S3 | detection | medium | One selector the installed ruff does not know skips every ruff check | a check list with one selector newer than ruff: all ruff checks are skipped and ruff is reported as failed | **pending** (generated row: no closing change recorded yet) |
| S4 | workflow | medium | Inventory proposes pytest for a repository whose tests use unittest | a pyproject.toml and a unittest test file give the test command python -m pytest -q, which fails without pytest | **pending** (generated row: no closing change recorded yet) |
| S5 | gates | medium | make check is green when the checkers are missing | with no checker on PATH a wrong rule reference still passes while the fixture runs are skipped | **pending** (generated row: no closing change recorded yet) |
| S6 | gates | medium | The flags named in the skill text and references are not checked against the scripts | rename a flag in SKILL.md: self-check, validator and tests all stay green | **pending** (generated row: no closing change recorded yet) |
| S7 | gates | medium | A Python entry without a spot check is supposed to be instructed, and nothing enforces it | flip a never-spot-checked entry to enforced: every check stays green | **pending** (generated row: no closing change recorded yet) |
| S8 | command line | medium | --help is not safe or consistent across the scripts | the rename script ignores its arguments and renames on --help; the other two print a misleading error | **pending** (generated row: no closing change recorded yet) |
| S9 | command line | low | Filesystem errors print tracebacks instead of a refusal | a read-only ledger directory, or AGENTS.md being a directory, ends in a traceback | **pending** (generated row: no closing change recorded yet) |
| S10 | command line | low | catalog verify typescript reads like a corrupt catalog | the command prints a failure about the top-level keys of an entry list that has no verifier | **pending** (generated row: no closing change recorded yet) |
| S11 | detection | low | Two catalog rules are wrong on repositories like this one, and the card cannot say so | py-test-001 flags tests whose assertions sit in a helper (38 of 40 sites here); py-debug-001 flags command line output | **pending** (generated row: no closing change recorded yet) |
| S12 | workflow | low | Recording a decision for a rule not yet in the ledger needs hand-made text (an improvement, not a defect) | there is no option to record a catalog rule directly; the ledger guide asks for a rule file | **pending** (generated row: no closing change recorded yet) |
| S13 | command line | low | A check command containing a backtick exports a broken line | export a check command with a backtick: the AGENTS.md line is malformed | **pending** (generated row: no closing change recorded yet) |
| S14 | adoption | medium | The skill cannot be adopted by its own repository: the self-check rejects the exported block | export into this repository, then run the self-check: it reports the product name in AGENTS.md and the ledger path | **pending** (generated row: no closing change recorded yet) |
| T1 | test gap | low | No test pins the limit of three sites per card | change the site limit from 3 to 5 in detect.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T2 | test gap | low | No test pins the last hidden-Unicode bidirectional code point | shorten the bidirectional range by one code point in inventory.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T3 | test gap | low | No test pins the default file limit before the scope plan | raise the default file limit by one in inventory.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T4 | test gap | low | No test pins the blank line before an appended managed block | drop the blank line before an appended block in export.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T5 | test gap | low | No test refuses a rule that supersedes itself | allow a rule to be superseded by itself in ledger.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T6 | test gap | low | No test pins which YAML words are ambiguous | stop treating off, y and n as ambiguous words in miniyaml.py: every test passes | **pending** (generated row: no closing change recorded yet) |
| T7 | test gap | medium | No test fails a check that reports lines in its must-not-match fixture | let a check that reports lines in its must-not-match fixture pass in catalog.py: every test passes | closed: a test plants a reported line in the must-not-match fixture and expects the check to fail; the planted change now fails it |
| T8 | test gap | medium | No test fails a check that reports extra lines in its must-match fixture | let a check that reports extra lines in its must-match fixture pass in catalog.py: every test passes | closed: a test plants a second reported line in the must-match fixture and expects the check to fail; the planted change now fails it |

## Not proven

No effectiveness evaluation has been run on any model. Nothing on this page, or anywhere in this
repository, shows that the skill makes a coding agent produce better, cleaner or faster work. The
evaluation that could show it is a separate project and has not been run, and no pilot result exists yet to link here.

A detector-only development measurement exists and is not a finding.

Also not proven:

- That a rule is a good idea. The fixture runs show a check reports what its fixture marks and nothing in the
  clean fixture. The citation audit shows what pages say. The evidence grades are the project's own labels.
  The false-positive spot check covers only some Python rules and no TypeScript rule.
- That the mutation run finds every gap. Its mutants are the authors' own, in the skill's scripts and in the repository's own `scripts/`, and the two kinds are counted apart.
- That every rule has a check that runs. The model-judged rules have fixtures that no tool runs, and a rule whose tool is not installed
  is recorded as not run.
- That the recorder as a whole is tested: its pieces have tests, but which command runs when, and what it writes, is exercised only
  by recording.
- That the checks work on code unlike the fixtures, or that the no-network rule holds at run time: it is
  enforced by scanning imports, not by watching the process.
- That the skill runs on any other machine, system or Python than the ones recorded above.

## Changing this page

- New results: run `python3 scripts/record_testing.py`; it rewrites `docs/results/results.json` and this page.
- A defect closed or found: edit its row in `docs/results/defects.json`, then run `python3 scripts/gen_testing.py`.
- A citation miss closed: edit its row in `docs/results/audit.json`, then run the same command.
- The mutants are listed in `scripts/mutants.json`; a new one is a new entry there and a new recording.
