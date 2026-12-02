# The rules ledger

`<repo>/.<name>/rules.yaml` is the source of truth. The user owns it and commits
it. `ledger.py` validates every write against `<skill>/assets/rules.schema.json`
and rewrites the file in canonical order, so a diff shows only real changes.
The first `ledger.py set` creates the file with default settings: school
`neutral`, `budget.instructed_max` 15, `budget.proposals_per_session` 5.

## Contents

- Format and migration
- Statuses and tiers
- Decision counts and deviations
- A rule file for a new id
- Hand edits
- Org packs and waivers
- The check command
- ast-grep rules inside the repo
- Script checks inside the repo
- Adding your own check
- Adding your own Node check (TypeScript and JavaScript)

## Format and migration

The format is `<name>/rules@5`, written in the ledger's `format` line. Run
`ledger.py migrate` on a ledger with an older format; it upgrades the file in
place, prints each change as "changed ..." (an addition prints "added ..." /
"would add ...") and does nothing at the current format. `--dry-run` prints
"would change ..." and the diff, and writes nothing.
A newer format than the tool's is refused. When `validate` reports an older
format, run `ledger.py --file <ledger> migrate --dry-run`, show what would
change, and run `migrate` only on approval. If the user declines or `migrate`
refuses, show the message and do no ledger work this session. It runs one step per version, and
validates the result before writing. From `rules@4` it changes only the format
line: `rules@5` added the optional `verified_on` and `caveat` on a source, the
source kind `talk`, and `decision.evidence` (see Evidence a decision relied on).
No date is added to a source and no evidence to a decision recorded earlier,
because nobody recorded them. From `rules@3` it does one thing:

- It regrades a rule that rests only on the repository's own practice (every
  source is `repo-convention`, and the rule is not contested) from its E grade
  to `RC`, and prints "changed rules[n] (id).evidence_grade: E5 -> RC". Rules@3
  graded such a rule E5, which is the grade of a contested catalog rule. Any
  other rule keeps its grade, and `corroboration` is not added: rules@3 never
  recorded it, so a regraded rule has none until its practice is proposed again.

From `rules@2` it does two things:

- It adds `counts` to every rule (see Decision counts and deviations). The
  numbers come from the rule's `history`, and at least one decision of its
  current status when `history` does not show it (a retired rule gets at least
  one accepted); a proposed rule starts at zero. It prints "added counts to ..."
  for each rule.
- It renames the waiver key `who` to `owner` in every waiver and keeps `reason`
  and `expiry`. A waiver that has both keys is refused, because one value would
  be lost; remove one by hand and run `migrate` again. `validate` refuses a
  `who` key from `rules@3` on, and says to migrate or rename it.

From `rules@1` it changes a source of kind `book` to kind `doc`, keeping its
`ref`, `url` and `note` and inventing no address, and adds a `history` entry to
that rule saying the source was a book citation to replace with a public source.
A school id the schema does not list is not rewritten: `migrate` refuses the
ledger and names the value, and the user fixes it by hand.

A migrated ledger keeps any free-text position names it copied from the
catalog. The catalog's own entry now cites public sources.

## Evidence grades

Every rule has one `evidence_grade`. `validate` refuses any other value.

| Grade | Meaning |
|---|---|
| E1 | an experiment backs it |
| E2 | a large observational study backs it |
| E3 | a consensus of public sources backs it |
| E4 | one author's opinion backs it |
| E5 | the sources disagree (a contested rule) |
| RC | the rule rests only on this repository's own practice |

RC shows that the practice is consistent in this repository. It does not show
that the practice is good, and a repository can be consistently wrong. It is
not an E grade and is never ranked among them. A rule whose sources are all
`repo-convention` and that is not contested must be graded RC, and only such a
rule may be; a rule that also cites a public source keeps its E grade, and so
does a contested one. A catalog entry is never RC.

