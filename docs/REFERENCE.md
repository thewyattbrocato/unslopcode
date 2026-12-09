# Reference

The full technical reference for the skill: what each script does, the checks that guard this repository, the
ledger format and the rule catalog. The [README](../README.md) is the short version.

An Agent Skill that, pointed at a codebase, helps clean it up and proposes
sourced rules for the AI coding agent one at a time, asking first and
explaining why. Decisions go to a rules ledger the user owns, exported to a
block in `AGENTS.md`. The slash command is `/<name>`, where `<name>` is the
`name` field of `SKILL.md`.

## Changed: exit status of `detect.py` and the check scripts

This changes what these commands return to the shell, so it comes first. Before, a run
that could not honestly say clean (a missing tool, a file no check read, a rule that
failed, a timeout) still exited like a clean one. Now it has its own status, 2.

| Command | Before | Now |
|---|---|---|
| `detect.py` | exit 0 whenever it printed a report, with findings or without, even with a missing tool, unparsed files or a timeout (those showed only in the JSON and on stderr); exit 1 only when the checks file or the repository could not be loaded | exit 0 clean; exit 1 findings; exit 2 inconclusive, which also covers a checks file or repository it cannot load, a usage error and a crash |
| a check script | exit 0 for nothing found, even with paths not checked; 1 for something found; 2 for bad usage; 3 for nothing found and not one file readable | exit 0 clean; 1 findings with every path checked; 2 for any path not checked (the findings are still printed), bad usage or a crash; 3 is gone |
| a check script with `--json` | always exit 0 | the same statuses as without it |

