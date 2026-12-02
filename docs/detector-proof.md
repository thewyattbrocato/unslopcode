# Detector proof: `detect.py` against the real tools

Result: **the counts match.** On two public sample repos, the skill's `scripts/detect.py` reported the same number of diagnostics as a direct run of the real tool for all 27 checks (26 from the catalog, 1 proof-only), including the 16 that found nothing. The `hits`/`excluded` split is explained row by row below. **No count mismatch was found. That is not the same as no bug:** the proof also shows that `detect.py` ignores the catalog's `scope`, that its language handling hides matches, and that test-only checks can never become candidates. See [Known gaps and follow-ups](#known-gaps-and-follow-ups). `detect.py` and the catalog were unchanged for this proof. The follow-up change has since changed `detect.py` for findings 1 to 3 and for eslint rule enablement, and widened the `ts-test-002` assertion regex in the catalog; [After the follow-up](#after-the-follow-up) re-measures what changed. The tables and findings below are the proof as it was made.

Until now `detect.py` had only been tested against stubs. This is the first run against ruff, eslint and ast-grep themselves.

## Tools

Pinned, installed off PATH; for each command below PATH was prefixed for that one command only.

| Tool | Version | Where it ran from |
|---|---|---|
| ruff | 0.17.2 | its own private install, outside the repository |
| ast-grep | 0.51.0 | its own private install, outside the repository |
| eslint | 10.13.0 | its own private install, outside the repository |
| vulture | 2.16 | its own private install, outside the repository (used from the re-run on the current catalog below; it was not a `detect.py` method when the proof was first made) |
| knip | 6.44.2 | its own private install, outside the repository (same) |

Python 3.14.8, Node v26.12.1, macOS arm64.

## Sample repos

Shallow clones (`--depth 1`), each into its own new folder (`$SAMPLES` below), outside every git repo. They are disposable and untrusted: no code from them was run and no package manager touched them.

| Repo | URL | Commit used | License |
|---|---|---|---|
| requests (Python) | https://github.com/psf/requests | the head of the default branch at the time of the run, a commit dated 2026-10-26 | Apache-2.0 |
| fastify (JavaScript with TypeScript types) | https://github.com/fastify/fastify | the head of the default branch at the time of the run, a commit dated 2026-11-07 | MIT |

The commits are described, not named: a clone made later is at a newer commit, so the per-repository numbers in the tables below
will differ from yours. What a reader can check on any commit is that each row's direct and detector counts agree.

```
git -c core.hooksPath=/dev/null clone --depth 1 --no-tags https://github.com/psf/requests.git     $SAMPLES/requests
git -c core.hooksPath=/dev/null clone --depth 1 --no-tags https://github.com/fastify/fastify.git  $SAMPLES/fastify
```

### The one change made to a sample

fastify has its own `eslint.config.js` at the root. `detect.py` only runs eslint when the repository has a root config, and eslint would load it, which is repository code (it requires `neostandard`). That file was never executed. In the disposable clone it was overwritten with this minimal config, written for the proof, core rules only, no imports:

```js
// Minimal proof config (written for this proof; not the sample's own config).
// Core rules only, no plugins, no imports.
module.exports = [
  {
    files: ["**/*.js", "**/*.mjs", "**/*.cjs"],
    languageOptions: { ecmaVersion: "latest", sourceType: "commonjs" },
    rules: { complexity: "warn", "no-empty": "warn", "no-unreachable": "warn" },
  },
];
```

This puts the config in the sample's root instead of passing it by flag, because `detect.py` passes no config flag and its root-config gate would otherwise skip eslint. `complexity: "warn"` is ESLint's default threshold (20), the same as the catalog check. The config sets `sourceType: "commonjs"` for `**/*.mjs` too, so eslint failed to parse all 6 `.mjs` files (see the eslint caveat below). requests' own `pyproject.toml` ruff settings (a data file) were left in place and apply to both runs.

## Commands

From the repo root. `TOOLS` is the folder that holds the five private installs and `SAMPLES` the folder that holds the two clones; `SKILL` is the directory that holds `SKILL.md`.

```
PATH=$TOOLS/ruff-0.17.2/venv/bin:$TOOLS/ast-grep-0.51.0/venv/bin:$TOOLS/eslint-10.13.0/node_modules/.bin:$TOOLS/vulture-2.16/venv/bin:$TOOLS/knip-6.44.2/node_modules/.bin:$PATH \
  python3 -I tests/proof_detector.py $SAMPLES/requests \
  $SKILL/assets/catalog/python.yaml

PATH=$TOOLS/ruff-0.17.2/venv/bin:$TOOLS/ast-grep-0.51.0/venv/bin:$TOOLS/eslint-10.13.0/node_modules/.bin:$TOOLS/vulture-2.16/venv/bin:$TOOLS/knip-6.44.2/node_modules/.bin:$PATH \
  python3 -I tests/proof_detector.py $SAMPLES/fastify \
  $SKILL/assets/catalog/typescript.yaml tests/proof_checks.yaml
```

`TOOLS` holds the five private installs. The first proof (below) was made with the first three only; vulture and knip are on `PATH` here because the catalog now has entries that use them, and with either missing the script prints `SKIPPED by detector` for those entries and exits 2, which is inconclusive and never a match. On the current catalog both commands exit 0 (see [Reproduction on the current catalog](#reproduction-on-the-current-catalog)).

For each check `tests/proof_detector.py` runs the detector (`detect.load_checks` + `detect.detect`, all checks of the files at once) and then the direct commands from the repo root, using the same flags `detect.py` uses today (the script was brought in step with `detect.py`, in the commit that added `--rule` to its direct runs; the proof was first run before that):

```
ruff check --select <refs of the one check> --output-format json --no-cache --no-fix --exit-zero .
eslint . --format json --no-cache --rule '<rule>: error' ...   # one --rule per ref of the check; counted by ruleId in the check's refs
ast-grep scan --rule <rule file> --json=compact .               # a rule in another language, or a check with no scope.languages
ast-grep scan --inline-rules '<rule text, language line replaced>' --json=compact .   # once per ast-grep language, for a TypeScript, Tsx or JavaScript rule
```

The last form runs once for each ast-grep language of the catalog languages in the check's `scope.languages` (typescript: TypeScript and Tsx; javascript: JavaScript), and the script adds up the diagnostics of those runs. The language table is written out in the script, not read from `detect.py`. The other kinds of entry have a direct run of their own:

```
vulture --min-confidence <floor> <every tracked .py file>        # the floor and kinds of the check's ref are applied by the script
knip --no-progress --reporter json --include <issue types>       # one path counted per item of those types in the JSON report
python3 -I -B <check script> --json .                            # a Python check script that ships in the skill
node --permission --allow-fs-read=<repo> --allow-fs-read=<script> <check script> --json .   # a Node check script (.mjs)
```

It compares the direct count with the detector's `diagnostics` and exits 1 on any difference, or 2 when the detector skipped a check, so nothing was compared. It also runs an independent leg that compares `out_of_scope` exactly and bounds `excluded: test` and `hits`; other classes of `excluded` are not compared. The ruff direct run selects one check's codes, while the detector selects all checks' codes in one run and splits them by prefix, so the split is tested too. For ast-grep and eslint the direct commands carry the same flags `detect.py` uses (see "How circular the comparison is").

## Results

`direct` and `detector` are the diagnostic counts. `hits` is the detector's distinct `file:line` sites in source files; `excluded` is the detector's diagnostics in files it does not treat as source. Rows with 0 everywhere are not repeated in the explanation.

### requests, `python.yaml` (ruff ×12, ast-grep ×1)

| Check | Tool / rule | Direct | Detector | Hits | Explanation |
|---|---|---|---|---|---|
| py-err-004 | ruff B904 | 27 | 27 | 27 | All in `src/`, one site each. |
| py-cplx-001 | ruff C901 | 11 | 11 | 11 | All in `src/`. |
| py-cplx-002 | ruff PLR0915 | 2 | 2 | 2 | All in `src/`. |
| py-debug-001 | ruff T201 | 5 | 5 | 2 | 2 in `src/requests/` (`certs.py:18`, `help.py:128`); 3 in `tests/test_requests.py` (lines 286, 637, 758), which the detector classes as `test` and lists under `excluded`. |
| py-test-001 | ast-grep `python/py-test-001/rule.yml` | 10 | 10 | 0 | All 10 are in `tests/`, so all are `excluded: test`. A check aimed at test files can never reach `hits >= 1`, so it can never become a candidate (finding 3). |
| py-dead-001 F401, py-dead-002 F841, py-err-001 E722, py-err-002 S110, py-err-003 BLE001, py-debug-002 T100, py-sql-001 S608, py-args-001 | ruff | 0 | 0 | 0 | Nothing found. F401 is 0 only because requests' `per-file-ignores` hides 35 hits in three re-export files (`ruff --isolated` finds 35). |

Both ruff runs honour requests' `exclude = ["docs/", "ext/"]` and `per-file-ignores`, so those paths contribute to neither count.

### fastify, `typescript.yaml` (ast-grep ×12, eslint ×1) and `tests/proof_checks.yaml` (eslint ×1)

| Check | Tool / rule | Direct | Detector | Hits | Explanation |
|---|---|---|---|---|---|
| ts-type-001 | ast-grep, explicit `any` | 63 | 63 | 27 | 63 diagnostics sit on 40 distinct lines (11 lines carry more than one `any`). 27 lines are in `types/`, counted as source, and 13 in `test/`; the 13 test lines hold 23 diagnostics, which is `excluded: test: 23`. All 15 files in `types/` are `.d.ts`, which the catalog entry's `scope.exclude` rules out, so the 27 hits should not be proposal sites (finding 1). |
| ts-type-003 | ast-grep | 1 | 1 | 0 | The one match is in `test/`. |
| ts-type-004 | ast-grep | 1 | 1 | 1 | In `types/`. |
| ts-dbg-002 | ast-grep, `console.log` etc. | 13 | 13 | 5 | 5 in `examples/typescript-server.ts` (lines 65-68, 78), 8 in `test/` (`excluded: test: 8`). The entry's `scope.exclude` has `**/examples/**`, so the 5 hits should not count (finding 1). |
| ts-cx-001 | eslint `complexity` (catalog check) | 12 | 12 | 10 | 12 functions over the threshold. Two are in `lib/config-validator.js:10` and `lib/error-serializer.js:44`, whose first lines say "autogenerated by build/...", so the detector classes them `generated` (`excluded: generated: 2`). The other 10 are in `fastify.js` (2) and `lib/` (8). All 12 exist only because the substitute config turns `complexity` on: `detect.py` passes no rule flag, so the check reports only what the repository's own config enables. fastify's own `eslint.config.js` does not set `complexity`, and it ignores both `generated` files (not run: it would load repository code). |
| x-proof-eslint-001 | eslint `no-empty`, `no-unreachable` (proof-only) | 2 | 2 | 0 | Both are `no-empty` in `test/` (`test/listen.3.test.js:26`, `test/logger/logger-test-utils.js:23`). This is the only multi-rule `ref`, so it tests the comma split. |
| ts-type-002, ts-dead-002, ts-dbg-001, ts-test-001, ts-sec-001 | ast-grep | 0 | 0 | 0 | Nothing found, also when the same rules are run as JavaScript (reviewer's re-run). |
| ts-err-001, ts-err-002, ts-test-002 | ast-grep | 0 | 0 | 0 | **Not real absences.** Run as `language: JavaScript` the same rules match 2, 1 and 154 times (see finding 2). |

## Findings

Status after the follow-up: findings 1, 2 and 3 are fixed in `detect.py` and finding 2's side effect on `ts-test-002` is fixed by a later follow-up change (a widened assertion regex in the rule file, see After the follow-up); finding 4 is fixed too: `detect.py` now lists a file eslint or ruff could not parse under `unparsed`, with the tool's message. The text is the findings as they were made.

The 27 counts agree, but the proof output shows four problems in `detect.py` and its catalog. Numbers in findings 1-4 come from an independent review that re-ran the proof and separate probes; none was changed here.

1. **`detect.py` ignores the catalog's `scope.paths` and `scope.exclude`.** It reads only `id`, `severity` and `detection`; the README (now the reference) says other keys are ignored. On fastify, 32 of the 43 source hits sit in paths the entries exclude: `ts-type-001` has 27 hits in `types/`, all `.d.ts` files, and its `scope.exclude` has `**/*.d.ts`; `ts-dbg-002` has 5 hits in `examples/typescript-server.ts`, and its `scope.exclude` has `**/examples/**`. With `scope.exclude` applied, fastify's source hits fall from 43 to 11 (43 = 27 + 5 + 10 + 1 for `ts-type-001`, `ts-dbg-002`, `ts-cx-001`, `ts-type-004`). SKILL.md step 3 makes any check with `hits >= 2` a candidate, so `ts-type-001` and `ts-dbg-002` would become proposal cards ("27 sites in source files", "5 sites in source files") for sites the catalog rules out. A probe repo confirmed it: `types/index.d.ts` containing `any` came back as a source site of `ts-type-001`.
2. **The `language: TypeScript` rules skip more than `.js`, and the skip hides matches.** ast-grep applies `TypeScript` to `.ts`, `.mts` and `.cts` only. fastify has 264 tracked `.js` and 33 `.ts` files, so the `.js` files are not scanned. Three "nothing found" rows are gap effects, not absences: run as `language: JavaScript`, `ts-err-001` (high, empty catch) matches 2 (`test/logger/logger-test-utils.js:23`, `test/listen.3.test.js:26`), `ts-err-002` (high, empty `.catch`) 1 (`test/internals/reply.test.js:32`), `ts-test-002` 154 (all in `test/`). `ts-dbg-002` finds 13 in `.ts` files as shipped and 32 more in `.js` files as JavaScript (build 2, examples 12, scripts 16, test 2). The gap also covers `.tsx`, `.jsx`, `.mjs` and `.cjs`: ast-grep parses `.tsx` only as `Tsx`, and a probe with the same text in `a.tsx` and `b.ts` reported `ts-type-001` for `b.ts` only. Every TypeScript catalog scope covers `.tsx` files, so on a React/TSX codebase the catalog's ast-grep checks miss most of its files. `tests/test_catalog_typescript.py` hides this: it rewrites each rule's `language` from the fixture's suffix before running it, while `detect.py` passes the rule file unchanged. Closing the gap naively adds false positives: `ts-test-002`'s `^(t|tt)\.\w+$` regex does not count node:test's `t.assert.throws(...)` as an assertion.
3. **Checks aimed at test files can never become candidates.** A candidate needs `hits >= 1`, and test files are `excluded`, never hits. `py-test-001` shows 10 diagnostics, 0 hits, `excluded: {test: 10}`. The same holds for `ts-test-001` (severity high, `.only`) and `ts-test-002`: a probe with three `.only` calls in `test/a.test.ts` and `src/a.spec.ts` gave 3 diagnostics, 0 hits, `excluded: {test: 3}`. Test-only checks therefore never reach a proposal.
4. **eslint parse failures look like success.** The substitute config applies `sourceType: "commonjs"` to `**/*.mjs`, so all 6 `.mjs` files (including `examples/simple.mjs`, classed as source) failed to parse ("'import' and 'export' may appear only with 'sourceType: module'"). Those come back as messages with `ruleId: null`, which both `detect.py` and the proof script drop, and `detect.py` still reports eslint as `ok`. eslint also emitted 12 "Unused eslint-disable directive" messages with `ruleId: null`. So the eslint rows did not analyse the `.mjs` files.

## How circular the comparison is

For ast-grep and eslint the "direct" argvs in `tests/proof_detector.py` carry the same flags `detect.py` runs (the `--rule` flags for eslint, one run per ast-grep language for a TypeScript, Tsx or JavaScript rule); the script builds them itself, so a change to `detect.py`'s flags has to be copied there by hand. It imports `detect.load_checks` and `detect.relative_path` and applies the same `code`/`ruleId` filters. So 15 of the 27 rows (13 ast-grep, 2 eslint) only show that `detect.py` neither drops nor duplicates JSON items. The one piece of real logic tested is ruff's split of one run into checks by code prefix. The script compares `diagnostics` exactly, and, through its independent leg, `out_of_scope` exactly and `excluded: test` and `hits` within bounds.

An independent comparison would count without importing `detect`, with a different command or output format, and would compare `hits` and `excluded` too. The reviewer did this for the diagnostics and got the same numbers: `ruff check --select <all 12 codes> --statistics` (B904 27, C901 11, T201 5, PLR0915 2) and `--output-format concise` for the T201 sites; `ast-grep scan --rule <rule> --json=stream | wc -l` per rule, matching every fastify row; a separate parse of eslint's JSON (complexity 12, no-empty 2). The breakdowns (40 distinct lines, 11 lines with more than one `any`, 27 lines/40 diagnostics in `types/`, 13 lines/23 diagnostics in `test/`) also matched. Nothing equivalent exists yet for `hits` and `excluded`, and ground truth for "real source" would still need a human or a separate classifier.

Raw output of both runs is not committed; the reviewer's independent re-run reproduced all 27 rows.

## What this proof does not show

These limits describe the proof run as it was made. The follow-up does not widen them except where [After the follow-up](#after-the-follow-up) says so.

- **Two repos, one commit each.** It shows the counts agree here, not that they agree everywhere. Sixteen of the 27 checks are 0 against 0, which shows the plumbing runs but little else; 3 of the 16 are gap effects (finding 2).
- **The direct run is not independent.** See "How circular the comparison is". It supports "diagnostic parsing and ruff's prefix split are right for these inputs", not that the flags are the best ones. `hits` and `excluded` are not compared by the script.
- **`hits` and `excluded` were checked against path and header evidence, not against a ground truth** of what is "real" source, and findings 1 and 3 show where that classification disagrees with the catalog. The classification rules themselves (`inventory.py`) are unchanged and out of scope.
- **The catalog has one eslint check, not two.** `ts-cx-001` (`complexity`) is the only `method: eslint` entry, so the second eslint row is proof-only (`tests/proof_checks.yaml`), not a catalog check. Since then ts-err-003 and ts-sec-002 were added as `method: eslint` entries; the first proof did not run them, and the re-run on the current catalog does.
- **eslint ran with a substituted, minimal config, on JavaScript only.** No TypeScript parser is installed (and none was allowed), so eslint did not read fastify's 33 `.ts` files, and it failed to parse the `.mjs` files (finding 4). The path where the repository's own eslint config is loaded was not exercised.
- **ast-grep scanned only `.ts`, `.mts` and `.cts` for the TypeScript rules.** See finding 2. A direct `ast-grep run --lang javascript -p 'console.log($$$A)'` finds 32 calls in the `.js` files that no catalog rule reports.
- **Not exercised:** `detection.counter`, `--scope`, `--timeout`, tool failure and skip paths with the real tools, and untracked files. The knip checks were not exercised by the first run either, because knip was not yet a `detect.py` method; the [re-run on the current catalog](#reproduction-on-the-current-catalog) compares them with a direct run of knip. A later probe with ast-grep 0.51.0 confirmed `TypeScript` covers `.ts`, `.mts`, `.cts`; `JavaScript` covers `.js`, `.jsx`, `.mjs`, `.cjs`; neither covers `.tsx`.
- **One platform and one tool version each:** macOS arm64, ruff 0.17.2, ast-grep 0.51.0, eslint 10.13.0.
- **Locations are machine-specific.** The tool installs and the sample clones are private folders on the machine that ran the proof; this document describes them and gives no path.

## After the follow-up

The follow-up change altered `detect.py` in four ways: it applies the catalog's `scope.paths` and `scope.exclude`; it runs an ast-grep rule in TypeScript, Tsx or JavaScript once per ast-grep language of the entry's `scope.languages`; a check whose `scope.paths` all name test files counts test files as its hits; and it passes an eslint check's rules to eslint with `--rule`, so a rule the repository's config leaves off still runs. A run in a language the rule does not compile in (the angle-bracket `type_assertion` of `ts-type-007` exists in TypeScript only; ast-grep exits 8) is skipped, not failed, when none of the check's `scope.paths` can reach files of that language, so a `.ts`-only rule still runs on a repository with no `.tsx` file and ast-grep stays `ok`; a compile failure for a language the paths do reach, or any other failure, still skips the check with the language named. The unit tests plant each problem in temporary repositories, and one test compiles every ast-grep catalog entry for each language its `scope.paths` can reach.

Re-run with the same pinned tools on the same two sample commits (the same disposable clones, fastify with the same substitute `eslint.config.js`), using the catalog as it is now, which holds more checks than when the proof ran (18 on requests; 16 on fastify plus the proof-only one). Raw output is not committed. `tests/proof_detector.py` was changed so its direct runs use the same `--rule` flags and write the per-language ast-grep runs out themselves; it exits 0 on both repos, so every `diagnostics` count equals its direct run (18 of 18 and 17 of 17). It still does not compare `hits`, `excluded` or `out_of_scope`.

Re-run once more on the catalog with the amended and new entries (30 checks on requests; 19 on fastify plus the proof-only one), it exits 0 on both repos and every `diagnostics` count equals its direct run. The one direct run that cannot compile, `ts-type-007` as Tsx, exits 8 and counts 0, which is what `detect.py` does for it too.

What changed on fastify (`diag` is `diagnostics`, `oos` is `out_of_scope`):

| Check | At proof time | Now | Why |
|---|---|---|---|
| ts-type-001 | 63 diag, 27 hits | 63 diag, 63 oos, 0 hits | Every diagnostic is in a `.d.ts` file or a test path, both in the entry's `scope.exclude`. |
| ts-dbg-002 | 13 diag, 5 hits | 45 diag, 43 oos, 2 excluded (generated), 0 hits | `.js` files are scanned now, so there are more diagnostics; the 43 are in paths the entry's `scope.exclude` rules out (tests, examples, scripts and the like). |
| ts-type-003 | 1 diag, 0 hits | 1 diag, 1 oos, 0 hits | The match is in `test/`, which the entry excludes. |
| ts-cx-001, ts-type-004 | 12 diag, 10 hits; 1 diag, 1 hit | the same | In scope. |
| ts-err-001, ts-err-002 | 0 diag | 2 and 1 diag, 0 hits | Found now that `.js` files are scanned; all are in `test/`, which the entries do not treat as source, so `excluded: test`. |
| ts-test-002 | 0 diag | 154 diag, 154 hits | `.js` files are scanned and the check targets tests, so its hits are in test files. In 147 of the 154 the matched text contains `assert.`: the rule does not count node:test's `t.assert.*` as an assertion, so almost all of these were false positives. The later follow-up change widened the rule's assertion regex from `^(t|tt)\.\w+$` to `^(t|tt)(\.\w+)+$`; re-measured on the same fastify commit with the same pinned tools, the check reports 7 diagnostics and 7 hits (154 before the change, on the same copy), and the two of the 7 sites that were read (`test/wrap-thenable.test.js:8`, `test/http2/closing.test.js:118`) are tests that call no assertion. |

The source hits of `ts-type-001`, `ts-dbg-002`, `ts-cx-001` and `ts-type-004` together fall from 43 (27 + 5 + 10 + 1) to 11 (0 + 0 + 10 + 1), the figure finding 1 predicted. On requests, `py-test-001` goes from 0 hits to 10 (all 10 diagnostics are in `tests/` and the check targets tests), and `py-test-002`, not in the proof's catalog, reports 3 hits. `py-debug-001` keeps its 5 diagnostics and 2 hits; the 3 in `tests/test_requests.py` are now `out_of_scope` instead of `excluded: test`.

## Reproduction on the current catalog

The catalog has grown since the proof, and `tests/proof_detector.py` has been extended to compare every kind of entry in it: a vulture entry has no rule file, so it is run by `vulture` directly; a knip entry by `knip` with its JSON reporter; a script entry by the script itself, and a Node check script (`.mjs`) was once handed to ast-grep, which crashed the run. Before the change both commands in [Commands](#commands) ended with an exit status of 1 and no result: the Python one with a `TypeError` on the first vulture entry (`py-dead-003`, which has no rule file) when vulture is on `PATH`, or on the first script entry (`py-err-005`, a Python script handed to ast-grep) when it is not; the TypeScript one printed rows until the first knip entry (a `TypeError` for the same reason) or, with knip missing, until the `.mjs` script `ts-merge-001`, where it stopped. A test (`tests/test_proof_detector.py`) now runs the real command on a small repository that plants each case.

Run on the same two sample commits with the pinned tools, the current catalog and the commands above (vulture and knip on `PATH`):

| Repo | Checks compared | Matched | Exit status | What the detector reported |
|---|---|---|---|---|
| requests, `python.yaml` | 35 (28 ruff, 2 ast-grep, 3 Python check scripts, 2 vulture) | 35 | 0 | status `findings` |
| fastify, `typescript.yaml` and `tests/proof_checks.yaml` | 24 (16 ast-grep, 4 eslint of which 1 is proof-only, 3 knip, 1 Node check script) | 24 | 0 | status `inconclusive`: eslint could not parse the 6 `.mjs` files under the substitute config, which is finding 4 and is left as it was |

The script prints one row per check with the same columns as the tables above, and ends `MATCH` for a row whose direct and detector counts are equal and whose `split=` verdict, the independent leg's, is `OK` (the row also prints `out_of_scope`). The diagnostics counts above hold for these two commits; it is the agreement between the two counts on each row, not the counts, that a later clone can reproduce. The comparison of `diagnostics` is as before, and for the entries that call a tool or a script the direct run uses the same command as `detect.py`, so those rows show the output is read without loss; vulture's confidence floor and kinds are applied by the script itself, which makes that split an independent check.

## Known gaps and follow-ups

Each gap below is still open after the follow-up changes. What those changes closed (finding 1, the language mapping of finding 2, finding 3, finding 4's unreported parse failures, the eslint rule enablement, and the `ts-test-002` assertion regex) is described in [After the follow-up](#after-the-follow-up) and is no longer listed.

| Gap | Finding | Follow-up |
|---|---|---|
| The comparison script's direct run is the same commands as `detect.py`'s, so it shows the output is parsed correctly, not that the flags are right. Its independent leg (its own glob matcher and test-file rule, no `detect` function) compares `out_of_scope` exactly and bounds `excluded: test` and `hits`; it cannot tell generated-by-header, untracked or ignored files from a path, so those classes of `excluded` are not compared | circularity | Count with a different command or output format, and compare the other `excluded` classes against git's own file lists |
| A check with no `scope.languages` runs its ast-grep rule in the rule file's own language only (every catalog entry declares it) | new | Declare `scope.languages` in hand-written checks files |
| Only one entry has a `.tsx` fixture pair (`ts-dbg-001`); for the other ast-grep entries whose paths reach `.tsx`, what a rule reports in the Tsx grammar is checked only by the compile test and by runs on real repositories, not against marked lines | new | Add a `.tsx` match and nomatch fixture for each of those rules |
