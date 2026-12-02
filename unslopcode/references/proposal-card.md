# The proposal card

Cards come in this order: detect candidates, then repo-convention proposals
(their own card and rules are in `repo-conventions.md`; read it when
`conventions.py` reports a proposal), then the model-judged advisory cards.

One card per message, in this fixed format. Drop a line only where the table
below says it is optional. Plain text, no tables, at most 15 lines.

```
Proposal <n> of <budget>: <id> "<title>"  [<severity>] [<evidence_grade>] [contested]
Evidence: <hits> sites in <source|test> files<; excluded: <count> <class>, ...>
  <file>:<line>  <excerpt>
  <file>:<line>  <excerpt>
  <file>:<line>  <excerpt>
Already right here: <file>:<line>  <excerpt>
Keep a site when: <keep_when 1> ; <keep_when 2>
Drop a site when: <drop_when 1> ; <drop_when 2>
Why: <one or two sentences>
Source: <source 1> (<verified_on>) ; <source 2> (<verified_on>)
Check: <method> <ref> (catalog fixtures: <verified this session | not verified>)
Redundancy: <card_line from redundancy.py>
Cost: <cost of the tier>; <hits> existing sites
Accept as <tier> / accept as <other tier> / skip / keep our convention (why?) / defer (until when?) / edit?
I will record your answer in the ledger.
```

## Where each field comes from

| Field | Source | Rule |
|---|---|---|
| `<n>`, `<budget>` | count this session; ledger `budget.proposals_per_session`, else 5 | |
| `<id>`, `<title>`, `<severity>`, `<evidence_grade>` | catalog entry | |
| `[contested]` | entry has `contested` | omit otherwise |
| `<hits>`, excluded | detect `hits`, `excluded` | write `excluded` only when non-empty; write `test` instead of `source` when the check's `targets_tests` is true; for a `script` or `node` check with `unchecked` above 0, add "; <n> paths not checked" |
| site lines | detect `sites` (at most 3) | read each line yourself; excerpt at most 80 characters |
| Already right here | detect `counter_example` | optional: omit when `null` |
| Keep a site when, Drop a site when | entry `keep_when`, `drop_when` (detect passes them on in each check) | every statement as written, joined with ` ; `; never reworded or shortened; omit the drop line when the entry has no `drop_when`: its findings are never dropped |
| Why | entry `rationale` | your own words, two sentences at most, say what goes wrong |
| Source | entry `sources` | each `url`, or its `ref` when it has none, then ` (<verified_on>)` exactly as the entry gives it: a day, or the word `unverified` written plainly; a source with a `caveat` adds it after, in the same words |
| Check | entry `detection` | "verified" only if `catalog.py verify <language>` passed for it this session |
| Redundancy | `card_line` of `redundancy.py` for this id | optional: omit when it is `null` or the script was not run; print it exactly as the script gives it, never reworded |
| Cost | entry `tier` | enforced: covered by the one check line in AGENTS.md; instructed: one prose line in AGENTS.md; advisory: not exported |

Judging the sites. The detector runs first and settles what it can: a path outside
the entry's scope, a file that is not source, a repeated line. It counts those in
`out_of_scope` and `excluded`, and they are never judged again. The listed
`sites` are the only candidates left for you. Read the code at each one and test
it against the two lists. A site that meets any `keep_when` statement stays on
the card; the `drop_when` statements describe only sites no `keep_when` statement
matches. A site that meets a `drop_when` statement stays off the card; say how
many you left off and which statement applied. A site that meets neither list
stays on the card, marked unclear. Never change `hits` or an excerpt to make a site fit, and never judge a
rule's candidates before the detector has run.

Excerpts: copy the code as it is, trimmed to 80 characters. If a line holds
something that looks like a secret (a token, key, password or connection string),
replace the value with `<redacted>`. When the user asks "show all", list every site
from a fresh detect run, never more than detect reported.

When two candidates report the same `file:line`, say so on the later card
("same site as py-err-001") so the user is not asked twice about one line.

When detect's `unparsed_total` is not zero, say so once before the first card (the tool, how many files from `unparsed_by_tool`, the first names): no check read those files, so the counts leave them out. The list holds 20 files at most.

## The redundancy line

Always-on text costs tokens in every session, and one preprint (https://arxiv.org/abs/2602.11988) reports that context
files, generated or written by developers, do not generally improve task success and raise inference cost by over 20
percent on average. The card claims no harm and no measured effect of a redundant line. So the
card only says what the repository already does, and the user decides. For a candidate whose catalog entry has
`detection.method` ruff, run `redundancy.py <repo> --checks <catalogs> --rule <id>` once. Its exit status is 0 clean, 1
findings (this rule is already enforced) or 2 inconclusive, like detect; read the JSON `status` and `reasons`. In the
entry for the id, `outcome` is one of:

- `enforced-and-run`: the repository's own ruff configuration selects the rule and its automation names a `ruff check` (the value is stable; the meaning is "named").
- `enforced-by-config`: the configuration selects it and no automation that names a `ruff check` was found.
- `not-enforced`: the configuration does not select it.
- `unknown`: ruff or a file could not be read, or an ignore or an override makes the answer unclear; never read it as
  enforced or as not enforced.
- `not-covered`: an ast-grep, eslint, knip or script check backs the rule; this screen does not cover it.

Add `card_line` to the card only for the first two: it names the file and line of each fact. Say nothing about the
other three, except to answer a question about them from the entry's `note` and the report's `reasons`. Never say that
the instruction hurts, wastes anything or is unnecessary, and never give a number: the line says all the card claims.
Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background jobs) are not read, so the outcome means 'named', not 'enforced in CI'. A pre-commit hook's `args:` written as a flow list across several lines, as a block scalar (`args: >-`) or split by a comment line is not read either, so such a hook is still reported as naming a ruff check. The `note` repeats the first of these.
The question and the entry's tier do not change, and the user may still accept the rule as an instruction. Do not run it
for a rule another tool backs, or for a model-judged entry.