An RC rule written by `conventions.py` also carries `corroboration`: `strong`
or `thin`, how well the repository's history backed the practice as a shared
habit when it was proposed (see `repo-conventions.md`). Thin is not support. The
value `none` is never recorded, since a practice with that level is not
proposed, and no other rule carries the field.

## Statuses and tiers

| Status | Meaning | Exported |
|---|---|---|
| proposed | in the catalog, not decided | no |
| accepted | the user agreed | by tier |
| skipped | the user declined, or keeps the repository's own convention (a deviation); never proposed again in that repository | no |
| deferred | decide later; needs `decision.revisit_after` | no |
| retired | was accepted, now dropped; needs a `history` entry | no |
| demoted | moved out of AGENTS.md into a skill by `demote.py`; `decision.note` says where | no, until promoted back |

| Tier | Meaning | AGENTS.md cost |
|---|---|---|
| enforced | a tool check can fail on it | shares one line that runs `export.check_command` |
| instructed | the agent follows a prose line | one line, at most `budget.instructed_max` in total |
| advisory | reported, not exported | none |

A rule detected only by a model (`detection.method: llm-review`) can only be
advisory, so it is not exported unless the user picks it by id; the pick, the
unchecked label and the budget are in `export.md`. Ids are permanent: never
reuse or rename one.

## Evidence a decision relied on

A catalog source carries `verified_on`: the day a person or an agent opened the
source and it backed the rule as worded, or the word `unverified` when nobody
has. The proposal card shows it beside the source. It says when that reading
happened and nothing more: it does not say the source is still current.

When `ledger.py set` records a decision it also writes `decision.evidence`, a
list with the `ref` and `verified_on` of each source the rule holds in the ledger
at that moment, in order. Reading it later tells which evidence the answer rested
on, even after the catalog's dates move. A source without a `verified_on` (a rule
copied before the field existed, or a repository's own practice) is left out, and a
rule with none records no `evidence`. Answering again replaces the decision and
writes the evidence the ledger copy then holds; the copy is not refreshed from
a newer catalog, so a rule added long ago shows its older dates.

## Decision counts and deviations

Each rule carries `counts`: `accepted`, `skipped`, `deferred` and `deviations`,
all whole numbers from 0 to 1000000. They live in the user's ledger, are written by
`ledger.py set`, and are not sent anywhere: the script makes no network call and sends
nothing. They hold no text, no code and no paths, so what they say is how often
the user decided each way; the reasons and notes are not in them. The reason of a
deviation is plain text in the ledger, which the user may commit, so the team
can read it.
The user can also export the counts as a small file to read and share by hand
(`export.md`); nothing sends it.

`demoted` is written only by `demote.py` (`references/demote.md`): it is not a decision, so it adds to no count,
and the file format is still rules@5.

A decision is counted once, when the rule enters a status from another one, or
is first added to the ledger. Answering the same status again replaces
`decision` (date, note, revisit date, reason) and counts nothing, so a repeated
"still no", or a deferral with a new date, is not a second decision. A move to
`proposed` or `retired` is logged in `history` and not counted. Counts are
cumulative: a rule accepted, then skipped, then accepted has accepted 2 and
skipped 1.

`validate` checks that each count is a whole number from 0 to 1000000, that it is not
below what `history` shows (an entry `added as X` or `status A -> X` is one
decision of X), that the current status is counted at least once, and that
`deviations` is no more than `skipped`. When a count is below that, `validate`
says to record decisions with `set` and not to edit the file. A count may be above what `history`
shows, because history can be trimmed. A rule that is not proposed needs
`counts`.

