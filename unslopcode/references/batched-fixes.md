# Batched fixes: the plan, and applying it

Batched fixes come in two halves, and both are built. `fixplan.py` reads one accepted
rule's sites and prints which of them could go in a batch, how risky each one is, and
what must pass before a batch changes a line; it changes nothing in the repository.
`fixapply.py` takes that plan, applies it batch by batch, runs the tests, commits, and
reverts a batch that fails any check; it is the only script that edits the user's code.
The plan comes first and is described first; "Applying a plan" below says what
`fixapply.py` does with it.

```
python3 -B <skill>/scripts/fixplan.py <repo> --rule <id> --checks <catalog> [<catalog> ...] \
        --json <plan.json> [--scope <path>] [--max-sites N] [--max-lines N] \
        [--allow-dirty] [--allow-unrecorded] [--allow-repo-code] [--timeout SECONDS]
```

`--checks` takes the same catalog files `detect.py` takes. `--json` must name a file
outside the repository; it is the only file written, and the text plan goes to
standard output. Exit codes: 0 a plan was written, 2 a refusal, 3 the rule's tool
cannot run (missing, failed, or eslint without `--allow-repo-code`). `--timeout` is the
seconds allowed per tool run (default 300).

## Fixing one site

Applying a plan (below) is the way to fix many safe sites. This is the by-hand way, one
site per diff, for a site the plan does not batch, a rule whose tool has no safe fix, or
a user who declines the batch run:

1. Ask before creating the session branch `<name>/<date>`; reuse it.
2. Prefer the tool's own safe fix. Show the diff and apply it on approval.
3. Run the tests and the rule's check. On a failure, restore the file with
   `git checkout -- <file>` and report the output.
4. Search the tests for the changed function's name. With no match, say "not
   covered by tests" and offer a separate characterization test.
5. Commit only the changed file, on approval, as `<name>(<id>): <summary>`, and
   give the undo command, `git revert <sha>`.

## When the plan refuses

- The ledger does not hold the rule as accepted. `--allow-unrecorded` plans anyway
  and the plan lists "not accepted" among the blockers. A ledger that is a symlink,
  not an ordinary file (a pipe, a device) or over 1 MiB is refused without being
  read, by `fixplan.py` only; the ledger commands read such a ledger as before.
- The working tree is dirty: a change to a tracked file, staged or not, or a file
  hidden from `git status` by `git update-index --assume-unchanged` or `git update-index --skip-worktree`. Untracked
  files are counted and do not block. `--allow-dirty` plans anyway; sites in the
  dirty files become manual, and the plan lists the blocker.
- The repository's own git config defines a filter program (`filter.<name>.clean`,
  `smudge` or `process`): `git status` would run it. The only exceptions are the
  exact commands `git lfs install` writes under the name `lfs` (`git-lfs clean -- %f`,
  `git-lfs smudge -- %f`, `git-lfs smudge --skip -- %f`, `git-lfs filter-process`,
  `git-lfs filter-process --skip`); a value that only starts with `git-lfs` is not one.
  There is no override; review `.git/config` first.
- The repository has no commit, `--json` points inside the repository (also through
  a symlink), the scope is not in the repository, or a cap is outside its limits.

The plan runs no program of the repository. ruff and ast-grep run on the skill's
own terms: ruff with `ruff check --no-fix --no-cache`, ast-grep with a config of the skill's own,
because ast-grep otherwise reads `sgconfig.yml` from the repository and that file can
name a library to load. eslint loads the repository's own config, which is code, so
it runs only with `--allow-repo-code` after the user agrees. Every tool is the one
the PATH finds, resolved through links; one that lies inside the repository (a
relative PATH entry, a `node_modules/.bin` folder, a link into it) is refused, and the
plan records the path and version of the tool it used.

Paths in the plan are written from `root`, the folder the plan ran in, which is where
each command in it must run. `prefix` is the folder `root` is inside the repository
(empty at the top), so a plan made for one package of a monorepo still names its files
and its uncommitted changes the same way; a change outside `root` is written `../...`.

