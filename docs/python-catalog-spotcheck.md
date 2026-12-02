# Python catalog: false-positive spot check

The first spot check, of the entries the Python catalog started with (called v0 below), was made on 2026-11-07. The last
section covers three entries added later and was made on 2026-11-18 on other corpora.

Date: 2026-11-07. Tools: ruff 0.17.4, ast-grep 0.51.1, installed in a scratch
virtual environment outside this repository. Both repositories were shallow
clones in scratch space, with the remote removed, and were only read. The same two
commits were scanned again on 2026-11-26 with the versions the catalog's `tested_with`
names, ruff 0.17.2 and ast-grep 0.51.0: every count in the table below for a ruff entry
and for py-test-001 came out the same.

| Repo | Commit used | Scanned |
|---|---|---|
| https://github.com/simonw/sqlite-utils | the head of the default branch when cloned, a commit dated 2026-10-10 | `sqlite_utils/` (10 files); `tests/` (54) for py-test-001 |
| https://github.com/pallets/flask | the head of the default branch when cloned, a commit dated 2026-10-30 | `src/` (24 files); `tests/` (41) for py-test-001 |

The commits are described, not named, so a later clone is at a newer commit and its counts will differ.

Each ruff entry ran as `ruff check --isolated --select <code>` on the source
directory, so the repositories' own lint settings did not hide anything. Tests
are scanned only by py-test-001, because tests are not rule evidence for the
others. Counts are hits inside each entry's `scope`. Inline `# noqa` comments
were honoured; rerunning with `--ignore-noqa` adds only sites the authors had
already marked as reviewed (sqlite-utils: BLE001 2, F401 1, S110 1, T100 1;
flask: F401 2).

"Wrong" means the tool misread the code. "Deliberate" means the tool is right
by its own definition but the code is intended and fine. Only "wrong" counts
as a false positive of the check; "deliberate" decides the default tier.

## Results

| Entry | Check | sqlite-utils | flask | Inspected | Judgement |
|---|---|---|---|---|---|
| py-dead-001 | F401 | 0 | 0 | - | Both projects already run ruff. |
| py-dead-002 | F841 | 0 | 0 | - | As above. |
| py-err-001 | E722 | 0 | 0 | - | The bare except in flask `app.py` re-raises and is not reported. |
| py-err-002 | S110 | 0 | 1 | 1 | Deliberate: `config.py:163` keeps an env value as a string when parsing fails, with a comment. Catching the parse error by name would still be better. 0 wrong. |
| py-err-003 | BLE001 | 0 | 4 | 4 | All deliberate: request and command-loading boundaries that hand the error to a handler or print the traceback. 0 wrong. Default tier set to instructed. |
| py-err-004 | B904 | 37 | 0 | 37 (by line) | All correct by the rule. 32 are `click.ClickException` in `cli.py`, where the traceback is never shown, so low value; the other 5 (e.g. `raise NotFoundError` inside `except StopIteration` in `db.py`) are worth chaining. 0 wrong. Tier instructed, severity low. |
| py-cplx-001 | C901 | 25 | 5 | 30 (by name and signature) | Correct by the metric, which is exact: large CLI commands, a SQL lexer, `url_for`, `make_response`. Bodies not reviewed; whether to split is a judgement call. 0 wrong. Tier instructed. |
| py-cplx-002 | PLR0915 | 8 | 0 | 8 | Correct by the metric; all 8 are also C901 hits. Contested topic, so advisory. 0 wrong. |
| py-test-001 | ast-grep | 5 | 2 | 7 | See the rule history below. Final: flask 2 genuine (`test_helpers.py:220` builds an `AssertionError` without raising it, so the test can never fail; `test_basic.py:1631` records `rv` and never checks it). sqlite-utils 5 deliberate does-not-raise tests (`test_vacuum`, `test_optimize_fts`, ...). 0 wrong. Tier instructed. |
| py-debug-001 | T201 | 0 (3 raw) | 0 | 3 | The 3 raw hits are all in `cli.py` (table output and a pdb notice): deliberate, and out of scope by the entry's `exclude`. |
| py-debug-002 | T100 | 0 | 0 | 1 | `cli.py` imports pdb for an opt-in `--pdb` flag and marks the import `# noqa: T100`, so it is not counted. Deliberate. |
| py-sql-001 | S608 | 29 | 0 | 18 | None of the 18 inspected formats a value into SQL: they insert identifiers through `quote_identifier`, constant clauses, or a caller-supplied `where` fragment that the API documents (values travel as `?` parameters). Deliberate for a SQL-building library. 0 wrong in the sense of misread code, but 0 of 18 actionable here, so tier instructed, not enforced. |
| py-args-001 | B006 | 0 | 0 | - | - |

