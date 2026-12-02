# Two exports the user must ask for

Both are optional, both are shown before anything is written, and the skill
sends neither anywhere. Offer one only when the user asks for it.

## Contents

- A redundancy note
- The decision counts file
- A model-judged rule in AGENTS.md

## A redundancy note

`export.py` asks the redundancy screen about each exported rule that a ruff rule backs. For a rule whose ruff
configuration selects it and whose automation names a `ruff check`, it prints one line on standard error after the
diff: `note: redundancy: <id>: your ruff configuration selects <codes> (<file>:<line>) and your automation names a ruff
check (<file>:<line>); its exported line may add text without adding enforcement. It is exported as you asked.` Show
the line with the diff. Nothing is blocked or dropped: the rule stays in the block, and the user may export it, or
retire it in the ledger first. If the screen cannot run, one `note: redundancy screen did not run` line says why and
the export is unchanged. The note says no more than that; do not add a claim about harm or about an effect on agents. It says the automation
names a ruff check, not that the check can fail the build: Modifiers that change whether the check can fail or which files it covers (step-level continue-on-error, allow_failure, success_codes, hook file filters, action inputs, quoted or variable flags, negation, background jobs) are not read, so the outcome means 'named', not 'enforced in CI'.

## The decision counts file

`export_counts.py --repo <repo>` prints the file and writes nothing. Show it,
then run it again with `--write` on approval. `--out <path>` writes to another path inside the repository;
the default is `counts.json` in the repository's ledger folder, `<repo>/.<name>/`, even when `--file` reads a ledger from elsewhere. Then say
where it was written and tell the user to read it and share it by hand if they
choose to. Never send it, offer to send it, or open an upload, an email or a
post. The script makes no network call.

The file is written only inside the repository, so a path outside it, a symlink or
a path below one, a folder, the ledger, `AGENTS.md`, `CLAUDE.md`, anything under
`.git`, a file of the skill and any file that is not a counts file this command
wrote are refused, and a counts file that already exists is replaced only when the
user asks for `--overwrite`. A refusal says why, exits 1 and changes nothing: show
the message and do not retry with another path or flag on your own. The file is
written to a temporary file in its own folder and renamed into place.

The file is JSON, written in sorted key order:

| Field | Value |
|---|---|
| `counts_format` | `1`, the version of this file |
| `catalog_version` | the first 12 hex digits of a SHA-256 over the sorted `id@version` pairs of every built-in catalog entry; the catalog has no version number of its own, so two files with the same digest name the same rules; `unknown` when a catalog file cannot be read, the catalog folder is missing or holds no catalog file, or an entry has no id or integer version (the export still succeeds and says so on stderr; the rules of an unreadable catalog file are then folded into `other_rules` and not named) |
| `ledger_schema` | the ledger format number, `5` for `rules@5` |
| `exported` | the day, `YYYY-MM-DD`, no time (`--date` sets it) |
| `rules` | one row per catalog rule id with a decision, sorted by id: `id`, `accepted`, `skipped`, `deferred`, `deviations` |
| `other_rules` | `rules` (how many rules not in the built-in catalog have a decision) and the sums of `accepted`, `skipped`, `deferred`, `deviations` over them |

The numbers are the ledger's own `counts`: a decision counts once, when a rule
enters a status from another one, and `deviations` are the skips that kept the
repository's convention. A rule the user never decided has no row, and an empty
ledger gives a valid file with `rules: []` and zeros. A missing ledger, or one
in an older format, is refused like `export.py` refuses it.

The script builds the file from that list of fields and reads nothing else into
it, so these never reach it: code, file paths, the repository's name, folder or
address, branch and author names, titles, instructions, notes, deviation
reasons, history, scope paths, check commands and waiver owners. A rule id that
is not in the built-in catalog (the user's own, an org pack's) is counted in
`other_rules` and never named, because an id can carry a project name.

## A model-judged rule in AGENTS.md

A model-judged rule (`detection.method: llm-review`) is advisory, and
`export.py` does not export an advisory rule. The user can pick one by id:

`export.py --repo <repo> --include-model-judged <id> [--include-model-judged <id> ...]`

- The user names each id. Never pick on their behalf, never pass a pattern or
  `all` (refused), and never raise it as part of accepting rules in bulk.
- The rule must be accepted in the ledger. A rule that is proposed, skipped,
  deferred or retired, one not in the ledger and a tool-checked rule are refused.
- Each pick is one line after the tool-checked lines, in id order:
  `- [unchecked: model-judged, no tool verifies it] <instruction> (<id>)`. The
  label stays; the card already said no tool checks it.
- A pick uses one of the `budget.instructed_max` prose lines, and the block must
  stay under about 2000 tokens (characters divided by 4, from the begin marker
  to the end marker). A pick that would pass either limit is refused with the
  reason, the whole export is refused, and no tool-checked rule is dropped to
  make room. Offer to raise `budget.instructed_max` or retire a rule, then pick again.
- A pick is not remembered. The block is rebuilt from the ledger on every
  export, so run it with the same flags to keep the line; without them the line
  goes, and the dry run diff shows it.
- With no pick, the block is exactly what `export.py` wrote before this option.