A `history` entry whose summary is not a status change is a note, not a decision, and counts
nothing. `fixapply.py` adds one when it applies a rule's fixes (`fixes applied by fixapply.py: 3
commits, 17 sites`, shown in its confirmation first) and one when `undo --ledger-note` undoes them; the status, the decision and the counts do not move,
and `validate` still passes. Do not hand-write one: the script does, and a summary that reads like a
status change is refused.

A deviation is how a user keeps a repository convention over a catalog rule. A
deviation is a skipped rule: `status: skipped` and a `decision.deviation` object
holding a required `reason`, recorded with
`ledger.py --file <ledger> set <id> skipped --deviation "<reason>"` (add
`--note` for the user's words). `set` refuses a deviation with a blank reason
and refuses `--deviation` for any other status; `validate` refuses a deviation
on a rule that is not skipped.

It is a field and not a new status so that everything that treats `skipped` the
same way already covers it: it is never proposed again in that repository, it
is not exported, and no other script changes. The reason sits inside `decision`,
so it lasts as long as the decision does: answering the rule differently later
replaces the decision, and the deviation ends with it. `history` keeps the
change, written `status accepted -> skipped (deviation)`. `set` says so when a
decision drops or replaces a reason: `history` keeps that the change happened,
not the reason.

A deviation is a skipped decision that carries a reason, so adding or dropping
the reason on a rule that is already skipped is not a new decision. Entering
`skipped` with a reason adds one to `counts.skipped` and one to
`counts.deviations`. Giving a plain skip a reason adds one to
`counts.deviations` only, the first time that skipped decision carries one;
dropping it, or giving it another reason, changes no count. A later skip, after
the rule left `skipped`, is a new decision. So `deviations` is never above
`skipped`, and a count summary shows a deviation apart from a plain skip.

## A rule file for a new id

For a catalog entry, `ledger.py set <id> <status> --from-catalog <catalog file>
[--tier T] [--baseline HITS]` adds the rule with no file to build: it copies the
entry, sets the tier (default: the entry's own) and writes `baseline` and
`last_count` from detect's hit count. It refuses an ast-grep entry accepted as
enforced (step 5 below needs a rule file), an id the ledger already holds, and
`--baseline` for a model-judged rule (`llm-review` has no count).

`ledger.py set --rule FILE` adds a rule that is not yet in the ledger from a file you
write. Build FILE outside the repo (a temporary directory), from the catalog entry:

1. Copy the entry's lines from the catalog, from its `id:` line down to the line
   before the next entry.
2. Remove the leading `- ` and the indentation, so `id:` starts in column 1 and
   every other key keeps its relative indent.
3. Set `tier` to the tier the user accepted.
4. Under `detection`, add `baseline: <hits>` and `last_count: <hits>` from detect.
5. For an ast-grep entry accepted as enforced, first write the repo copy of its
   rule (last section), then set `detection.ref` to that copy's path,
   `.<name>/checks/rules/<id>.yml`. For a script entry accepted as enforced, first
   write the repo copy of its script (see Script checks inside the repo), then set
   `detection.ref` to `.<name>/checks/<id>.py`.

A repo-convention rule has no catalog entry. Its file is the output of
`conventions.py --emit-rule <id>` (see `repo-conventions.md`), saved outside the
repo; `set` treats it like any other rule file.

`status` in FILE does not matter: `set` writes the status you pass and adds the
`decision` (date and note), a `history` entry and `counts` itself, and it
resets any `counts` the file carries. A FILE that carries `history` or `decision`
is refused. If `set` exits 1, it prints
each problem; fix FILE and run it again. Nothing is written on a failure.

## Org packs and waivers

`set` and `waive` read the org packs (`references/org-packs.md`) before they
write. When a pack requires the rule, `set` takes only `accepted` and refuses
`skipped`, `--deviation`, `deferred`, `retired`, `demoted` and `proposed`, naming
the two ways out: accept it, or record a waiver.

`ledger.py --file <ledger> waive <id> --owner <name> --reason <why> --expiry
<YYYY-MM-DD> [--from-catalog <catalog file> [--tier T] [--baseline HITS]]`
sets a required rule aside. It refuses a blank owner or reason, an expiry that
is not a date or is already past, and a rule no pack requires. It records
`status: skipped` (counted as a skip, never a deviation), the `waiver` and a
history entry `waiver recorded until <expiry>`; a rule the ledger does not hold
needs `--from-catalog`, as for `set`. A waiver stands through its expiry day;
the day after, the rule is required again. Both commands add the names of the
packs they saw to the ledger's `packs`, names only, and take `--repo DIR` and
`--user-packs DIR` (default repository: the folder holding the ledger folder).
`--date` is the decision date and the day waivers are judged by.

## Hand edits

The scripts have no command for these fields, so edit the ledger by hand:
`school`, `budget`, `export.check_command`, and changes to an existing rule
(`tier`, `instruction`, `scope`, `sources`, `status: retired`, `superseded_by`).
To replace a source that `migrate` turned from a book citation into `kind: doc`
(the rule's history says so), edit that rule's `sources` to a public source. Never
hand-edit `counts` or `decision.deviation`: `set` writes them with the `history`
entry that `validate` checks them against. Write no `waiver` by hand either:
`ledger.py waive` writes it (`owner`, `reason` and `expiry`, all required, the
owner and reason showing something) for a rule an org pack requires, and
`references/org-packs.md` says what it does. A rule no pack requires has
nothing to waive.

1. Show the user the exact lines you will change, and write only on approval.
2. When you change a rule's `instruction`, `scope`, `detection` or `tier`, add 1 to
   its `version` and append `{date, summary}` to its `history`.
3. Retiring needs `status: retired` and a `history` entry saying why.
4. Run `ledger.py --file <ledger> validate` right after. On an error, fix the
   named line before doing anything else.

The ledger is a strict YAML subset with two-space indents: no comments, no
`[a, b]` or `{a: b}` with content, no floats, no multi-line strings. A string
stays unquoted only if it starts with a letter and has nothing but letters,
digits and `_./@-`; put every other string in double quotes with JSON escapes,
including dates (`"2026-12-01"`). School values are `neutral`,
`small-functions`, `deep-modules` or `custom`; `school.overrides` maps a topic
key to one of those or `none`.

## The check command

`export.check_command` is one shell line that runs every accepted enforced
check from the repo root. Export refuses enforced rules without it. Build it
from the accepted enforced rules and join the parts with ` && `:

- ruff: `ruff check --select <ref>,<ref>,...`, using each rule's `detection.ref`.
- ast-grep: `ast-grep scan -c .<name>/checks/sgconfig.yml --error`.
- script: `python3 .<name>/checks/<id>.py .` for each accepted enforced script rule,
  with the path of the repo copy.
- eslint: the repo's own lint command (from inventory `test_commands`), and only if
  the repo's ESLint config already turns the rule on. Otherwise tell the user to
  turn it on in their config, and record the rule as instructed until they do.

A ruff or eslint command reads the whole tree, so it can report sites in test,
fixture and vendored files, which detect counts as excluded.

Run the command once before you write it. Report its exit status and output.
While old sites remain unfixed, it fails; tell the user, because every agent that
reads AGENTS.md will run it before finishing.

## ast-grep rules inside the repo

A catalog ast-grep rule lives in `<skill>/assets/catalog/<detection.ref>`. An
enforced copy goes into the repo so the check command works without the skill:

1. Copy the rule file to `<repo>/.<name>/checks/rules/<id>.yml` unchanged.
2. Append an `ignores:` list with the inventory's generated and vendored paths as
   globs (for example `"src/generated/**"`), so the check skips the files detect
   does not count.
3. Create `<repo>/.<name>/checks/sgconfig.yml` once, holding `ruleDirs:` with one
   item, `rules`.
4. Run the check command and compare it with detect's sites for that id. The copy
   reports every site in files of the rule's own language (TypeScript covers
   `.ts`, `.mts` and `.cts`); detect also runs the rule on `.tsx` and JavaScript
   files, so a site there is not reported. The copy can report more: sites in test
   and fixture files, which detect counts as excluded. Tell the user about each
   difference.

Show each new file before writing it. These files are the user's, like the ledger.

## Script checks inside the repo

A catalog entry whose `detection.method` is `script` and whose `ref` ends in `.py` names a check script in
the skill, `<skill>/assets/catalog/<detection.ref>`. It uses only the standard
library and parses the files it reads, so it never runs repository code. Its
command line is `python3 <script> [--json] [--exclude GLOB] [PATH ...]`: it
prints `path:line: <id>: message` for each finding. It exits 0 when clean, 1 when
it found something and checked every path, and 2 when it left a path unchecked
(the findings it made are still printed) or could not run, so it works as a check
command and never passes a tree it did not fully see. `detect.py` runs it with
`--json`, which exits the same way. An
enforced copy goes into the repo so the project can run it without the skill:

1. Copy the script to `<repo>/.<name>/checks/<id>.py` unchanged, and set
   `detection.ref` in the rule file to that path.
2. Add `python3 .<name>/checks/<id>.py .` to the check command, with one
   `--exclude '<glob>'` for each generated or vendored path the inventory lists.
   A glob is an fnmatch pattern on the `/` path, so `*` also matches across
   folders.
3. Run the command and compare it with detect's sites for that id. The script
   reports sites in test and fixture files, which detect counts as excluded, skips
   symbolic links and hidden folders, and lists as not checked (detect shows the
   count as `unchecked`) a file that is not valid Python 3, is not a regular
   file, cannot be read or is over 2,000,000 bytes, and a folder it cannot
   list. Tell the user about each difference. The command exits 2, not 0 or 1, when
   it left any path unchecked, so a gate does not pass on a tree it did not fully
   see. Before this it exited 0 or 1 beside unchecked paths and 3 when it could not
   read one file; 3 is gone.

Show each new file before writing it. `export.py` refuses an accepted enforced
script rule unless `detection.ref` names a file that exists in the repo and one
command of the check command runs that file with python (`python3 PATH ...`,
after any `VAR=value` words and the interpreter's own options such as `-I`,
`-B`, `-W error` or `-X dev`, in a line split at `;`, `&&`, `||` and `|`); a
command that only names the path, such as `echo PATH`, or gives it to `-c`,
`-m`, `-h` or `-V`, does not count. It does not check that the command's exit
status reaches the shell: `PATH . || true` or `PATH . | cat` counts as running
the script and is a gate that cannot fail, so write the line without them. It
does not compare the repo copy with the skill's, so say so when a copy is older.
Script entries start as `instructed` until a spot check has run (the reference, the
rule catalog).

## Adding your own check

An owner who wants a rule that no installed tool covers writes it the same way.
Try it from a folder of your own outside the scanned repository: `detect.py`
never runs a script that sits inside the repository it scans, or inside the git
repository that holds the folder you scan (a script inside the skill's own
folder is fine). A script you keep in the repo as
`.<name>/checks/<id>.py` is run by the project's own check command, and
`detect.py` does not run it.

1. Pick a rule with a public source and an evidence grade, as every entry has,
   whose violation a script can decide on one file. Say in the rationale what
   the check matches and what it misses.
2. Write the script: standard library only, no network, no import of a sibling
   file, no `__import__`, `import_module`, `exec`, `eval` or `compile`, parse
   files and never run them. `selfcheck.py` lints the imports and those calls in
   their obvious forms and allows only the modules in its `CHECK_STDLIB` list;
   keeping to the last rule is on you.
   Declare `CHECK_ID = "<id>"`. Take
   `[--json] [--exclude GLOB] [PATH ...]`, where a PATH may be a directory.
   Without `--json` print `file:line: <id>: message`; exit 0 when clean, 1 on a
   finding with every path checked, 2 when any path is unchecked (still print the
   findings). With `--json` print one JSON object, `{"check": "<id>", "findings":
   [{"file": ..., "line": ..., "message": ...}], "unchecked": [], "status":
   "clean", "reasons": []}`, and exit the same way: `status` is `clean`,
   `findings` or `inconclusive`, and an inconclusive run has a reason `{"kind":
   "unchecked", "count": ..., "message": ...}`. File names are relative to the
   working directory. The last half of any shipped
   `check.py` is the command line they all share; copy it.
3. Write fixtures: a `match.py` where every line the check must report ends in
   `# hit`, and a `nomatch.py` where it reports nothing. Mark the lines by hand
   from the source, not from the script's output.