The JSON of both carries a stable `status` (`clean`, `findings` or `inconclusive`) and
`reasons` (empty unless the run is inconclusive); every earlier field and message is
kept. An inconclusive run is never reported or counted as clean, and one that also has
findings still lists them: it exits 2, because the run could not say clean, and the
findings it has are real. The kinds of reason are in [Detect](#detect). In this
repository the commands that read these results handle status 2, as a failure or a
refusal and never as clean: `catalog.py verify` fails an entry whose script exits 2,
`fixplan.py` and `fixapply.py` read a script's report whatever its status and still
refuse when a tool cannot run, `conventions.py --detect` marks the hit count of a
check an inconclusive run names (`inconclusive: true`), and the proof run in
`tests/proof_detector.py` exits 2 when the detector skipped a check. `export.py`,
`demote.py`, `selfcheck.py`, the Makefile and the CI workflows never run
`detect.py` or a check script, so they needed no change. `redundancy.py` is new and
follows the same convention (0 clean, 1 findings, 2 inconclusive); see
[Redundancy screen](#redundancy-screen).

Do not game the check. When a check finds something, change the code, or report the
finding and why it stays. Never edit the detector, the check files, an allowlist, an
ignore list or the ledger, and never skip a tool or narrow the scope, just to reach
zero findings. Never report an inconclusive run as clean.

This project provisionally chose this exit status; its owner may reverse it.

## Contents

- [Changed: exit status of `detect.py` and the check scripts](#changed-exit-status-of-detectpy-and-the-check-scripts)
- [Evidence and ideas](#evidence-and-ideas)
- [Layout](#layout)
- [Checks](#checks)
  - [No book text](#no-book-text)
  - [Prose hygiene](#prose-hygiene)
- [The name](#the-name)
- [Inventory](#inventory)
- [Detect](#detect)
- [Redundancy screen](#redundancy-screen)
- [Conventions](#conventions)
- [The rules ledger](#the-rules-ledger)
- [Export](#export)
- [Decision counts file](#decision-counts-file)
- [Demote a rule](#demote-a-rule)
- [Batched fixes: the plan, and applying it](#batched-fixes-the-plan-and-applying-it)
- [Org packs](#org-packs)
- [Try the commands](#try-the-commands)
- [Not built yet](#not-built-yet)
- [The rule catalog](#the-rule-catalog)
- [Catalogs](#catalogs)

## Evidence and ideas

- [Testing](TESTING.md): what is tested, how to reproduce its test, fixture, mutation and Python 3.10 results with one command, and what is not proven.
- [Ideas](IDEAS.md): the ideas behind the approach, with public sources only.
- Release tools: the leak scanner `scripts/release_scan.py`, the clean-history builder `scripts/release_history.py` and the workflows in `.github/workflows/`; nothing in them publishes anything. The scanner reads the terms it must not find, and the shapes of your own internal identifiers (task ids, branch names, tool folders), from a patterns file you keep outside the repository: one per line, a plain term or a `re:` regular expression, with an optional `[label]` first. `release_scan.py --help` documents the format; without the file the scanner still runs, with its built-in patterns for home folders, temporary folders and email addresses.
- Credit: the per-rule keep-or-drop criteria, the inconclusive result and the do-not-game instruction are ideas adapted from Modern Web Guidance by the Chrome team (Apache-2.0), in this project's own words and design; no text or code was copied.

## Layout

```
<skill>/                  the Agent Skill; the directory name is the skill name
  SKILL.md                the 7-step workflow the agent follows
  scripts/                stdlib Python, no network
  assets/rules.schema.json  field structure of the rules ledger
  assets/catalog/         built-in rules per language, with fixtures and check scripts
  assets/conventions.yaml  practices conventions.py can measure, with its schema
  references/             proposal card, ledger guide, export, self-check rubric, repo conventions, org packs,
                          demote, batched fixes (the plan, applying and undoing it, one-site fixes)
docs/                     this reference, the TESTING and IDEAS pages, the brand page, review records, recorded results
assets/                   the README's images: how-it-works diagram, brand/ mark, wordmark and preview image
scripts/                  record and generate the TESTING page, check the docs' and the page's links, scan for what must not be
                          published (release_scan.py), build a clean history branch (release_history.py), build the
                          one-page site (build_site.py) and guard pull requests (scan_pull_request.py,
                          check_signoff.py) and time the skill's slow paths on a pinned corpus (bench.py);
                          written for the standard library only, but outside the no-network check below, which
                          scans the skill's scripts
site/                     the one-page site, generated from README.md and the brand files; never edited by hand
release/                  the scan's reviewed fixture allowlist
.github/                  the CI, release and pull-request guard workflows, and the pull request template
tests/                    unit tests, run with unittest
  sample_repos/           two invented repos for end-to-end dry runs
  transcripts/            dry-run transcripts, reviewed against the rubric
README.md                 the short landing page; this file is the long one
Makefile  LICENSE         Apache License 2.0, unmodified; NOTICE holds the copyright line
netlify.toml              what the site's host publishes, with its security headers and cache rules
SECURITY.md               how to report a vulnerability privately
VISION.md CONTRIBUTING.md  contribution policy; DCO sign-off, no CLA
```

## Checks

`make check` runs, in order: the Agent Skills validator, the unit tests,
`selfcheck.py`, then `make site-check`, which fails when `site/` is not what
`scripts/build_site.py` writes from the README and the brand files (`make site`
rebuilds it). Python 3.10 or newer, standard library only. `selfcheck.py`
prints one line per problem to stderr and exits 1 on any; each check below has
tests that plant the problem in a temporary copy of the tree and expect the
failure (`tests/test_selfcheck.py`).

The unit tests run through `tests/run_suite.py`. A test that skips because a tool
it needs is not on PATH (ruff, ast-grep, eslint, vulture, knip or node; the catalog fixtures are
the main case) is a check that never ran, so the run ends with an `INCOMPLETE`
line that counts those tests. A test says so through `tests/toolskip.py`, and
only such a skip is counted. By default that line is a warning and the exit
status stays 0, so a contributor without the tools can still run `make check`.
`make check REQUIRE_TOOLS=1` turns it into a failure (the runner exits 3, and
make reports its own failure status). It needs all six tools: ruff, ast-grep,
eslint and vulture are not enough, because the TypeScript fixtures of the knip
rules skip without knip, without vulture the Python dead-code tests skip and the Node check's tests skip without node. `scripts/record_testing.py` runs the unit tests through the
runner with that option wherever it records a pass, so a recorded pass is never
a pass with tools missing; a CI workflow should do the same and install all six.

The runner can split the suite over several processes: `python3 tests/run_suite.py --shards N`, or `SUITE_SHARDS=N` in the
environment (`make test` and `make check` pass it through; the flag wins over the variable), off by default. Each test module
runs in a child process of the same Python with its own temporary folder, removed afterwards, and at most N children run at
once. The summary is the serial one: the same `Ran N tests`, `OK` or `FAILED` line, the same `INCOMPLETE` line and the same
exit statuses. Each child must run as many tests as discovery found in its module, or the run is an error (exit status
2); the one exception is a module whose own `setUpClass` or `setUpModule` failed or skipped, whose tests a serial run does not count either. For each
failing module the sharded run prints the exact command that reruns it alone, serially. Nothing is rerun automatically: a
failure is a failure until it is reproduced or explained. With fewer than two modules to run side by side the runner does not
shard. `scripts/record_testing.py` records `shards` only when the output of the run says it really split into parallel shards,
with the number of shards that output states, and `docs/TESTING.md` then says the run was split into parallel shards.

| Check | Fails when |
|---|---|
| Name literal | the product name appears outside `NAME`, the rename table and the skill directory name. Two places of a repository that runs the skill on itself are skipped, because they are the user's own output: the top-level ledger directory (`.<name>/`) and the managed block (first begin marker through its end marker) in a top-level `AGENTS.md` or `CLAUDE.md`. A block that is not closed, a second block, and the name anywhere else still fail |
| File size | a code file has more than 1000 lines |
| No network | a script in the skill's `scripts/` folder (not the repository's own `scripts/`) imports a network module or imports dynamically |
| SKILL.md budget | `SKILL.md` has more than 150 lines or about 2000 tokens (estimated as characters divided by 4, rounded up) |
| Skill references | a file in the skill's `references/` folder is not named in `SKILL.md` as `references/<file>`, so the agent is never told it exists |
| Catalog completeness | a catalog entry has no source, or a source with no `ref`, a `kind` outside the short list, or a missing or malformed `verified_on` (see "Sources: kind and `verified_on`" below); each failure names the entry, the source and the field. An entry also fails when it lacks a source with an http(s) URL, an evidence grade E1 to E5, a check (`detection.method` and `detection.ref`, and the rule file for ast-grep or the script for `script`, which may import only the short list of standard modules in `CHECK_STDLIB`, the same on every Python version, with no sibling file and no call to `__import__`, `import_module`, `exec`, `eval` or `compile`; this is a lint of the obvious forms, not a sandbox), or a fixture directory with a non-empty `match` and a non-empty `nomatch` fixture; ids repeat across catalogs. A Node check (`.mjs`) may import only the built-in `node:` modules on `NODE_CHECK_MODULES` in `selfcheck.py`, no sibling file and no dynamic import, `require`, `eval`, `Function` or network API; the same lint of the obvious forms |
| Open-source files | `LICENSE` is missing, is not byte-identical to the Apache License 2.0 text (pinned sha256), does not begin with its header, lacks its appendix or contains the word placeholder; `VISION.md` or `CONTRIBUTING.md` is missing |
| Spot checks | a Python catalog entry is `enforced` and does not head a row of the results table in `docs/python-catalog-spotcheck.md` (prose naming it does not count), or that document is missing |
| No book text | see below |
| Prose hygiene | see below |

### No book text

Book material stays in the owner's private notes store, outside this
repository. The guard reads the prose and data files (`.md`, `.txt`, `.rst`,
`.yaml`, `.yml`, `.json`) under the skill directory, under `docs/` and in the
root `*.md` files. Code and `tests/` are not read, and neither are directories
named `notes` or `books`, which `.gitignore` also excludes. It fails on:

- a quoted span of more than 12 words (`QUOTE_MAX_WORDS`) in straight or curly
  double quotes, or block-quote lines that add up to more than 12 words. Single
  quotes are not measured. In YAML and JSON files each string value is measured
  on its own, so the quotes that delimit a value do not count.
- a page locator: a page abbreviation (the letter p, pp or pg, with a dot)
  followed by a number, or the word page or pages followed by a number.
- a file whose suffix is an e-book or document format (`.epub`, `.mobi`, `.azw`,
  `.azw3`, `.kfx`, `.djvu`, `.fb2`, `.pdf`, `.cbz`, `.cbr`) anywhere in the tree.

The guard does not fail on a short title-level or chapter-level mention of a
book. That is a limit of the guard, not a citation policy: a rule cites public
sources such as standards, tool documentation, papers and public talks, never a
book (`VISION.md`). To keep a longer passage of any source, paraphrase it.

### Prose hygiene

`SKILL.md` and `references/*.md` are checked outside fenced code blocks and
inline code. The two lists live in `selfcheck.py` as `FILLER_PHRASES` and
`PADDED_OPENERS`; a test fails if this section stops naming every entry.

- Filler phrases, matched anywhere on a word boundary, ignoring case: it is
  important to note, it's important to note, it is worth noting, it's worth
  noting, it should be noted, please note that, needless to say, in order to, at
  the end of the day, feel free to, a wide range of, delve, leverage, seamless,
  game-changer.
- Padded openers, matched where a sentence, line, list item or heading starts:
  certainly, sure, of course, absolutely, great question, I'd be happy to, I will
  now, let's, let us, in this section, in this document, this document, welcome
  to, first and foremost, it goes without saying, in conclusion, in summary, to
  summarize.

The validator is a stdlib port of the reference `skills-ref` rules, because the
reference tool needs third-party packages that this project does not install.

## The name

The product name is spelled in one place: `NAME` in `<skill>/scripts/_config.py`.
To rename, edit `NAME`, then run
`python3 <skill>/scripts/rename.py` (`--dry-run` says what would change and changes
nothing; `--help` prints the usage and renames nothing). It renames the skill directory and updates
the places listed in its `TARGETS` table: the `name` field and the slash command
in the description of `SKILL.md`. `selfcheck.py` fails if the name appears
anywhere else.

## Inventory

`python3 <skill>/scripts/inventory.py [repo] [--scope PATH] [--max-files N]`
prints one JSON object for a git repository: file classes, languages and line
counts for source files only, package roots, test commands, CI files,
instruction files, a hidden-Unicode scan of them and an advisory health report
on them (`instruction_health`, below). It never opens sensitive
files (env files, keys, credentials) or symlinks, and runs only `git ls-files`
and `git check-attr`.

- Classes, first match wins: sensitive, vendored, generated, fixture, test,
  skipped, source. Only source counts as rule evidence, except test files for a
  check aimed at tests.
- Package roots come from workspace declarations (npm and pnpm workspaces,
  uv, Cargo, `go.work`). An ecosystem with no declaration keeps every manifest.
- A Python package's test command is `python -m pytest -q` when its config
  (`pyproject.toml`, `pytest.ini`, `setup.cfg`, `tox.ini`), a `conftest.py` or an
  import says pytest, or when a test file imports no framework. When every test
  file imports `unittest` and nothing says pytest, it is `python -m unittest
  discover`: once for each folder that holds tests and is not inside a package
  (`-s <dir>`, because discover skips folders that are not packages and a start
  folder that is one breaks relative imports), joined with `&&`, and with `-p` when
  the files are named `*_test.py`, which discover does not look for by default.
  Test files under a package nested in this one belong to that package. Only the
  first 200 test files of a package are read for an import.
- The skill's own catalog fixtures must keep breaking their rules, so they are
  never the scanned repository's code. In any repository that carries a copy of
  the skill (a folder with `SKILL.md` and `scripts/inventory.py`, for example
  under `.claude/skills/`), inventory counts that copy's `assets/catalog/` as
  vendored, found by path and not by a `.gitattributes` line the repository may
  not have. This repository's `.gitattributes` says the same for git hosts.
- A repository with no manifest of any kind (no `pyproject.toml`, `package.json`,
  `Cargo.toml` or `go.mod`) still gets a Python package at its top when the top
  holds a `pytest.ini`, or a `setup.cfg` or `tox.ini` with a pytest section, or
  when any Python test file exists (a file named `test_*.py`, `*_test.py` or
  `conftest.py`, not one in a vendored, fixture or generated path). Its test
  command follows the rules above. A `setup.py`, `Pipfile`, requirements file,
  or a `setup.cfg` or `tox.ini` with no pytest section makes no package on its
  own. With a manifest of any ecosystem anywhere, a stray Python test script
  adds no package.
- `instruction_health` is a small health report on the repository's own
  instruction files: `AGENTS.md`, `CLAUDE.md` and the other instruction-file names
  inventory finds, except the files under `.claude/skills/` and `.agents/skills/`
  (their paths belong to the skill), the rules ledger, and any file that
  inventory classes as vendored, generated, fixture or test (they are not the
  repository's own; they are counted in `skipped_files`). It makes exactly four
  checks, reads nothing but those files and the repository's Makefile,
  `package.json` and justfile files, and fixes, rewrites, counts and scores
  nothing. It is a report for the user to read, not a lint: it never changes
  inventory's exit status, and the skill does not act on it. It has the keys
  `status` (`clean`, `findings` or `inconclusive`, as for the other scripts),
  `reasons`, `notes`, `files_checked`, `skipped_files` and `findings` (`total` and
  `items`, listed up to 50 like the other lists). Each finding has `file`, `line`, `check` and a short
  `reason`. The four checks:
  - `missing_path`: a path named in inline code or in a markdown link that does
    not exist in the working tree. A path in code must contain a `/`; a link may
    name a bare file. A trailing `:12` or `:12:3` is dropped, and a link's
    `#anchor` and `?query` too. The folder of the file is tried as well as the
    repository root.
  - `unknown_command`: a command in inline code or in a fenced shell block (no
    language, `sh`, `bash`, `shell`, `zsh`, `fish`, `console`, `terminal`, `text`
    or `txt`) whose runner is one of `make <target>`, `npm run <script>`, `pnpm run <script>`
    (both also as `run-script`) and `just <recipe>`, and whose target is not a target of any
    Makefile, a script of any `package.json`, or a recipe of any justfile in the
    repository. A command is read after `&&`, `;` and `|`, and after leading
    `NAME=value` words. Only manifests are looked up. Any other runner is never
    checked or flagged, and neither is `python -m <module>` (a module is never
    looked up, even one that does not exist), a bare `pnpm <name>` or any `yarn`
    command (with no script of that name they run a program from
    `node_modules/.bin`).
  - `copied_section`: a section copied word for word between the `CLAUDE.md` and
    `AGENTS.md` of one folder. A section is a heading and its body up to the next
    heading, and counts when the body has at least three non-blank lines. The
    comparison ignores blank lines and trailing spaces and nothing else, so a
    copy with one word changed is not reported. The finding names the other
    file and line (`other_file`, `other_line`).
  - `hidden_directive`: an HTML comment of 20 or more characters (trimmed), which
    a person reading the rendered file does not see and an agent does. It reads
    the raw text and does not use fence state: a comment is reported wherever it
    stands, so one shown inside a code block or inside inline code is reported
    too (the report errs toward flagging). Only a comment that is wholly an exact documented
    marker is exempt: the skill's own markers (the managed block's begin and end,
    a rule's begin and end with a short id, the demoted-rules marker),
    `markdownlint-disable`, `markdownlint-enable` and
    `markdownlint-disable-next-line` with at most six `MDnnn` ids,
    `prettier-ignore` with `-start` or `-end`, `cspell:` and one short argument,
    and `toc` or `/toc`. A comment that starts like one but says more is not
    exempt, and no exempt marker has a free-text slot (the skill's line marker,
    which carries a rule's text, is not exempt). The text of a hidden comment is
    not repeated in the output. Invisible and bidirectional-control characters are
    reported by `hidden_unicode` only, not here. **This is a simple heuristic. It
    cannot catch every deliberate way of hiding text (a directive split over
    several short comments, or hidden in markup), and a clean result is not a
    safety guarantee.**

  Text of the file shown in a `reason` (a path, a command, a command target, a
  section heading) is cut to 60 characters, with `...` marking the cut (at the
  start of a path, which keeps its end).

  It stays quiet about what it cannot judge: a line of more than 500 characters
  (a line inside a fenced block too), a path with a glob, a placeholder
  (`<name>`, `{name}`, `$VAR`, `path/to/file`, `your-...`), a URL, a home path or
  an absolute path outside the repository, a path under `node_modules`, `dist`,
  `build` or another folder a build or install makes, a sensitive path, a branch
  prefix such as `feat/`, a git ref such as `origin/main` (first part `origin`, `upstream`,
  `refs` or `remotes`), a MIME type such as `application/json` (first part `application`, `text`,
  `image`, `audio`, `video`, `font` or `multipart`); any line, and any fenced block, that says "example",
  "sample", "e.g." or "for instance"; a Makefile that includes another or names a target with a
  variable; a justfile that imports or mods another; a Makefile or justfile with a line of more
  than 500 characters, a manifest with more than 20000 target names or a Makefile
  with more than 1000 `%` rules (that runner is left unjudged, never reported
  clean); and a runner with no manifest of its kind in the repository. `status` is `inconclusive`, with a reason, when an
  instruction file cannot be read (missing, a link, not a regular file, over 2 MiB
  or not UTF-8; a link is never opened or followed) or a `package.json` that a command needs cannot be parsed; the
  findings of the files that were read are still listed. The one exception is a
  link (such as `CLAUDE.md` pointing to `AGENTS.md`) whose target is another
  instruction file that was read and checked: it is skipped, and `notes` names
  the link (`file`) and its `target`. A link to anything else, a broken link, a
  link out of the repository, an absolute link, or a link to a link still makes
  the report `inconclusive`. The link text is resolved without opening anything.
  **The report is advisory and can flag something that is fine**: a path that is
  created when the project is built, a make target defined by a tool, a command
  that works through a wrapper, a word pair such as `read/write` the file means
  as prose, or a repository slug such as `owner/repo`. Read each finding at its line before acting on it; nothing is edited because of a finding.
- Above `--max-files` unclassified files it reads nothing and reports
  `"plan": "scope"`; rerun with `--scope` on one package. `--max-files` takes a
  positive whole number.
  `--scope` names a directory or one file, in any spelling (`./src`, `src/./`,
  `src/../tests`); `.` is the whole repository. It must exist inside the
  repository; a missing or outside path exits 2 with a message, as for
  `detect.py`, not an empty inventory.

## Detect

`python3 <skill>/scripts/detect.py [repo] --checks FILE... [--scope PATH] [--skip-tool TOOL] [--timeout S]`
runs the checks in the given files with the analysis tools that are already
installed and prints one JSON object: the run's `status` and `reasons`, per-tool
status, then the checks ranked by severity, hit count and whether a
counter-example exists, then the skipped checks with the reason. It exits 0 clean,
1 findings or 2 inconclusive (see the change at the top of this page).

- `status` is `inconclusive` when the run could not honestly say clean, and
  `reasons` lists each cause as `{kind, tool, checks, message}`, with `count` for
  files: `tool-missing` (a tool, or the eslint config it needs, is not there),
  `tool-too-old` (the installed ruff does not know a selector), `tool-failed` (a
  tool exited with an error or printed no report), `rule-failed` (a rule did not
  compile or run, a script's report was not one, or a script was refused),
  `timeout`, `unparsed` (files no check of that tool read), `unchecked` (paths a
  script check could not check) and `skipped-by-request` (`--skip-tool`). Without a
  reason it is `findings` when some check has a hit, else `clean`. A check that did not
  run is not in `checks` at all: it has no zero count that could be read as clean, and
  it is in `skipped` with its reason. Inconclusive wins the exit status over findings,
  and the findings of the checks that did run are still listed.

- A checks file is a YAML-subset sequence of `id`, `severity` and
  `detection: {method, ref, counter}` (or a mapping whose `entries` is that sequence, which is how `python.yaml` is written); `method` is `ruff`, `eslint`,
  `ast-grep`, `script`, `vulture` or `knip`; a `script` whose `ref` ends in `.mjs` is a Node check. Other keys are ignored except the catalog's `scope` (`paths`,
  `exclude`, `languages`), which is applied, so catalog entries can be passed as
  they are. The docstring in `detect.py` has the `ref` formats and the glob
  language of `scope`.
- A file ruff or eslint cannot parse, or ruff cannot read (not UTF-8, no
  permission, a link to nothing), is checked by no rule of that tool, so it is
  not a clean result. detect lists such files in `unparsed` (tool, file, first
  line, message; ruff's reason for a file it could not read; source, test and
  unreadable files), counts the others by class in `unparsed_excluded`, and
  gives `unparsed_total` and `unparsed_by_tool`. The list holds 20 files;
  `--all-unparsed` prints them all. Stderr names the first few, with names
  escaped, so a file name cannot add a line there. ast-grep recovers from
  syntax errors and reports none. A ruff selector the installed ruff does not
  know (a rule added in a later release) fails ruff's whole run; detect then runs
  each ruff check alone, skips only the one whose selector fails, and reports ruff
  as `partial`. A timeout is not retried.
- knip finds TypeScript and JavaScript files, exports and dependencies that
  nothing reaches. detect runs it as a separate process, read-only (no fix, no
  cache), once per run, with the union of the issue types its checks name; each
  check keeps its own types. Three catalog rules use it: ts-dead-001 (exports nothing
  imports), ts-dead-003 (files nothing imports) and ts-dep-001 (imports of packages
  the manifest does not list, and of files that do not exist). A site is the file and
  line knip prints; knip prints no line for an unused file, so that site is line 1.
  knip decides what is used from the entry files it can infer, so a repository whose
  entries it cannot see gets false findings (the rules' `drop_when` lines say so), and
  `--scope` narrows what is reported, not what knip reads. knip may load the
  repository's own configuration and plugins, which is repository code, and detect
  takes the repository's own `node_modules/.bin/knip` before the one on PATH, as it does
  for eslint, so knip runs behind the same consent: the one question the workflow asks
  before eslint (which also covers a Node check; see the eslint paragraph below).
  `--skip-tool knip` runs no knip and reports its checks as skipped at the user's
  request. A repository with no `package.json` at its root, knip missing from PATH,
  an error exit (knip exits 2 on a configuration it cannot load) and a report detect
  cannot read are each inconclusive with the reason, never clean. None of the rules
  has an automatic fix, and `fixplan.py` refuses them. The adapter is mutation-tested in
  `tests/test_knip_mutants.py`.
- vulture finds Python code that nothing uses: unreachable code, unused function
  arguments, and unused functions, classes and methods. detect runs it as a separate
  process, read-only (it parses files and never runs them, so it needs no consent),
  once per run, with every tracked Python file named on its command line, because
  what is unused depends on what the other files call, so `--scope` narrows what is
  reported and not what vulture reads. Two catalog rules share the run. A vulture
  check's `ref` is `min-confidence=N` plus optional `kind=` items. py-dead-003 keeps
  findings vulture marks 100% (unreachable code and unused arguments), and
  py-dead-004 keeps only unused functions, classes and methods, which vulture marks
  60%. The run uses the lowest floor any check asks for and each check keeps its own,
  so an unused import (90%) or an unused local (60%) is listed by neither. A site
  is the file and line vulture prints. vulture's own documentation calls its
  confidence values very rough, and a function that is called by a name held in a
  variable, by a framework or by a decorator is reported as unused, so py-dead-004
  is `advisory` with the lowest grade, E5, and its card says plainly that the user
  must check each finding before removing anything. (A call such as
  `getattr(obj, "name")` with a literal name is followed by vulture and not
  reported; a name in a variable is not followed.) Nothing here removes code: neither
  rule has an automatic fix. A file vulture cannot parse is listed in `unparsed`.
  vulture missing from PATH is `tool-missing`, an error exit or output detect cannot read is `tool-failed`, and a run with more
  Python files than fit in one command is `tool-failed` too; none of them is clean. The repository's own
  `[tool.vulture]` settings (`ignore_names`, `ignore_decorators`, `exclude`) apply; the
  confidence floor on the command line wins over the file's. `--skip-tool vulture`
  skips it. `fixplan.py` refuses both rules, since neither has a fix. The adapter is
  mutation-tested in `tests/test_vulture_mutants.py`.
- It never installs anything and never uses the network. A tool that is not
  found, or an eslint with no config at the repository root, skips its checks
  and says so on stderr and in the output, and the run is inconclusive; the note for a
  missing ruff, ast-grep, eslint, vulture or knip also names the command that installs it. Tools run with the repository's own
  config, with fixing and caching off. Running eslint loads the repository's
  eslint config, which is repository code, so the caller asks for consent first;
  on a no it passes `--skip-tool eslint`, which runs no eslint at all and reports
  its checks as skipped at the user's request. That one question also covers knip
  and a Node check (below): on a no the caller passes `--skip-tool eslint`,
  `--skip-tool knip` and `--skip-tool node`. `--scope` must name a path that
  exists in the repository (`.` is the whole repository), and a mistyped one is an
  error, not a clean run. `--timeout` takes a positive whole number of seconds.
- An eslint check's own rules are passed to eslint explicitly, so a rule the
  config leaves off or never mentions still runs. A repository's explicit `off`,
  including a per-directory `files` override, is overridden on purpose:
  detection counts sites as evidence for the user to judge, and a deliberate
  deviation is something the user records in the ledger, not something detection
  hides. If the loaded config cannot resolve one of those rules (a plugin rule
  without its plugin), eslint fails the whole run, so every eslint check in that
  run is skipped with eslint's message, not only the check that names the rule.
- An ast-grep rule in TypeScript, Tsx or JavaScript runs once per ast-grep
  language of the catalog languages in the entry's `scope.languages`, so `.tsx`,
  `.jsx`, `.mjs` and `.cjs` files are scanned too. A run for a language other than
  the rule's own that ast-grep cannot compile the rule in (the angle-bracket
  assertion of TypeScript is not valid Tsx) is skipped when none of the entry's
  `scope.paths` can reach that language's files; any other failure skips the check.
- `diagnostics` is what a direct tool run reports for the check's rules (for
  ast-grep, one direct run per language above). `out_of_scope` is the part of it
  in files the entry's `scope.paths` and `scope.exclude` rule out. `excluded` is
  the in-scope part in files that are not source (tests, fixtures, generated,
  vendored, untracked). `hits` is the number of distinct file:line sites among
  the rest, so a line flagged twice counts once. A check whose `scope.paths` all
  name test files (`targets_tests`) counts test files as source.
- A `script` check is a project-written Python script (a `.py` ref), standard library only. detect
  runs it as `python -I -B SCRIPT --json PATH` and reads its findings, then scopes,
  classes and ranks them like any tool's. A script inside the scanned repository,
  or inside the git repository that holds the scan root, is never run, and its
  check is reported as skipped with that reason, unless the script is inside the
  skill's own folder. `--skip-tool script` skips the Python checks only. The
  result adds `unchecked`, the count of files and folders the script could not check
  (not valid Python 3, unreadable, not a regular file, over 2,000,000 bytes, nested too deeply),
  limited like `hits` to paths in the entry's scope that count as source. The
  ledger guide says how an owner adds one.
- A Node check is a `script` check whose `ref` ends in `.mjs`: one single-file ES module that uses
  only Node's built-in modules, written for TypeScript and JavaScript, which the standard library
  cannot parse. It follows the contract of a Python check (`[--json] [--exclude GLOB] [PATH ...]`,
  the same report, exit 0 clean, 1 findings, 2 inconclusive) and is stored beside its fixtures like
  one. detect runs it as a separate process, `node --permission --allow-fs-read=<scan root>
  --allow-fs-read=<script> SCRIPT --json PATH`, with the repository as the working directory, the same
  timeout and no `NODE_*` environment variable, and scopes, classes and ranks its findings like any
  tool's; the check's `tool` in the result is `node`, and `unchecked` counts as for a Python check.
  The permission flag is what keeps the script read-only: Node refuses every write, every child
  process and every worker, and Node 25 and newer refuse the network under the same flag. On an
  older Node (22 to 24) the network is not refused by the runtime; the script is trusted code that
  `selfcheck.py` lints (built-in `node:` modules on a short list only, no sibling file, no dynamic
  import, `require`, `eval`, `Function` or network API), which is a lint and not a sandbox. A node
  with no `--permission` flag (older than 22.13) is `tool-missing` with that reason, and no check
  runs without the flag. Running the script is running code, so it sits behind the same consent as
  eslint and knip, with no second question: on a no the caller passes `--skip-tool node`, which
  starts no node process and reports its checks as skipped at the user's request. No consent,
  `node` missing from PATH, a crash, a timeout, a report that is not JSON or not a report, and a
  script inside the scanned repository (refused as for a Python check) are each `inconclusive`
  with a reason and exit 2, never clean. `--skip-tool script` skips the Python checks only. It is
  report-only: the check has no fix, `fixplan.py` refuses its rule, and `export.py` refuses to
  export it as an enforced rule, since no check command runs it. The one shipped Node check is
  ts-merge-001, in `assets/catalog/typescript/ts-merge-001/`.
- The counter-example is the first source match of the optional `counter`
  ast-grep rule: a place where the repository already does it right.
- `sites` is the list of candidates the detector leaves for the model to judge: only
  in-scope source sites (at most three), never a site it settled, which is only counted
  in `out_of_scope` and `excluded`. When the checks file gives a check `keep_when` or
  `drop_when`, each ran check carries the lists it has beside its sites, so the lists the
  card shows are the ones the sites are judged against.

## Redundancy screen

`python3 <skill>/scripts/redundancy.py [repo] --checks FILE... [--rule ID ...] [--timeout S]` says, for a catalog
rule that a ruff rule backs, whether the repository's own tool setup already enforces it. Always-on instruction text costs tokens in every session. One preprint (https://arxiv.org/abs/2602.11988) reports that
context files, generated or written by developers, do not generally improve task success and raise inference cost by
over 20 percent on average. This screen does not claim that a redundant line does harm, or any measured effect: it tells
the user plainly that the repository already enforces a rule, so the user can keep the export small if they choose.
Nothing is blocked and nothing is dropped.

For each rule it reports one outcome, with the file and line each fact came from:

| Outcome | Means |
|---|---|
| `enforced-and-run` | the repository's own ruff configuration selects every code of the rule, and a CI workflow, a Makefile recipe, a pre-commit hook, a tox command or a nox session names a `ruff check` (the value is kept for a stable schema; its meaning is "named", not "enforced in CI") |
| `enforced-by-config` | the configuration selects it and no such automation was found |
| `not-enforced` | the configuration does not select it |
| `unknown` | the screen cannot say; it never guesses (reasons below) |
| `not-covered` | an ast-grep, eslint, knip, vulture or script check backs the rule: `not covered by this screen` |

The output is one JSON object with a stable `status` (`clean`, `findings`, `inconclusive`), `reasons`, `ruff`
(`status`, `version`, `config_file`), `automation` (`files_read`, `runs`, `altered`), `counts` for each outcome and
`rules`, one entry per rule: `id`, `tool`, `refs`, `outcome`, `codes` (per code: `enabled`, `selected_by_config`,
`enabled_by_ruff_default`), `config` (`file`, `line`, `selector`), `automation` (each `file`, `line`, `kind`,
`command`), `exceptions`, `card_line` and `note`. Exit 0 means no rule is enforced and none is unknown; 1 means some rule
is already enforced (`findings`); 2 means some ruff rule is `unknown`, a usage error or a crash (`inconclusive`), as
for `detect.py`. A run that is inconclusive still lists every outcome it has.

- ruff decides, and nothing here merges configuration. The enabled codes, the configuration file used and the per-file
  ignores come from `ruff check --show-settings` run in the repository (its own configuration) and from
  `ruff check --isolated --show-settings` (ruff's built-in selection, every configuration file ignored). A selector
  that is not one code is expanded by ruff the same way. The configuration files are read only to find the line a
  selector or an ignore stands on, so the answer can be traced; a line that cannot be found never changes the answer.
- A rule is selected by the repository's configuration when ruff enables it and a configuration file inside the
  repository names it (a `select` or `extend-select` entry that covers the code, in the file ruff used or one it
  `extend`s), or ruff would not enable it by default. A user-level configuration outside the repository is not the
  repository's own. ruff's built-in default selection is not the repository's configuration either: with no
  configuration that names the rule the outcome is `not-enforced`, and `enabled_by_ruff_default` says when ruff would
  enable the rule anyway. A rule with several codes is enforced only when every code is selected.
- The automation files read are `.github/workflows/*.yml` and `*.yaml` (the value of a `run:` key, and
  `astral-sh/ruff-action` unless its `args` do not check), `.gitlab-ci.yml`, a root `Makefile`, `makefile` or
  `GNUmakefile` (recipe lines), `.pre-commit-config.yaml` or `.yml` (hook `ruff` or `ruff-check`, and `entry:`
  commands), `tox.ini` (`commands`) and `noxfile.py`. A step that only names `ruff check`, a comment, an `echo`,
  `ruff format` and `ruff checker` are not a run. They are read through the same safe reader as inventory, so a link, a
  folder or an oversized file is `unreadable`, never clean.
- `unknown` reasons, each `{kind, tool, checks, message}`: `tool-missing` (ruff is not on PATH), `tool-failed` (ruff
  exited with an error or printed settings that cannot be read),
  `timeout`, `config-unreadable` (ruff could not read the configuration; its message is kept), `no-files` (the
  repository has no Python file for ruff to read: there is nothing to screen, the rule is unknown, and the export
  prints no redundancy line for it), `nested-config` (a ruff
  configuration in a subfolder applies to the files under it, and is not resolved), `per-file-ignored` (a per-file
  ignore names the rule for something other than test, fixture, generated or vendored files, or a negated pattern; the
  screen does not work out which files that covers; an ignore of test files only is listed in `exceptions` and the
  rule stays enforced for source), `automation-unreadable` and `automation-overridden` (the automation runs
  `ruff check` with an option outside a short list of harmless ones (`--no-cache`, `--output-format`, `--fix`,
  `--unsafe-fixes`, `--show-fixes`, `--exit-non-zero-on-fix`, `--quiet`, `--verbose`, `--preview`, `--force-exclude`,
  `-q`, `-v`), such as `--select`, `--ignore`, `--config`, `--exit-zero`, `-e` or `--exclude`, or in a way that hides
  its exit status (`|| true`, `|| echo failed`, `; true`, a pipe, a leading `-`); this holds also for a pre-commit
  hook's `args:` and a continued line; one plain run beside such a command is still a run).
- It starts ruff, with caching off and nothing written, and git to list the tracked files; no eslint configuration is loaded and no repository
  code runs. It makes no network call and uses no model. It does not say which files ruff reads (`exclude`,
  `.gitignore`), a `# ruff: noqa` comment, or whether the automation succeeds. Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background jobs) are not read, so the outcome means 'named', not 'enforced in CI'. A pre-commit hook's `args:` written as a flow list across several lines, as a block scalar (`args: >-`) or split by a comment line is not read either, so such a hook is still reported as naming a ruff check.
  The `note` of an `enforced-and-run` rule carries this sentence.
- The card line (`card_line`, for `enforced-and-run` and `enforced-by-config`) is built by the script, so the wording
  is fixed and claims no harm and no measured effect. `proposal-card.md` shows where it goes. The export prints one
  `note: redundancy: <id>: ...` line on stderr for each exported rule that is `enforced-and-run` and still exports it as
  before (see [Export](#export)); a screen that cannot run prints one `note: redundancy screen did not run` line.

## Conventions

`python3 <skill>/scripts/conventions.py [repo] [--scope PATH] [--detect FILE] [--ledger FILE] [--practices FILE...] [--emit-rule ID]`
measures practices the repository already follows and prints one JSON object
for a repo-convention card: for each practice, the sites that follow it and the
sites that break it, sample sites as `file:line`, how many distinct authors add
lines in that way, the share of added sites that follow it in the newer half of
the commits scanned against the older half, and the hits of related checks from
a detect result. It is read-only, standard library only and makes no network call:
it starts git with the settings of `scripts/_safegit.py`, so no program named in the
repository's own config runs, and a partial clone (whose older patches would have to
be fetched) is not read for history.

- The first set: how Python and JavaScript or TypeScript test files are named,
  where Python tests live, relative against absolute `from` imports, function name
  case, the name of a caught exception, import quotes, source file name case.
  They are data (`assets/conventions.yaml`, checked by
  `assets/conventions.schema.json`); `--practices` adds more.
- It says `consistent`, `split` or too few sites or files, never "good". A
  practice is proposed only when it is consistent (at least 80% of at least 10
  sites, in at least 3 files, and the followers are in at least 80% of the files
  that show it), the history read holds at least 10 commits, at least two authors
  each added 3 or more following sites, at least 5 commits by those authors added
  a following site, and its share is not falling; otherwise the output says why
  it is not. An author is credited only for files that are still in the tree and
  that the scan of the tree counted: not for vendored, generated or deleted files,
  and not for a file it could not read or left out of the sample. Such a rule is graded RC, labelled "consistent in this repo": a grade that shows consistency in one repository and never that the practice is good. Each practice also carries a `corroboration` of `strong`, `thin` or `none` (see the reference).
- The scan is bounded: 20000 files (above that an even sample), 1000 commits
  without merges, 64 MiB of patch text and 120 seconds for history, each cap
  printed and settable. Only files in the languages the practices read are asked
  of git, and not those in sensitive, vendored, generated or fixture directories
  or with a generated name (a minified file, a protobuf output, `*.generated.*`).
  A file that is marked vendored by `.gitattributes` or generated by its first
  lines is never opened and earns no credit, but its patch can still pass through. Files it cannot read
  (symlinks, binary files, files over 2 MiB, missing or unreadable files) are
  counted by reason, and untracked files are counted aside. Without git, with no
  commits or in a partial clone, author spread and trend are `null`; a shallow
  clone's boundary commits are left out.
- `--emit-rule ID` prints the rule file for a proposed practice, for
  `ledger.py set --rule`. `<skill>/references/repo-conventions.md` has the card,
  the fields, and what the statistics cannot show.

## The rules ledger

The user's decisions live in `rules.yaml` inside the ledger directory
(`LEDGER_DIR` in `_config.py`). `scripts/ledger.py` is the only reader and writer:

```
ledger.py [--file PATH] validate
ledger.py [--file PATH] get [ID [FIELD]]
ledger.py [--file PATH] set ID STATUS [--note TEXT] [--revisit-after DATE] [--deviation REASON] [--date DATE] [--rule FILE | --from-catalog FILE [--tier TIER] [--baseline HITS]]
ledger.py [--file PATH] migrate [--dry-run]
ledger.py [--file PATH] waive ID --owner OWNER --reason REASON --expiry DATE [--note TEXT] [--date DATE] [--from-catalog FILE [--tier TIER] [--baseline HITS]] [--repo DIR] [--user-packs DIR]
```

`set` replaces a rule's status and decision, and writes `decision.evidence`: the
`ref` and `verified_on` of each source the rule holds at that moment, in order,
so the decision says which evidence it relied on. It is the ledger copy's
sources, not a newer catalog's. A source with no `verified_on` (a rule copied
before the field existed, or a repository's own practice) is left out, and a rule
with none records no `evidence`. A rule not yet in the ledger is
added from `--rule FILE`, or from a catalog entry with `--from-catalog FILE`
(the entry as it is, the accepted `--tier`, and `--baseline` written as `baseline` and
`last_count`; an ast-grep entry accepted as enforced still needs a rule file). When the answer changes the rule's status, or adds or
drops a deviation, it also logs a history entry; counts are below. Every write is validated
first, replaces the file atomically and leaves canonical text: rules sorted by
id, keys sorted, so a second write is byte-identical. `set`, `waive` and a real
`migrate` hold an exclusive lock on `<ledger>.lock` beside the ledger while they
read and write it, so commands that run at once keep each other's decisions; one
that waits 30 seconds is refused and writes nothing. A rule file with `history` or
`decision` is refused, `--baseline` is a whole number from 0 to 1000000000, and a rule
file or catalog that cannot be read is named as that, not as the ledger.

**Decision counts.** Each rule carries `counts` of accepted, skipped and
deferred decisions made in this repository, plus a `deviations` tally. They sit
in the user's own ledger, hold only whole numbers, and are written by `set`
with no network call and no telemetry. A decision is counted once, when it
enters a status from another one. Answering the same status again replaces the
decision and counts nothing, and so does adding or dropping a deviation's reason
on a rule that is already skipped (the first reason on a skipped decision adds
one to `deviations` only); a move to `proposed` or `retired` is not counted. `validate` refuses
counts that are negative, above 1000000, not whole numbers, below what the rule's
`history` shows, or missing on a decided rule.

**Deliberate deviation.** A user who keeps a repository convention over a
catalog rule records `set ID skipped --deviation "<reason>"`. A deviation is a
skipped rule whose `decision.deviation.reason` says why, so it is never
proposed again and never exported, and the ledger and `get` show it as a
deviation and not a plain skip. `set` refuses a blank reason and refuses
`--deviation` with any status but `skipped`. The ledger guide explains why it is
a field and not a status.

The ledger format is `rules@5`. `migrate` upgrades an older ledger in place,
prints "changed ..." for each change and the note as it stands ("added ...") for each addition, then a last line "migrated: <steps>", and prints
"already at <format>; nothing to do" at the current format; `--dry-run` prints the diff, then each change as
"would change ..." (or "would add ...") and a last line "would migrate: <steps>", and writes nothing. A step that changes
nothing but the format line, as `rules@4` to `rules@5` does, prints the diff and the last line only. A newer
format is refused, and so is a number written with a leading zero (`rules@01`); `validate` says a newer one is newer than this tool's. From `rules@4` it changes nothing but the format line: `rules@5` added a source's `verified_on` and `caveat`, the source kind `talk` and `decision.evidence` (see `set` above), and no date or evidence is invented for a rule or a decision recorded before them. From `rules@3` it regrades a rule that rests only on the
repository's own practice from E5 (or any E grade) to `RC`, and changes no other
rule. From `rules@2` it adds `counts` to every rule, derived from
the rule's history and current status, and renames the waiver key `who` to
`owner`, keeping `reason` and `expiry`. From `rules@1` it changes a source of
kind `book` to kind `doc` with its `ref`,
`url` and `note` kept and no address invented, and that rule's `history` gets a
note that the source was a book citation to replace with a public source.

**Why a YAML subset.** The standard library cannot parse YAML, the design wants
a file that is reviewed in git, and JSON is poor to review and edit by hand.
`scripts/miniyaml.py` therefore reads and writes the block-style subset
documented in its docstring and rejects everything else with a line number, so
anything it accepts means the same thing to a real YAML tool. It has no
comments (a rewrite would lose them), no flow collections with content, no
floats and no multi-line scalars. The catalog data files can use the same
module.

**Validation.** `assets/rules.schema.json` is a JSON Schema for the field
structure, checked by `scripts/schemalite.py`, which implements only the
keywords the schema uses and fails on any other. The rules that span fields
(a model-judged rule can only be advisory, a retired rule needs history, a
deferred rule needs a revisit date, ids are unique, `superseded_by` names a
real rule, a deviation belongs to a skipped rule, counts match the history, an
instruction shows as one line: no control character, line or paragraph separator
or bidi control, and not blank) are in `ledger.py`. A ledger with a number of too
many digits or nested too deeply to read is refused with a message, not a traceback. `packs` (the names of the org packs seen) and `waiver` (`owner`,
`reason`, `expiry`) are written by `ledger.py set` and `waive`; see Org packs.

## Export

`python3 <skill>/scripts/export.py [--repo DIR] [--file LEDGER] [--include-model-judged ID ...] [--write [--with-claude-md]]`
writes the accepted rules of the ledger into one managed block of the repo's
`AGENTS.md`, between the begin and end markers derived from the name constant.
The default is a dry run: it prints a unified diff and changes nothing. When
`AGENTS.md` already holds what the export writes, the diff is empty and stderr
says `up to date`.
`--write` applies the `AGENTS.md` change; the one-line `@AGENTS.md` import for
`CLAUDE.md` is shown in the diff but written only with `--with-claude-md` as
well. With nothing to export no import is proposed, so `CLAUDE.md` never imports
a file this run did not write. Each file is written through a new scratch file
in its own directory (never a fixed `.tmp` name, which could be one of the
user's files), and an existing file keeps its mode. Claude Code reads `CLAUDE.md`, not `AGENTS.md`, so
that one-line `@AGENTS.md` import is what makes it load the exported block.

- Enforced rules share one line that runs `export.check_command`; each
  instructed rule is one line with its id; advisory, proposed, skipped,
  deferred and retired rules are not exported. The one exception is an accepted
  model-judged rule whose id the user gives with `--include-model-judged`: it is
  one line marked `[unchecked: model-judged, no tool verifies it]`, never exported
  without that flag, and refused when it would pass `budget.instructed_max` or
  about 2000 tokens (characters / 4) in the block, so no tool-checked rule is
  dropped for it. The flag is not remembered; give it on each export.
- Refused, with nothing written: more accepted instructed rules than
  `budget.instructed_max`; an enforced rule with no `export.check_command`; an
  instruction that names a file or directory that does not exist (only
  backticked, space-free, glob-free tokens that contain a `/` or end in a file
  suffix are read as paths); markers in `AGENTS.md` that are not exactly one
  begin followed by one end.
- Text outside the markers is never touched, including line endings. With no
  markers yet, the block is appended. A second export prints no diff. A
  warning is printed when `AGENTS.md` would pass 200 lines.
- For each exported rule that a ruff rule backs, the export asks the
  [redundancy screen](#redundancy-screen) whether the repository's own ruff
  configuration selects it and its own automation names a `ruff check`. A rule that is
  both gets one `note: redundancy: <id>: ...` line on standard error after the diff
  and is exported as before: nothing is blocked or dropped, and the user may still
  write it. A screen that cannot run prints one `note: redundancy screen did not
  run` line and changes nothing. The note claims no harm and no measured effect.

## Decision counts file

`python3 <skill>/scripts/export_counts.py [--repo DIR] [--file LEDGER] [--out PATH] [--overwrite] [--date YYYY-MM-DD] [--write]`
turns the counts the ledger keeps into a small JSON file the user can read and
share by hand. The default prints the file and writes nothing; `--write` puts it
at `--out` (default `counts.json` in the repository's ledger folder,
`<repo>/.<name>/`) and says where. The
script makes no network call and nothing sends the file.

It writes only inside the repository: a path outside it, a symlink or a path
below one, a folder, the ledger, `AGENTS.md`, `CLAUDE.md`, anything under `.git`
and a file of the skill are refused, and a file that exists is kept unless
`--overwrite` is given, and even then only a counts file this command wrote is
replaced. The write goes through a temporary file and a rename, and a refusal
changes nothing.

It holds the format number, a short digest of the built-in catalog's rule ids
and versions (the catalog has no version number of its own; `unknown` if a
catalog file cannot be read or there is none, and the export still succeeds), the ledger format
number, the day, and per catalog rule id the accepted, skipped, deferred and
deviation counts. It is built from that list of fields only, so no code, path,
repository or branch name, author, note, deviation reason, title or waiver
owner reaches it. A rule id that is not in the built-in catalog is never
named: one `other_rules` entry adds up the number of such rules and their
counts. An empty ledger gives a valid file with no rows. `references/export.md`
has the table of fields. The tests plant hostile names in a real repository and
ledger and search the written file, a file written with `--out` and everything the
command prints (standard output and standard error) for each one. The one
exception is the path the command prints when it writes: it can hold the user's
folder and repository names, and it is terminal output, not part of the file.

## Demote a rule

`python3 <skill>/scripts/demote.py candidates|move|promote ...` moves a rule out
of the always-on `AGENTS.md` block and into a skill that agents load on demand,
and back. `candidates` reads and writes nothing. `move ID` and `promote ID` are
dry runs until `--write`, and the skill runs them only after the user's explicit
yes for that one rule.

- Offer trigger, a provisional owner-delegated default the owner may change
  (`DEMOTE_TRIGGER` in `scripts/demote.py`, the only place the numbers are
  written): the rule was accepted (and exported), then skipped or deviated at
  least 3 times over at least 2 distinct calendar days in its own history, with
  no acceptance after the first of them, and a status now of skipped or
  deferred (a retired rule is never offered or moved). The evidence is the
  ledger history alone, so the offer holds after `export.py --write` has dropped
  the rule's line from the block. Deferred decisions, a waiver, another rule's
  counts and a bare count do not count.
- `move` removes that one line from the managed block when the block still has
  it (nothing outside the markers changes; when the line is already gone,
  `AGENTS.md` is not written and need not exist), writes the rule's text,
  source and rationale into
  `.claude/skills/demoted-rules/SKILL.md` (`--skills-dir` picks another folder
  inside the repository), records `status: demoted` in the ledger without
  counting a decision, and prints the one command that undoes it.
- `promote` puts the line back byte for byte (only if the move took one out),
  removes the section and records the rule as accepted. A demoted rule is not
  proposed or exported again until then. An enforced rule has no line of its own, so a demote never changes what
  is tool-checked.
- It refuses, and changes nothing, on a damaged block (markers that are not one
  begin before one end), a symlink or non-UTF-8 `AGENTS.md`, a read-only one
  when a line has to be removed, a skill file it did not create, a path leaving
  the repository, or a file edited while it ran.
  The tests run the command line against byte-for-byte oracles and plant
  mutants; see `<skill>/references/demote.md`.

## Batched fixes: the plan, and applying it

`python3 <skill>/scripts/fixplan.py <repo> --rule ID --checks FILE... --json PLAN.json [--scope PATH] [--max-sites N] [--max-lines N] [--allow-dirty] [--allow-unrecorded] [--allow-repo-code] [--timeout SECONDS]`

Read-only. For one accepted rule it runs the rule's own tool with fixing off and
prints a plan, and writes the same plan as JSON outside the repository: which
sites the tool marks safe to fix (ruff's own label; an eslint rule on a short list or
marked `detection.fix: safe` in the catalog; an ast-grep rewrite the catalog marks
safe; anything the tool cannot label counts as unsafe, and so does a fix that only inserts
text; ruff's label is read on ruff's own defaults, never on the repository's settings alone), a risk score for each
site, batches ordered so the first holds the riskiest site, capped at 20 sites or 200
changed lines by default, sites in untested code listed one at a time and never
batched (a site counts as tested only when the one test command would run its test),
and the exact checks the apply step will run. It refuses a dirty working tree, a rule
the ledger does not hold as accepted (a ledger that is a symlink, a pipe or an
oversize file is refused unread), and a repository whose git config names a filter
program other than git-lfs's own commands. It runs no program of the repository: a
tool found through a PATH entry inside the repository is refused, and eslint, which
loads the repository's config, runs only after the user agrees.

`python3 <skill>/scripts/fixapply.py apply PLAN.json --yes-apply --run-tests [--site FILE:LINE ...] [--test-timeout SECONDS] [--tool-timeout SECONDS] [--allow-repo-code] [--no-ledger]`
`python3 <skill>/scripts/fixapply.py undo PLAN_HASH --repo DIR [--dry-run] [--ledger-note]`

The only script that edits the user's code. It applies a plan batch by batch, riskiest
first: the tool's own safe fix on the batch's files only (`ruff check --isolated
--no-unsafe-fixes`), a check on the real diff that every changed line lies inside a
reported site and that nothing else changed (no other file, mode, symlink, added or
deleted file, and the size cap again), the repository's own test command before and
after, and one commit per batch with a plain message and no hook run. A failed check
puts back the batch's files and verifies it did, except a file with a line somebody else changed outside the
batch's sites while the command ran: that one is left exactly as it is, named, and the run ends with exit 5
and no claim of a verified restoration. A red or hung test run stops the run the same way.
Sites in untested code are applied one per call with `--site`, one file per call. It refuses,
before it writes anything, a dirty tree or an untracked file, a detached HEAD, a half-done
merge or rebase, a stale plan, a test command other than the one the plan recorded, a
baseline test run that is already red, a plan with nothing batchable, a repository with
a filter or merge driver in its config, a file that is a submodule, a symlink or an LFS
file, a missing committer identity, a second run on the same repository, and any run
without both `--yes-apply` and `--run-tests`: running the repository's test command
executes the repository's code, so it is opt-in and the exact command is printed first.
It pushes nothing and never runs `git clean`. A closed terminal, Ctrl-C or `kill` restores
and reports; a kill that cannot be caught leaves a marker that the next run reads and names.
Its summary leads with the number of commits, the one `undo` command (`git revert`, newest
first, no history rewritten, checked for exact restoration) and the sites that rest on the
file-name hint alone. `undo` reverts the code commits only; the ledger note's commit stays, so a later edit of the
ledger does not stop it. The confirmation printed before anything is written names the ledger
note: one dated note in the rule's ledger history, committed as the plan's own last commit, no decision
or count moves; `--no-ledger` skips it. `undo` writes no ledger note unless `--ledger-note` is given,
and then commits it. It is written for macOS and Linux and has been tested on
macOS only.
`<skill>/references/batched-fixes.md` has how to read the plan, the risk formula, the tested
heuristic, every refusal and every step. `tests/test_fixplan_*.py` plant violations for the real
ruff, eslint and ast-grep, run the planned ruff command on a copy and compare the real diff, hash
a hostile repository before and after, and are mutation-tested in `tests/test_fixplan_mutants.py`.
`tests/test_fixapply_*.py` apply plans made by the real `fixplan.py` to real git repositories,
with the real ruff (skipped when it is absent) and with a stand-in tool that misbehaves on
purpose, against a hostile plan, hostile file names, hooks, a hanging test command, a moving
HEAD, a file edited while the tests run, stop signals and a kill, compare every tree and log with
plain git, and are mutation-tested in `tests/test_fixapply_mutants.py`.

## Org packs

An org pack is a file the org's own tooling puts in a repository (or in a
user-level folder that `--user-packs` names) to mark catalog rules required.
`python3 <skill>/scripts/packs.py` shows the packs and where each required rule
stands; the skill never downloads a pack, never runs or imports anything in one
and never writes one. **The pack format and the precedence below are provisional
owner-delegated defaults that the owner may change**; the limits are
`PACK_POLICY` in `scripts/_packs.py`, and `<skill>/references/org-packs.md` has
the format and every rule.

- A pack is one file in the ledger's strict YAML subset, `.<name>/packs/*.yaml`,
  with `pack_version: 1`, `name` (the pinned `id@version`), `publisher` and
  `rules`, each `{id, required, reason}` for a catalog rule id. It carries no
  rule text, command, path or code: any other key is an error, and an id that is
  not in the catalog is reported and ignored. A symlink, an oversized or non-UTF-8
  file, a rule named twice or a pack that cannot be read stops the command that
  needed it, and nothing outside the repository's pack folder and the named
  user-level folder is read.
- A required rule is shown with its pack name and reason and cannot be skipped
  or deviated from: `ledger.py set` takes only `accepted` for it and says the
  only other way is `ledger.py waive ID --owner --reason --expiry`. A waiver
  stands through its expiry day; after it the rule is required again. If packs
  disagree, the rule is required.
- `export.py` puts required rules first, before the budget; one that is not
  accepted or waived, or that would not fit on its own, refuses the export and
  says by how much, and none is dropped. A required model-judged rule is
  exported as its one unchecked line. `demote.py` never offers or moves one.
- The ledger records the pack names seen, names only.
  The tests run the commands against hostile packs and are mutation-tested in
  `tests/test_packs_mutants.py`.

## Try the commands

Each command below is safe to run in a scratch git repository: it reads the
repository and writes nothing in it. Replace `<skill>` with the skill folder,
`<repo>` with the scratch repository and `<ledger>` with a file outside it; run
the lines in order. The comment names the exit status the command ends with.
`detect.py` ends 1 when ruff, ast-grep and vulture are installed, because the scratch
repository has a bare `except`, and 2 when one of them is missing, because the
run is then inconclusive; it ends 0 only for a repository with nothing to report.
`tests/test_docs_commands.py` runs every line against such a repository and
fails when one ends differently.

```sh try
python3 -B <skill>/scripts/inventory.py <repo>    # exit 0
python3 -B <skill>/scripts/detect.py <repo> --checks <skill>/assets/catalog/python.yaml    # exit 1 or 2
python3 -B <skill>/scripts/redundancy.py <repo> --checks <skill>/assets/catalog/python.yaml    # exit 0 or 2
python3 -B <skill>/scripts/conventions.py <repo>    # exit 0
python3 -B <skill>/scripts/ledger.py --file <ledger> validate    # exit 1
python3 -B <skill>/scripts/ledger.py --file <ledger> set py-err-001 accepted --from-catalog <skill>/assets/catalog/python.yaml --tier instructed    # exit 0
python3 -B <skill>/scripts/ledger.py --file <ledger> validate    # exit 0
python3 -B <skill>/scripts/ledger.py --file <ledger> get py-err-001 status    # exit 0
python3 -B <skill>/scripts/export.py --repo <repo> --file <ledger>    # exit 0
python3 -B <skill>/scripts/export_counts.py --repo <repo> --file <ledger>    # exit 0
python3 -B <skill>/scripts/demote.py candidates --repo <repo> --file <ledger>    # exit 0
python3 -B <skill>/scripts/packs.py --repo <repo> --file <ledger>    # exit 0
python3 -B <skill>/scripts/catalog.py verify python    # exit 0
python3 -B <skill>/scripts/inventory.py <repo> --scope no-such-folder    # exit 2
```

`ledger.py validate` on a file that does not exist exits 1 with one line naming
it; `export.py`, `export_counts.py` and `demote.py` refuse the same way, with
exit 1, when the ledger is missing. `fixplan.py` and `fixapply.py` are left out because they need an
accepted rule, write a plan file or edit the repository, and `rename.py`, `selfcheck.py` and
`validate_skill.py` because they change or check this repository, not a scratch one.

## Not built yet

One gap in what the skill does with the catalog:

- A TypeScript verifier: `catalog.py verify typescript` prints that there is none
  and exits 3, so a TypeScript rule has fixture evidence only.

Nothing that `VISION.md` says the skill does or takes is unbuilt. Project-written checks
for TypeScript and JavaScript are Node checks, which have no parser either: ts-merge-001
reads text, so a rule that needs the syntax tree stays an ast-grep or eslint rule.

## The rule catalog

`assets/catalog/<language>.yaml` lists built-in rule entries in the ledger's
rule shape, with status proposed and origin built-in. Each entry is backed by a
tool rule (ruff), an ast-grep rule file or a check script, cites at least one source with a
URL, and has an evidence grade. Each source says what it is and when it was opened (below). Its `detection.tests` directory holds one
`match.*` file, where every line ending in `# hit` must be reported and nothing
else, and one `nomatch.*` file, where nothing may be reported. Most are
`match.py` and `nomatch.py`; py-test-002's rule reads only test files, so its
fixtures are named `match.sleep_test.py` and `nomatch.sleep_test.py`.

```
catalog.py verify [LANGUAGE ...]
```

checks every entry's shape and runs its tool or script on its fixtures. A LANGUAGE is a catalog name (lowercase letters, digits and hyphens), and any other is refused with exit 2. A script entry needs no installed tool, so `verify` runs it even with none. With no
LANGUAGE it checks the catalog files that have a `language` key, which today
is `python.yaml`. Naming a catalog file that is a bare entry list (the
TypeScript and llm-review ones) prints `no verifier` and exits 3, not 0, so it is
not read as a pass. It uses only tools already installed and reports the rest as
skipped; the unit tests skip the same way. `tested_with` in the catalog records
the tool versions the fixtures last passed with. The Python catalog's
false-positive spot check on two public repositories is in
`docs/python-catalog-spotcheck.md`; it covers the first 13 entries, not
py-sec-001 to py-sec-003, py-supp-001 or py-test-002, or any entry added after
those, except that the three script entries have a corpus check in a section of
their own. The spot check is what decides the default tier, so a Python entry
without one is `instructed` until one is run: py-time-001, py-async-001,
py-test-003 and py-args-002 were added that way. py-async-002, py-sec-002,
py-sec-003 and py-supp-001 had been `enforced` with no spot check, so they are
now `instructed` too. The catalog records no minimum ruff
version; ISC004 (py-str-001) needs ruff 0.16.0 and PLW1641 (py-eq-001) 0.12.0.

**Sources: kind and `verified_on`.** A source is written inside the rule that
cites it, so a rule cannot name a source that is not defined; what can be wrong
is a source that is incomplete, or a rule with none, and the checks above fail on
both. Each catalog source has:

- `kind`: what it is, one of `standard`, `tool-rule`, `doc`, `paper`, `talk`.
  (The ledger also allows `repo-convention` for a rule that rests on a
  repository's own practice; a catalog source may not use it.)
- `ref` and `url`: the name of the source and its address.
- `verified_on`: the day a person or an agent opened the source and it backed
  the rule as the rule is worded, written YYYY-MM-DD, or the word `unverified`
  when nobody has. The card shows `unverified` plainly. The date says when that
  reading happened; it does not say the source is still current, and nothing
  re-checks the page. The shipped dates are of two kinds: the day the citation
  audit read the pair, kept only where the rule's wording is still the one the
  audit read, and the day a source the audit did not cover was read again for this
  field.
- `caveat` (optional, one short line): what the reading did not cover.
- `note` (optional): what the source is cited for.

A date is about the wording that was read. If a rule is reworded, the date no
longer covers it: read the source again and set the new day, or mark it
`unverified`. No check notices a reworded rule.

A tier says what the check command can carry. The command in the ledger guide
runs a tool over the whole repository, so it cannot honour a catalog `scope`
that excludes paths or aims at tests only; for an entry like that it would
report files `detect.py` counts as out of scope. Every entry that has such a scope
(py-debug-001, ts-type-001 and ts-test-001 among them) is `instructed` or `advisory`
and none is `enforced`. The repo copy of an ast-grep rule also runs in the rule's own
language only: a TypeScript rule covers `.ts`, `.mts` and `.cts`, while
`detect.py` also runs it on `.tsx` and JavaScript files, and the copy reports
test files that detect counts as excluded. So seven TypeScript ast-grep entries,
ts-err-001, ts-err-002, ts-type-004, ts-dead-002, ts-dbg-001, ts-sec-001 and
ts-sec-003, are `instructed` too, each at its next version. A test fails when an
enforced entry excludes paths or targets tests, or when detect would run an
enforced ast-grep entry in more languages than its rule file declares.

Every entry whose `detection.method` is not `llm-review` also carries `keep_when`,
and may carry `drop_when`: short plain statements, at least one in each list that
is present and none in both, that say when a finding of the rule should be kept and
when it should be dropped. A rule whose findings are never dropped, such as
py-err-001, has no `drop_when`. One precedence rule governs them: a site that meets any `keep_when`
statement stays a finding, and `drop_when` statements describe only sites no
`keep_when` statement matches, so a statement that could never apply does not
belong in the list. They are written from what the rule's own detector and sources say, one
line of at most 200 characters each, and `selfcheck.py` refuses a detector-backed
entry that lacks `keep_when`, and a `drop_when` that is empty or repeats a statement. The rule schema allows both lists, so they are
copied into the ledger with the rest of an accepted entry. The order of work is
fixed: the deterministic detector runs first and settles what it can (a path
outside the entry's scope, a file that is not source, a repeated line), and the
model judges only the sites `detect.py` lists for the check, against these two
lists. A site the detector has settled is only counted, never listed, so it is
never put in front of the model. The proposal card shows the lists the entry has, so the owner
sees on what terms a finding is kept or dropped.

`listcheck.py` keeps the two lists apart in practice, not only in wording. Each entry that has a
`drop_when` names, beside its match and nomatch fixtures, an `applies.json` with one
predicate (a regular expression) per `keep_when` statement, each different from the others, and, per `drop_when` statement, a small
worked example file under `drops/`, the statement's own predicate and optionally whether the entry's
detector reports the example. It runs those predicates against the examples and exits 1 if a
`keep_when` predicate also applies to a drop example, a drop predicate does not apply to its own example,
no keep predicate applies to the match fixture, or the detector (ruff, ast-grep or a check script)
disagrees with the stated outcome. It exits 2 when nothing failed but a detector was not installed
and 0 otherwise; `--no-detector` skips the detector runs. `make check` runs it through the test
suite (tests/test_list_examples.py).

`assets/catalog/llm-review.yaml` holds model-judged rules
(`detection.method: llm-review`). Their `detection.ref` is the question a model
answers about a diff. Such a rule can only be advisory, so it is not
exported unless the user picks it by id with `export.py --include-model-judged`
(see Export): then it is one prose line inside the export budget, labelled as
unchecked. Each has a `match.diff` that marks the offending
lines with a `HIT` comment and a `nomatch.diff` that marks none;
`tests/test_catalog_review.py` checks their shape and markers. `detect.py` and
`catalog.py` do not run these entries: `detect.py` refuses the file (exit 2, because the
method is not one a detector runs) and `catalog.py verify llm-review` prints `no verifier` and exits 3. The workflow offers these entries after the
detect candidates, within the same proposal budget, on an advisory card that
shows the entry's fixture instead of repo sites; an accepted one is recorded
with tier advisory.

## Catalogs

`assets/catalog/typescript.yaml` holds the TypeScript/JavaScript entries, as a
sequence that `detect.py --checks` reads. Each entry is a ledger rule with
status `proposed`, so an accepted one is copied into the ledger as it is. The
knip entries (ts-dead-001, ts-dead-003 and ts-dep-001) are in the same file.
`detection.ref` and `detection.tests` are relative to `assets/catalog/`.

- `ast-grep`: `ref` is a rule file in the YAML subset. Its `language` is a
  default; the fixture tests set `TypeScript`, `Tsx` or `JavaScript` per file.
- `eslint`: `ref` names the rule; its options are ESLint's defaults (the
  complexity entry relies on the default maximum of 20).
- `knip`: `ref` is `--include` and the knip issue types the check keeps, such as
  `--include exports` or `--include unlisted,unresolved`.
- `script` with a `.mjs` `ref`: a Node check, `typescript/<id>/check.mjs`, with its `match.ts`, `nomatch.ts`,
  `drops/` and `applies.json` in the same folder (ts-merge-001 is the only one). The fixture test runs it as
  a plain `node` command on each fixture and needs node; `catalog.py verify` reads only the Python catalog.

Every entry has fixtures named `match.*` and `nomatch.*` (directories for
knip). A check must report exactly the lines that carry a `HIT` comment in its
`match` fixtures and nothing in its `nomatch` fixtures.
`tests/test_catalog_typescript.py` validates every entry against the ledger
schema, checks that `detect.py` accepts `typescript.yaml`, and runs the checks
on their fixtures when the tools are installed, found on `PATH` or in the
directory named by `CATALOG_TOOLS`; otherwise the runs are skipped and
reported as skipped. The ast-grep and ESLint fixtures were checked with ast-grep 0.51.0 and ESLint 10.13.0, the
versions the CI workflows pin. The knip fixtures (knip 6.44.2 is the pinned version) have not been run on a recorded run: the
recorded run in `docs/TESTING.md` did not have knip installed, so its rules did not run there. ts-merge-001 was checked with
Node 26.12.1; it is instructed, with fixture evidence only.
There is no TypeScript spot-check document. `docs/detector-proof.md` counts what
the checks report on two public repositories (a Python one and a JavaScript one with TypeScript types) and does not review those reports
for false positives, so the TypeScript entries have fixture evidence only.
ts-type-007 is instructed for that reason, and so is ts-sec-002, which had been
`enforced` with no spot check, as its Python twin py-sec-002 had been; it is now
instructed at version 3. ts-err-003 and ts-dep-001 are the TypeScript entries that are still
`enforced`; their tiers rest on their fixtures alone, and ts-dep-001's knip fixtures have not been run on a recorded run.