## Reading the plan

The text has a header (tree state, ledger status, the one test command, counts, the
cap), then each batch in order, then the one-at-a-time and manual lists, then the
checks `fixapply.py` runs. The JSON has the same content plus every site's evidence.

Each site is one `file:line` the rule's tool reported, in source files only
(generated, vendored, fixture, test and untracked files are counted as left out, and
a rule that targets tests plans no fix, because the skill never edits tests). The plan
is stricter than the rest of the skill about this and only here: besides what
`inventory.py` calls those classes, it leaves out names such as `tests.py`,
`foo_tests.py`, `FooTest.java`, `foo_spec.rb`, folders such as `_vendor`, `external`,
`build` and `gen`, `*_generated.py`, and files whose first 512 bytes say `Generated by`,
`@generated`, `DO NOT EDIT` or auto-generated. `detect.py`, `conventions.py` and the
inventory counts still count those files as source. A site is one of:

- **batch N**: safe, tested, small enough; `risk` and `risk_parts` say why it ranks
  where it does, `tested_by` names the test file, `public_api` says whether it is
  public, and `edits` lists `[first line, last line, lines added]` for each edit the
  tool would make, the span check 5 below allows.
- **one-at-a-time**: the fix is safe but the site is not batched: no test file
  imports or names its module, no single test command is known, or the file's fixes
  alone pass a cap. Each is shown as its own diff, as step 5 does today.
- **manual**: no safe fix. The reason is stated, and where a tool cannot tell safe
  from unsafe the fix is treated as unsafe.

## When a fix is safe

- **ruff**: only ruff's own label `safe`, on ruff's own defaults. ruff runs twice, once
  with the repository's settings (which decide what is reported at all, so a rule the
  repository makes unfixable or excludes has nothing to batch) and once with `ruff check --isolated`.
  A fix is safe only when both runs call it safe, and its edit span is the one from the
  isolated run. The repository's settings can name rules whose fixes ruff then calls
  safe (`extend-safe-fixes`); that label is not trusted, and the apply command also
  runs `ruff check --isolated`, so it acts on the label the plan used. `unsafe`, `display_only`,
  an unknown label, a safe label with no edit, and no fix at all are manual, and so is
  a site ruff reports only under the repository's settings. A diagnostic in a notebook
  cell is manual.