4. Write the entry in a checks file of your own: `entries:` followed by rules in
   the ledger's rule shape, with `detection` holding `method: script`, `ref` (the
   script's path relative to that file) and `tests` (the fixture folder). Run
   `detect.py <repo> --checks <your file>`; the check is scoped, classed, ranked
   and carded like any other. Give the entry a `keep_when` list, and a
   `drop_when` list where some findings can be dropped, of short plain statements as
   the skill's own entries have: the card shows them and the model judges the listed
   sites against them. A site that meets any `keep_when` stays, so write each
   `drop_when` for sites no `keep_when` matches. `selfcheck.py` demands `keep_when`
   only of the skill's own catalog.
5. Show it can fail. `catalog.py verify` reads only the skill's own catalog, so
   do this by hand: run the script on `match.py` and compare its lines with the
   `# hit` lines; plant the violation in a copy of a clean file and expect exit
   1; weaken the script (shift a line, change a node type) and expect the
   comparison to fail. A weakened copy that still passes measures less than the
   check claims.

## Adding your own Node check (TypeScript and JavaScript)

The standard library cannot parse TypeScript or JavaScript, so a check for them is a Node script
that reads text. Propose one only for a rule that no ast-grep pattern, eslint rule or knip issue type
covers (a rule that needs the syntax tree is not a candidate) and that the text of one file decides,
such as a block of lines or a count over lines. It is report-only, like a Python check.