## The question

The first option is the entry's own tier. The second names the other useful tier:
advisory for an enforced or instructed entry, instructed for an advisory one with
`detection.method` other than `llm-review`. A model-judged rule (`llm-review`) can
only be advisory, so offer no other tier for it.

| Answer | Status to record | What else |
|---|---|---|
| accept | accepted | tier as asked |
| skip | skipped | plain decline; never proposed again in that repository |
| keep our convention | skipped, with `--deviation "<reason>"` | the reason is required: ask for it in one question if the user gave none, and record their words; never proposed again; the ledger shows a deviation, not a plain skip |
| defer | deferred | ask for a date if none was given; `--revisit-after` |
| edit | accepted, after confirming | change `instruction`, `scope` or `tier` only, in the rule file (a known id: the guide's hand edits); show the changed lines |
| stop | none | end proposals; go to export |
| a question | none | answer it from the entry and the evidence, then ask again |

Record the user's words in `--note`, quoted as they wrote them, at most 600
characters. Do not paraphrase them into a stronger commitment. When a skip's
words say the repository follows its own convention, offer the deviation as well
as the plain skip and ask for its reason; the user may keep the plain skip. The
reason is written into the ledger, which the user may commit. `--deviation` is only
for skipped, and a blank reason is refused.

## Dead-code cards (vulture)

A site from py-dead-003 or py-dead-004 is a lead, never proof. Show the entry's `keep_when` lines as written: for
py-dead-004 they say vulture marks an unused function, class or method at 60% confidence and is wrong when code is called
by name, by a framework or by a decorator, so the user must check each one before removing anything. Say that plainly on
the card, even when you are short of lines. Offer no removal of a py-dead-004 site yourself; neither rule has an
automatic fix. A function called by `getattr` with a literal name is not reported; one called by a name in a variable is.

## Contested topics

An entry with `contested` lists two or more `positions`. Show them as one short
line each, with its source, without taking a side. Then:

1. If the ledger has no school yet (no ledger, or `school.default` is `neutral` and
   `school.overrides` is empty), ask once whether to be asked each time on contested
   style topics (neutral) or to follow one school by default. Record the answer as a
   hand edit of `school` (see `ledger-guide.md`), after the user approves the diff.
2. If the school applies to this topic, say which position it picks and ask the
   question as usual.

A contested entry is usually advisory. Do not argue it into enforced.

## The advisory card

The entries come after the detect candidates: those in
`<skill>/assets/catalog/llm-review.yaml` with an inventory language in
`scope.languages` and an id the ledger does not hold, in file order. When no
detect or repo-convention candidate is left, the user has not said stop, the
budget has room and an entry remains, ask once whether to see them, saying why:
no tool checks them, so they come with no repo evidence. On a yes, find each
entry by `id: <id>` and show its card, one at a time, within the same budget. On
a no, go back to the workflow's step 6.

An entry from `llm-review.yaml` has no detect result. Its card says so plainly
and shows the entry's own fixture where other cards show repo sites:

```
Proposal <n> of <budget>: <id> "<title>"  [<severity>] [<evidence_grade>] [contested]
Advisory, model-judged: no tool checked this repo, so there is no hit count.
Example from the catalog fixture <skill>/assets/catalog/<detection.tests>/match.diff:
  <context>
  <excerpt>
  <excerpt>
Why: <one or two sentences>
Source: <source 1> (<verified_on>) ; <source 2> (<verified_on>)
Check: llm-review, a model asks "<detection.ref>" of a diff (not run this session)
Cost: advisory: not exported unless picked at export; nothing to fix now
Accept as advisory / skip / keep our convention (why?) / defer (until when?) / edit?
I will record your answer in the ledger.
```

- `<context>` is the first line of `match.diff` without "Agent-written fixture.",
  trimmed to 80 characters. Example lines are the lines with a `HIT` comment, at
  most 3, without that comment, trimmed to 80 characters. They are catalog
  fixtures, not repo sites, so give them no `file:line`.
- The other fields come from the entry as in the table above. A `contested`
  entry is handled as in Contested topics. When no position names a school, as in
  agent-scope-002, treat it as neutral: show every position and ask, and do not
  ask the school question for it.
- A model-judged entry has no detector and no `keep_when` or `drop_when`, so its card has
  no keep or drop line.
- Offer only advisory. Edit may change `instruction` or `scope`; the tier stays
  advisory. Record the answer as the ledger guide says, with tier `advisory` and
  no `detection.baseline` or `last_count` (there is no count), never `enforced`
  or `instructed`.

## Example

```
Proposal 1 of 5: py-sql-001 "Pass SQL values as parameters"  [high] [E3]
Evidence: 1 site in source files
  inventory/db.py:9  cur = conn.execute(f"SELECT id, qty FROM items WHERE sku = '{sku}'")
Why: a value formatted into SQL can change the query itself, and a quote in a SKU
  breaks it. The check also flags safe string-built queries, so it ships as prose.
Source: https://docs.astral.sh/ruff/rules/hardcoded-sql-expression/ (2026-11-17) ;
  https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html (2026-11-17)
Check: ruff S608 (catalog fixtures: verified this session)
Cost: one prose line in AGENTS.md; 1 existing site
Accept as instructed / accept as advisory / skip / keep our convention (why?) / defer (until when?) / edit?
I will record your answer in the ledger.
```