- A fix that only inserts text is manual whichever tool reported it and whatever label it
  has: a ruff fix with an edit whose start and end location are equal (ruff's `D204`, which
  inserts a blank line, or `W292`, which adds a final newline, though git draws that one as a
  changed line, not an added one), an eslint fix with an empty range. The plan does not mark such a
  fix safe or batch it, because a line the tool inserted cannot be told from one the user saved at
  that place while the tool ran (the apply step refuses every hunk of git's diff that has no old line).
  Every other site of a file that has one is manual too, since the tool, run on the file, would apply
  the insertion with the rest; that is the safe side, and nothing is lost by it. ast-grep plans are not
  applied at all, so a rewrite that inserts is not singled out.
- An edit that is not a span of whole numbers with `1 <= first <= last` makes its site
  manual, whichever tool reported it, and a report of a shape the script does not know
  is a tool failure (exit 3), not a crash.
- **eslint**: eslint labels a fix only as a fix or a suggestion, never as safe. A fix
  counts as safe when the rule is on the script's short list, `SAFE_ESLINT_FIXES`
  (`no-extra-boolean-cast`, `no-useless-rename`, `no-var`, `prefer-const`), or the
  catalog marks the check `detection.fix: safe`. A suggestion is never a fix.
- **ast-grep**: a rewrite counts as safe only when the catalog marks the check
  `detection.fix: safe`, and only when the rule file has a `fix:`. No catalog entry
  carries the mark today. The `apply` command a plan shows for it is for reading only (ast-grep plans
  are not applied): its `ast-grep scan --config` value is the placeholder `<path to an empty sgconfig.yml>`, to be
  replaced by a real empty config before anyone runs the command by hand.
- **script checks**: they have no fix.
- A site with several diagnostics is safe only when every one is.

## When a module counts as tested

Deliberately narrow, and meant to err toward "untested", though it is a heuristic
about files and can be wrong either way (see Limits). A source file is tested when a
test file (inventory's class `test`) imports it or names it, **and** the one test
command would collect that test: the file and the test are both in the command's
folder (`tests.root`), and the test's name is one the runner discovers:

- `python -m unittest discover`: the pattern the command gives with `-p`, or `test*.py` when
  it has none, under the `-s` folder, in a file whose name can be imported. Commands
  joined by `&&` count each. A positional argument or an option not known to leave the
  set alone makes the command unclear.
- `python -m pytest -q`: `test_*.py` and `*_test.py`; `conftest.py` is not a test. Only
  when the repository has no pytest configuration: a `pytest.ini` (or `.pytest.ini`,
  `pytest.toml`, `.pytest.toml`), a `[pytest]` section in `tox.ini`, a `[tool:pytest]`
  section in `setup.cfg` or a `[tool.pytest]` table in `pyproject.toml`, in the command's
  folder or any folder above it up to the top of the repository. Its settings (`testpaths`,
  `python_files`, `addopts`, ...) are never read, so with any of them "tested" is
  unknown and the plan collects nothing.
- `npm`, `pnpm`, `yarn` and `bun run test`: only when the `test` script in the
  `package.json` of the command's folder is exactly `jest` or `vitest` (optionally after
  `npx`, vitest optionally followed by `run`), with no flag other than the CI and
  coverage ones; the plan records it as `tests.runner`. Any other script (mocha,
  `node --test`, a positional argument, a config, test-path, test-pattern or directory
  option, `&&`, `;`, a pipe, a wrapped script such as `npm run test:jest`) is unclear and
  collects nothing. So does any jest or vitest configuration: a `jest.config.*`,
  `vitest.config.*`, `vite.config.*`, `vitest.workspace.*` or `vitest.projects.*` file, or a
  `jest` key in a `package.json`, in the command's folder or any folder above it up to the
  top of the repository. Its settings (`testMatch`, `roots`, `include`, `exclude`,
  `projects`, ...) are never read, so with any configuration "tested" is unknown. Without
  one, jest collects
  `*.test.*` and `*.spec.*` ending in `js`, `jsx`, `ts` or `tsx`, and those endings under
  `__tests__`; vitest collects `*.test.*` and `*.spec.*` with those endings and the
  `mjs`, `cjs`, `mts` and `cts` forms, and does not look in `__tests__`. A `lint` or
  `typecheck` script runs no tests: it is never the plan's test command and collects
  nothing, so a package with only those has no test command and nothing is batched.
- Anything else, including `make test` (which may run anything), `go test` and
  `cargo test`, collects nothing this plan can vouch for.

A helper or support module under `tests/` (`helpers.py`, `fixtures_support.py`) is not
collected by any of these, so a module only such a file imports is untested. A site
whose test the command would not collect is one-at-a-time, and its reason says so.

- Python imports are read with `ast`, never run. A module is imported when the
  dotted name equals its name from its import root (the nearest folder above it with
  no `__init__.py`), or when it is the one module whose full path name ends with the
  imported name; an ambiguous name counts for nothing. `from pkg import mod` names
  `pkg.mod`; relative imports resolve inside a test package.
- JavaScript and TypeScript imports are found by pattern after comments are removed:
  `import ... from`, `import '...'`, `require('...')`, `import('...')`, `export ...
  from`. Only relative paths count, resolved with and without extension, with `.js`
  read as `.ts`, and as folder `index` files. Aliases and package names count for
  nothing.
- Naming: `test_<stem>.py`, `<stem>_test.py`, `<stem>.test.<ext>`, `<stem>.spec.<ext>`,
  when exactly one source file of that language has that stem.
- A module that only imports the target, or a test of another language, does not count.

## Risk

A number for each site, built from parts a reader can add up:

```
risk = 1 + 3 * min(changed lines, 10) + 25 if public API + 40 if untested
```

- *Changed lines* are the original lines the fix touches plus the lines it adds,
  estimated from the tool's edit. It is an estimate and can be higher than what
  `git diff --numstat` shows (two reports on one edit count it twice).
- *Public API*: a Python `__init__.py`, a module that declares `__all__`, or a
  top-level name without a leading underscore; a JavaScript or TypeScript `index`
  file, an `export` line, or a file `package.json` names in `main`, `module`,
  `types`, `bin` or `exports`. A file that cannot be read counts as public.
- *Untested* is part of the number so a one-at-a-time list ranks by it, but an
  untested site is never batched.

## Batches

Whole files are the unit, because the tool fixes a file as a whole and `fixapply.py` applies a
batch with the tool on the batch's files only. Files are ordered by their riskiest
site, then their total risk, then path, and packed in that order into the current
batch until adding the next file would pass a cap. So batch 1 holds the riskiest
site, no later batch holds a riskier one, and no file is split. Inside a batch,
sites run riskiest first. A file whose own sites pass a cap is one-at-a-time.

The caps are 20 sites and 200 changed lines by default (`--max-sites`,
`--max-lines`), and cannot be set above 100 and 1000: a cap is a safeguard for a
reader who did not read the batch.

## Applying a plan

```
python3 -B <skill>/scripts/fixapply.py apply <plan.json> --yes-apply --run-tests \
        [--site FILE:LINE ...] [--test-timeout SECONDS] [--tool-timeout SECONDS] [--allow-repo-code] [--no-ledger]
python3 -B <skill>/scripts/fixapply.py undo <plan hash> --repo <repo> [--dry-run] [--ledger-note]
```

Ask the user before running `apply`: it edits files, runs the repository's own test
command (which executes the repository's code) and makes commits. It prints the exact test
command first and does nothing unless both `--yes-apply` and `--run-tests` are given.
It pushes nothing, signs nothing, runs no git hook, stashes nothing and never runs
`git clean`. It is written for macOS and Linux and has been tested on macOS only. `fixapply.py`
keeps its own state in `<git dir>/<name>-fixapply/`, inside `.git/`; the agent never writes there.
Do not edit the repository while it runs: it notices an edit to a batch file and leaves it alone
(below), but it cannot keep an editor out.

Exit codes: 0 everything asked for was applied; 2 a refusal, before any file was changed (the
baseline run of the tests comes first, and a file it creates is named and never removed); 3 the tool
cannot run; 4 a unit failed a check or the run was interrupted, its files were put back and the
restoration verified; 5 something was left that could not be put back or verified, named in the
output, with nothing further changed.

### Refusals, before any write

Each is checked before the first change, and a refusal leaves the working tree, HEAD and
the log as they were:

- either confirmation flag missing;
- not a git working tree; a detached HEAD; a merge, rebase, cherry-pick, revert or bisect half done;
- any change to a tracked file, staged or not, any file hidden from `git status` by a flag
  (`assume-unchanged` or `skip-worktree`), and any untracked file that `git status` shows. Git's
  own ignore rules apply as they always do (a `.gitignore` in the repository, `.git/info/exclude`,
  and the user's global ignore file); this command adds none and the repository's config can never
  name an ignore file for it. A ledger that is changed or untracked counts: commit it first;
- the marker of an earlier run of this plan that was killed (see "Interrupted and killed runs");
- a repository config that defines a git filter (other than git-lfs's own commands) or a merge driver;
- no committer name and email configured: they are never guessed;
- a plan that is not valid (a wrong type, a path that is not a plain path below the plan's
  folder, a cap past its limit, batches out of order, a file in two batches), that lists
  blockers, that names a tool this command does not apply (`ast-grep`, whose rewrite the plan does
  not carry, and project-written checks, which have no fix), or whose commit or tree is not the
  repository's now. A plan that already made commits is still current while HEAD is the last of
  them;
- the rule not accepted in the ledger now; a test command different from the one the repository
  gives now; a tool at another path or version than the plan recorded;
- a file that is not a tracked ordinary source file of the tool's language, is a symlink, a
  submodule or inside one, carries a git filter attribute or is an LFS pointer, is not the blob
  the plan recorded, or is under git's or the ledger's folders; and a tool that no longer reports exactly
  the plan's safe sites in the batch's files;
- a plan with no batch left to apply;
- a baseline run of the test command that is not green, or that leaves the working tree changed:
  nothing could be attributed to a fix;
- another run in progress on the same repository (a lock in the state folder; the operating
  system drops it when the process ends).

Nothing the plan contains is run as written. The tool's command is built here from the
tool's name, the rule's codes and the batch's files (`ruff check --isolated --no-unsafe-fixes`
with `--` before the files; eslint with one `--rule` flag for each rule of the check that the plan found
a safe site for, and none for any other rule, since eslint fixes every rule it is given); the plan's
own copy of it is never read. The test command is split at `&&` and run without a shell; any
other shell syntax in it is refused.

### One batch

In the plan's order, riskiest first. The first failed step stops the batch.

1. `clean-start`: HEAD is the commit this run recorded; git shows nothing changed, nothing is half done.
2. `files-unchanged`: each file is the blob the plan recorded, in the index, on disk and at HEAD.
3. `sites-reported`: the tool, run now on the batch's files, reports exactly the plan's safe sites.
4. `tests-before`: the test command passed on this tree (the baseline run for the first
   batch, the previous batch's run after its fix for the rest).
5. `apply`: the tool's safe fix on the batch's files only, bounded by a timeout, with a short
   environment.
6. `changed-lines`: the real diff, read from git, changes only the batch's files, each edited in
   place (nothing added, deleted, renamed, retyped, given another mode, staged or left untracked),
   every hunk inside the edit span of a reported site and carrying no more new lines than the tool's
   own edits there explain (a line somebody saved right beside a site line is merged by git into the
   tool's hunk, so each hunk's new lines are matched, in order, to its old lines: a new line that is
   an old line with text cut out, shorter and not blank, is the tool's when the edit that covers it adds no
   line, a line deleted outright leaves no new line, and any other new line, a cut line whose edit adds a
   line included, must be one the plan's edits add, an edit adding lines only to a hunk that covers all its rows), and the lines added plus deleted within the plan's cap: the size cap again,
   on the real diff. A hunk that only adds lines (nothing of the file replaced or deleted) is never
   explained by the plan's edits: it cannot be told from a line the user saved there, so it fails
   the check wherever it lies. This is why a fix that only inserts text is never planned as safe
   (see "When a fix is safe") and so is never applied by this command.
7. `rule-check-again`: the tool reports no safe site and nothing new in those files.
8. `tests-after`: the test command passes, with a timeout and one process group (killed when
   it ends), and left every file as the fix did; the changed-lines check runs again.
9. `commit`: one commit of the batch's files, whose message names the rule and the batch number
   (`<name>(<rule>): batch 2 of 5, 3 sites in 2 files`), made with `git commit --no-verify`,
   with the hooks directory pointed at nothing and no signing. The commit is checked against the batch.

Before the tool runs, the state file gets a marker naming the batch, its files and the commit it
starts from; the run clears it when the batch ends in any way the run can see and HEAD is still the
commit the batch started from. A HEAD anywhere else may be a commit the run made and has not written down,
so the marker stays and the next `apply` and `undo` name the situation and do not guess.

A `git commit` that reports a failure or runs out of time may still have made the commit. HEAD is read
again: a commit with the subject and exactly the files the run was making is the run's own, it is written
to the state like any other commit, and the batch stops there with exit 5, so the undo command printed at
the end covers it. Any other HEAD is named and nothing is restored over it.

A step that fails after the tool ran puts the batch's files back with
`git checkout HEAD -- <files>`, but only after finding HEAD is still the commit the run recorded
(a HEAD somebody else moved is never touched), and only for a file that holds nothing but the fix.
That is decided in two places, neither from a fingerprint taken after the tool alone:

- As soon as the tool has ended, from git's diff of the file against HEAD, which holds the bytes
  the file had before the run. If any changed line lies outside every line of the batch's sites, the
  change may be a save the user made while the tool was reporting or fixing, and it cannot be told from a
  stray edit of the tool's own, so the file is not put back, whatever the later steps find. A line saved
  right beside a site line counts the same way: it is told by the hunk carrying more new lines than the
  tool's edits there explain, and a line added on its own (a hunk with no old line), above, below or
  far from a site, whether or not the tool had reached the site yet, counts too. The changed-lines check
  stops the batch for either, so it is never committed under the fix's message.
  The comparison is strict on purpose and may refuse a legitimate merge of several edits (a replaced line
  next to a deleted one, say, when the tool's own result is not what the plan's edits predict). Then the
  batch is stopped, the file is left as the tool made it, named, with the command that puts it back, and
  nothing is lost or committed.
- When the file is put back: its bytes are compared with a fingerprint taken the moment the tool ended, and
  the index entry must be the committed blob or the blob of the tool's output. Anything else was changed
  after the fix (an editor saving, a `git add`, the user, or a test command that rewrites sources: they
  cannot be told apart) and is left.

A file that is left is left exactly as it is, with the fix's change and the other bytes together. The output
names it, gives the one `git checkout HEAD -- <file>` that would put it back as committed (after looking at
`git diff`), and the run ends with exit 5 and no "verified". Every file that was put back is then verified: it
holds the bytes and permission bits it held before (permission bits git does not track are set back too) and git
shows nothing else changed. A file the tool or the tests added is reported and never deleted, and a change a test
command made to a file outside the batch, or a user's edit to one, is reported and left: that is exit 5, not a
hidden state. What no comparison can see: a change to one of the very lines the tool is fixing (the tool's own edit
replaces it, as running the tool by hand would), a line added beside a site that is itself the old line
with text removed (a hunk cannot show it apart from the tool's own partial edit), a save that lands in the few milliseconds between the comparison
and the checkout, and an edit that leaves the bytes the tool wrote exactly as they were.

Tool and test output is kept only in the report file (`<plan hash>.report.txt` in the state
folder, the last 32 KiB of each, with control characters spelled out). The summary never echoes it.

### One at a time

A site the plan lists as one at a time is never batched. `apply` prints them; each is its
own call with `--site FILE:LINE` (use `--site=FILE:LINE` when the name starts with a dash) and its own
commit, through the same steps. The tool fixes a whole file in one pass, so every safe site of
that file must be named, or the call is refused, and one call names the sites of one file: a
call that names sites in two files is refused up front. A site that sits in a batch is refused.
Its row in the summary says `pass*` and the line under the table says no test is known to run it;
its commit message says so too.

### The summary and the undo

The summary leads with how many commits were made (the fixes, and the ledger note's own commit
when one was made), then the one command that undoes
them, then the sites the plan's file-name and import hint alone vouches for (the tests ran before
and after, which does not show they run those lines), then a table of every unit with its
commit and its tests before and after, then what stopped the run and the one-at-a-time sites
still open. The undo command is `fixapply.py undo <plan hash> --repo <repo>`. It reverts every
commit of that plan with `git revert`, newest first, and rewrites no history. It refuses when
HEAD is not the plan's last commit and anything but a straight line of later commits that touch
none of the plan's files follows it, when the index holds staged changes, when a file the plan changed has
uncommitted changes, on a detached HEAD, or while another run holds the lock. It then checks that
every file holds what it held before the plan, and, when HEAD was the last commit, that HEAD's
tree is the tree the plan started from. `--dry-run` says what it would do. When it refuses and gives a `git revert` line to run by hand, the line leaves out any commit
that a later commit already reverts (a killed undo may have reverted it before writing that down).

### The ledger

After at least one commit, `apply` adds one dated note to the rule's history in the ledger
(`fixes applied by fixapply.py: 3 commits, 17 sites`) and commits it as its own last commit, in the
plan's chain: a later call with `--site` and `undo` both find HEAD where they expect it, and the user
has nothing to commit first (committing the ledger by hand between two calls would move HEAD past the
plan's last commit and make the plan stale; there is no need to). The note is checked before it is
committed: only the ledger file changed and only lines were added. A ledger git does not track (an
ignored one) gets the note and no commit. A note is not a decision: the status, the decision and every
count are unchanged, and the ledger still validates. `undo` reverts the plan's code commits only: the note is a record, so
its commit stays and the ledger keeps whatever it holds, which is why a later edit to the ledger (the next rule's
decision) does not stop the undo. It writes no note of its own unless asked: with `--ledger-note` it adds a dated note (`fixes undone by
fixapply.py`) and commits it as its own commit, after the reverts have been verified, so the tree is never
left dirty. The note goes into the ledger of the repository `--repo` names (its top, and the folder the plan ran
in), so an undo run in a copy of the repository writes into the copy. The plan is used up after an undo.

Every ledger write is shown before it is made. The confirmation `apply` prints before anything is written
names the note: the file, that it is one dated note and changes no decision or count, that it is one more
commit on the branch, and that `--no-ledger` skips it; with `--no-ledger` it says the ledger is not touched.
The approval flags cover exactly what was shown. `undo` shows nothing to approve, because it writes nothing
to the ledger unless `--ledger-note` is given.

### Interrupted and killed runs

A closed terminal, Ctrl-C and `kill` (SIGHUP, SIGINT, SIGQUIT, SIGTERM) are caught: the whole process group
of the fix tool or test command that is running is killed, the batch's files are put back as above (a file somebody else changed is left),
the summary is printed and the exit code is 4 or 5. With the terminal gone nothing can be printed: the run
stops at the next line it prints (the exit code is then not 4 or 5), and a closed standard output while the
summary is printed is ignored. The commits already made are in the state file, and the undo command is
`fixapply.py undo <plan hash> --repo <repo>`. The report
file holds what each step ran and the end of what each program printed, not the summary. A stop signal that arrives while a commit is being made is held until the commit and its record are done,
and then stops the run. A signal the shell started the program ignoring (a background job, `nohup`) stays
ignored.

SIGKILL, a power cut and a crash cannot be caught. Before the tool runs, the state file holds a marker with
the batch's files, the commit it started from and the process group of the fix tool or the test command that is running. The next `apply` or
`undo` of that plan (it gets the lock only when no run is alive) reads it:

- nothing is changed and HEAD is where the run began: the marker is cleared and the plan goes on;
- files are changed: they are named, each with what is known (exactly as the fix left it, as it was, or changed
  since), with the one command that puts them back, `git -C <repo> checkout HEAD -- <files>`, to run after looking
  at `git diff`; nothing is touched, because they may hold edits of the user's;
- HEAD is a commit with the subject and files the dead run was about to commit: `undo` adopts it into the
  plan's commits and reverts it with the rest; `apply` refuses and says so;
- anything else is named and not guessed at.

A marker that is not the shape this command writes (a process group that is not a number a process group
can be, a field of the wrong type, a marker that is not an object) is refused with a message that says so,
by `apply` and `undo` alike, and nothing is changed or guessed at; escape sequences in it are spelled out.

The fix tool and the test command of a killed run are each in their own process group and are not stopped by the kill:
one may still be running, and writing into the repository, when the next run starts. The message names the one that was
running ("fix tool" or "test command") and gives its group id when it is still alive (`ps -g <id>`, then `kill -- -<id>`); check before you stop it, because an id can be reused.

## Limits

- *Public API* marks only top-level names (a column-0 `def`, `class` or assignment, and
  `export` lines): a site inside a method, or indented inside an exported class, is not
  marked public. It only affects the ranking score, never safety; safe versus manual is
  decided elsewhere.
- *Tested* is a heuristic about files, not a measure of what a test checks: a test that
  only imports a module counts, and so does an import used only for type checking. A
  test file counts only when the command's runner would collect it by name, but the
  plan does not run the command, so a test the runner's own configuration skips or
  excludes (a skip mark) still counts. For pytest, jest and vitest any runner
  configuration at all makes "tested" unknown instead, so a `testMatch`, `include` or
  `testpaths` setting never leaves a file credited.
- *Tested* is a hint from file names and imports and nothing more. It does not model a
  `conftest.py`'s `collect_ignore` or `collect_ignore_glob` settings or its
  `pytest_ignore_collect` hooks, the default-excluded folders of the runners (pytest's
  `norecursedirs` defaults, the default ignores of jest and vitest) or skip marks, so a
  site can be listed as tested although the real command never runs its test.
  `fixapply.py` never treats "tested" as proof: it runs the real test command before and
  after each batch and its summary lists every site that rests on this heuristic alone.
- *Changed lines* are an estimate from the tool's edit; the real diff, which `fixapply.py` reads
  from git, is the count.
- The plan is a snapshot: it records HEAD and blob ids, and `fixapply.py` refuses a plan whose
  tree has moved.
- "This command writes only the plan file, outside the repository" says what the code does; it is not a
  measurement: the plan does not compare the tree before and after its own run. With
  `--allow-repo-code` the repository's own eslint config runs, by design.
- `--json` is written once the plan is made; a write that fails (a read-only folder, a full disk) is refused
  with exit 2 and one message, and the temporary file it started is removed. A plan with a file name that cannot
  be encoded as UTF-8 is not handled gracefully.

### Limits of applying

- A stop signal that arrives while the apply step's diff against HEAD is being read (the comparison that decides
  which files may be put back) is held until that comparison is done and then delivered, so the files are never put
  back on the strength of a comparison that did not finish.
- A passing test command shows the tests still pass, not that the fix is right. The changed-lines
  check shows the tool changed only its own sites, not that the change is good. Both are
  safeguards for a reader who did not read the batch, never a replacement for reading the diffs.
- A change git draws at another place than the tool's edit (a deleted line identical to its
  neighbour) fails the changed-lines check and the batch is restored. The check is best effort
  against an edit saved to the same lines while a fix runs, not a guarantee: a line the user saves that
  is itself a cut of a line the tool changes cannot be told from the tool's own change, and nobody should
  edit the batch's files while an apply runs (the command says so before it starts). It is strict where
  it can be, so it may also refuse a legitimate fix, a multi-row edit that git draws in parts, say, or a
  merge of several edits: the file is then left as the tool made it, named, with the command that puts it
  back, and nothing is lost or committed.
- eslint also applies every fix the repository's own config enables, so an eslint batch whose tool fixes
  anything else fails the changed-lines check, and the file is left as the tool wrote it, named, with the command
  that puts it back (a change outside the batch's sites cannot be told from a user's). ast-grep plans are not applied.
- The test command runs with the user's environment, less the variables that point git at one
  repository, and with the user's rights: nothing here is a sandbox. When it ends, its whole process
  group is killed.
- A HEAD that moves while a batch runs, a file a tool or a test command created, and a change a test
  command made outside the batch are reported and left, never undone: they are not this command's.
- The lock stops a second `fixapply.py`, not an editor or another git client. A user's edit to a line of a
  batch file outside the batch's sites, saved while the run works (while the tool reports, while it fixes,
  while the tests run), is detected and left, never overwritten (see "One batch"), and the run then ends
  with exit 5 and the unit uncommitted. Not seen: an edit to a line the tool is fixing, a save in the
  milliseconds between the comparison and the checkout, and an edit that leaves the bytes as they were.
  A run that is killed leaves the lock to the operating system and a marker for the next run (see
  "Interrupted and killed runs").
- A plan whose commits were undone is used up. After a failed batch (including one a stop signal
  interrupted, whose files were put back) the plan is not run past it: deal with the cause and make a new plan.
- `core.fileMode` is forced on and the user's global attributes file is not read, so a mode change
  cannot hide and a repository that relies on global attributes may count as not clean.
