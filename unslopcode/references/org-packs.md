# Org packs

An org pack is a file the org's own tooling puts in a repository to mark catalog
rules required. The skill reads packs and nothing else: it never downloads one,
never runs or imports anything in one, never writes one, and keeps no copy
between two commands. Say plainly to the user, the first time a pack comes up,
that the format and the precedence below are provisional owner-delegated
defaults that the owner may change.

## Contents

- Showing the packs (run `packs.py` in step 3)
- The format (a provisional default)
- Where packs are read
- What required does (a provisional default)
- Waivers
- Export and demote
- What stops a command

## Showing the packs

Run `packs.py --repo <repo> [--user-packs <dir>]` in step 3 and read its output
to the user before the first card. It is read-only and prints each pack (name and
publisher), then each required rule with the packs that require it and why, and
where the ledger has it: `accepted`, `waived until <date>`, or pending. A rule
whose waiver has expired is pending and the line says it is required again: say
so to the user. An id a pack names that is not in the catalog is printed as
ignored; mention it and go on.

In step 4 show each pending required rule first, before the detect candidates,
even when the ledger holds the id, with its pack name and reason on the card and
one question: accept, or record a waiver. Offer no skip, no "keep our
convention", no defer and no retire; `ledger.py` refuses them. A waiver needs the
user's owner name, reason and expiry day in their own words; never invent one.
A required rule that is already accepted needs nothing more.

## The format (a provisional default)

One YAML file, in the same strict subset as the ledger (no comments, no flow
collections), with these keys and no others:

```
pack_version: 1
name: org/backend@1.4.0
publisher: "Acme Platform Team"
rules:
  - id: py-sql-001
    required: true
    reason: "Queries built from strings were behind two incidents."
```

- `pack_version` is `1`. `name` is the pinned `id@version`, as the ledger's
  `packs` list records it. `publisher` is one line of free text.
- Each rule has an `id` that is a catalog rule id, `required` (`true` or
  `false`) and a one-line `reason` of at most 300 characters.
- A pack never carries rule text, a command, a path, an address or code, and
  cannot add a catalog rule: every other key is an error. An id that is not in
  the built-in catalog is reported and ignored, and is not an error.
- Naming a rule twice in one pack is an error, even with the same values. Two
  files with the same pack name are an error.
- Limits, in `PACK_POLICY` in the `_packs` module under `scripts/` and nowhere else: 65536 bytes
  a file, 50 files a folder, 200 rules a pack. The shape is
  `assets/pack.schema.json`.

## Where packs are read

Only `<repo>/.<name>/packs/*.yaml`, and the one folder that `--user-packs` names,
and only `*.yaml` files directly in them (other names are reported as ignored).
No other folder is read: not the working directory, not a home or config folder,
not a parent of the repository. A symlinked file or folder, a pipe, a folder
named like a pack, a file that is not UTF-8, is empty, has a byte order mark or a
NUL byte, or is over the size limit is refused. Windows line endings are
accepted. A user-level pack is read only when the flag is given, so pass it to
every command that takes it when the user has one (`packs.py`, `ledger.py set`
and `waive`, `export.py`, `demote.py candidates` and `move`).

## What required does (a provisional default)

1. A rule a pack marks required is shown as required, with the pack name and
   reason, and cannot be silently skipped or deviated from. `ledger.py set` on
   it takes only `accepted`; `skipped` (plain or with a deviation), `deferred`,
   `retired`, `demoted` and `proposed` are refused, and the message names the
   only two ways: accept it, or record a waiver.
2. A waiver is the only way to set a required rule aside. An expired waiver
   makes the rule required again at the next run, and `packs.py` says so.
3. Required rules are exported to the managed block first, before the budget is
   applied; see Export.
4. A required rule is never offered for demotion and `demote.py move` refuses it.
5. When packs disagree, one requiring a rule and another not, the rule is
   required.
6. An id that is not in the catalog is reported and ignored; it never blocks a run.
7. The strict gate and the batched-fix code are not touched.

## Waivers

`ledger.py waive <id> --owner <name> --reason <why> --expiry <YYYY-MM-DD>`
records `status: skipped` (counted as a skip, not a deviation) and the `waiver`.
It refuses a blank owner or reason, an expiry that is not a date or already
past, and a rule no pack requires. A waiver stands through its expiry day; the
day after it the rule is required again. Renewing is another `waive` with a
later expiry. Accepting a waived rule is allowed and ends the waiver's effect.
`--date` sets the day waivers are judged by, so an expiry boundary can be shown.
The ledger's `packs` list gets the names of the packs seen (names only, sorted)
on each `set` or `waive`; the publisher, the reasons and the folder's path are
never written there.

## Export and demote

`export.py` puts required rules first: after the one enforced line, in id order,
before the other prose lines. A required rule must be accepted, or waived while a
waiver stands; otherwise the export is refused, naming the rule, the pack and the
reason, and saying to accept or waive it. A required rule accepted as advisory
is refused too, because an advisory rule is never exported. A required
model-judged rule is exported as its one unchecked line without a pick (it is
still never tool-verified) and counts as a prose line. When the required rules
alone pass `budget.instructed_max`, or the block limit of about 2000 tokens, the
export is refused and says by how much; no required rule is ever dropped.
`demote.py candidates` lists a required rule that meets the trigger as not
offered, and `move` refuses it, waiver or not; `promote` is unchanged.

## What stops a command

A pack that cannot be read as written stops `set`, `waive`, `export.py` and
`demote.py`: a pack that was ignored would let a required rule through. The
message names the file; the skill never edits a pack, so tell the user to fix or
remove it with whatever installed it, then run the command again. `packs.py`
still shows the packs that were readable and exits 1.