## Changes made because of this check

- **py-test-001 rule, first version:** sqlite-utils 7, flask 19. 1 of 7 and
  17 of 19 were wrong: a `@pytest.fixture` named `test_db_and_path`, view and
  command functions named `test` nested inside tests, and tests that assert
  through helpers such as `common_object_test(app)`. The rule now ignores
  functions nested in functions, fixtures, and calls to helpers named
  `assert*`, `check*`, `verify*`, `expect*` or `*_test`. Each case has a
  must-not-match fixture. Helpers with other names are still reported.
- **Commented-out code (ruff ERA001) dropped from v0.** 5 hits (1 sqlite-utils,
  4 flask), all wrong: path notes such as `# Unix (prefix/lib/pythonX.Y/site-packages)`,
  a tuple layout description, and a deliberately kept "original implementation"
  note. A check that was wrong 5 of 5 times here would spend proposal slots on
  noise.

## Not in v0

- **P02 unlisted or hallucinated imports.** Neither ruff nor an ast-grep rule
  can check imports against the manifest; it needs a resolver that maps
  distribution names to import names (deptry does this). No tool or script check
  for it has been added. The catalog's py-dep-001 asks a model the question
  instead (a model-judged rule, advisory, with no tool behind it), and a script
  entry remains a possible later step.

## Limits

Two mature, human-maintained projects that already run ruff are a test for
false positives, not for how much slop the catalog finds. Inspection was by
reading each listed line and its surrounding function, one reviewer.

## Project-written checks: py-err-005, py-init-001 and py-cplx-003

Date: 2026-11-18. These three entries are checked by scripts in the skill, not by a tool
that ships its own rules, and the two repositories above were not used: the corpora
were the Python 3.14.8 standard library (654 files) and the `pip` 26.2.1 vendored
libraries (248 files, `pip/_vendor` of the wheel in the standard library's
`ensurepip/_bundled` folder; a distribution that removes the vendored copies has
no such folder to scan), both read in place and never run. Counts depend on the
interpreter build. The command was
`python3 -I -B <skill>/assets/catalog/python/<id>/check.py --exclude '*/test/*'
--exclude '*/tests/*' --exclude '*/idle_test/*' <directory>`. A file that is a
symbolic link is skipped by design, so the directories were scanned at their real
location. After the review fixes the three checks were run again: err-005 0 and 0,
init-001 14 and 3 (the same 14 sites as before), cplx-003 758 and 159, and no file
was left unchecked.

| Entry | Standard library | pip vendored | Inspected | Judgement |
|---|---|---|---|---|
| py-err-005 | 0 | 0 | - | A dead handler is rare in code that has been run for years; the sites are in the fixtures. No false positive can show here, and no recall either. Severity is high because a hit is proven dead code, not because hits are common. |
| py-init-001 | 14 | 3 | the 14 in the standard library | Each of the 14 puts its own setup in place of the parent's (exception classes that set their own `args`, `Term.__init__` calling the parent through the alias `TS__init__`, `ExtensionFileLoader`, the multiprocessing process classes, and others). I read each body and none looked like a forgotten call, but I did not trace what each parent sets up, so a hit says "confirm", not "fix". The first run also reported `ArgumentParser` and `_ArgumentGroup`, which keep the parent's bound `__init__` in a variable and call that; the check now counts any use of an `__init__` attribute, and a fixture pins it. |
| py-cplx-003 | 758 | 159 | scores only | The score is exact by its published rules; whether to split a function is a judgement call. The largest function in the standard library scores 410. 917 hits (758 and 159) in 296 of the 902 files scanned is too many for a gate, so the entry is a prompt. |

Each entry is `instructed`: with one hand-read corpus and no second repository
review, the rule that an entry without a full spot check starts as `instructed`
applies. Counts are not a finding about the code and show nothing about any
effect of the skill.