1. Say what it runs. A Node check runs code, so it sits behind the one consent question of detect
   (step 3 of the workflow): `detect.py` on a no gets `--skip-tool node`, and nothing runs. Show the script
   and its fixtures before writing them (guardrail 1).
2. Write it from a folder of your own outside the scanned repository: `detect.py` never runs a script that
   sits inside the repository it scans or inside its git repository, as for a Python check. Take the
   shipped `<skill>/assets/catalog/typescript/ts-merge-001/check.mjs` as the pattern and keep its
   second half, the command line, unchanged. It is one `.mjs` file: only the built-in `node:` modules that
   `selfcheck.py` lists (`fs`, `path`, `process`, `util`, `url`, `os`, `buffer`, `string_decoder`), no other
   file, no packages, no `import()`, `require`, `eval`, `Function` or network API, no write. Declare
   `const CHECK_ID = "<id>";`. The contract is that of a Python check: `[--json] [--exclude GLOB]
   [PATH ...]`, `file:line: <id>: message` or the JSON report, and exit 0 clean, 1 findings, 2 when a
   path is unchecked or the script cannot run.
3. Write fixtures in a folder of your own: `match.ts` where each line the check must report ends in
   `// HIT`, marked by hand from the text and not from the script's output, and `nomatch.ts`. Add
   `drops/` examples and `applies.json` if the entry has a `drop_when`.
4. Write the entry as for a Python check, with `detection.method: script` and a `ref` that ends in `.mjs`
   (`detect.py` then runs it as `node --permission`, which refuses every write, child process and worker, and
   the network on Node 25 and newer). Run `detect.py <repo> --checks <your file>`; the result's `tool` is
   `node`. A node older than 22.13, or none on PATH, leaves the run inconclusive and says why.
5. Show it can fail, by hand: run `node check.mjs --json match.ts` and compare its lines with the `// HIT`
   lines; plant the violation in a copy of a clean file and expect exit 1; weaken the script (shift a line,
   change a pattern) and expect the comparison to fail.

Accept such a rule as `instructed` or `advisory`. `export.py` refuses an enforced Node check, because
no check command runs it, and `fixplan.py` refuses it, because it has no fix. A copy of the script kept
in the repository is not run by `detect.py`.
