# Demoting a rule

Demoting moves one rule out of the managed block of `AGENTS.md`, which every
session reads, and into a skill the agent loads when its topic comes up. The
skill offers it only on evidence, shows the evidence, and moves nothing without
the user's yes. All of it runs through `demote.py`; never edit the block, the
skill file or the ledger by hand to imitate it.

## Contents

- The trigger (a provisional default)
- Offering
- Moving
- Undoing
- What it refuses

## The trigger (a provisional default)

This is a provisional owner-delegated default: the owner delegated the choice
of evidence and may change it. Say so plainly when you offer. The numbers are
written once, as `DEMOTE_TRIGGER` in `scripts/demote.py`, and everything else
reads them from there. A rule is offered only when all of these hold:

- Its own `history` shows it was accepted before the first of the decisions
  below, so it was accepted and exported.
- Its own `history` shows it skipped or deviated at least 3 times after that. A deviation
  is a skipped decision that carries a reason, so it is one decision and counts
  once; adding a reason to a rule that is already skipped is not a second one.
- Those decisions fall on at least 2 distinct sessions. A session is a distinct
  calendar day among the dates of those history entries.
- It was not accepted after the first of them, and its status now is skipped or
  deferred: an accepted, retired or proposed rule is never offered or moved.

The evidence is the ledger's history alone. It does not matter whether
`export.py --write` has already taken the rule's line out of the block, or
whether `AGENTS.md` exists or can be read.

Not counted: a deferred decision, its day, another rule's counts, a waiver, and
a count in `counts` that the dated `history` does not show. An enforced rule has
no line of its own, because all enforced rules share the one line that runs
`export.check_command`; it is never offered, and a demote never changes what is
tool-checked.

This is the owner's correction of the first trigger, which also required the
rule's line to be in the block and so almost never fired after an export. It is
still provisional: say that the owner delegated it and may change it. Say so if
the user asks why a rule that looks accepted, or one that was never accepted, is
not offered.

## Offering

Run `demote.py candidates --repo <repo>` whenever the ledger has moved on, before
or after the export in step 6. It reads only the ledger, writes nothing, and
prints the trigger, then each rule with its counts and dates. Show one rule at a time with its evidence, say that the trigger is a
provisional default, and ask whether to move it. Never move on a guess, never
offer a rule it did not list, and never demote in bulk.

## Moving

On an explicit yes for one rule id, run `demote.py move <id> --repo <repo>`
first (a dry run: it shows the diff and writes nothing), show it, then add
`--write`. One yes covers one rule. It changes three files:

1. `AGENTS.md`: the one line of that rule inside the managed block, when the
   block still has it. Every byte outside the markers, and every other line, is
   left as it was, line endings included. When the line is already gone (an
   export dropped it) or there is no `AGENTS.md` or no block, there is nothing
   to remove: `AGENTS.md` is not written and may be read-only or absent. A file
   it cannot read, or a block with damaged markers, is still refused, because
   it could not tell whether the line is there.
2. The skill file `<skills dir>/demoted-rules/SKILL.md`, by default
   `.claude/skills/demoted-rules/SKILL.md`; `--skills-dir DIR` picks another
   folder inside the repository, such as `.agents/skills`. The folder and file
   are created on the first move only. The front matter's `description` lists
   the titles of the rules held, so the agent loads the file when the work
   matches one; each rule is a section between its own markers with its text,
   rationale, sources, the evidence for the move and its original line. Text
   the user added to the file outside the sections is kept. A file that the
   command did not create is refused, never added to.
3. The ledger: `status: demoted`, the date, and where it went in
   `decision.note` (`moved to <path>; block line removed` or `; no block line`,
   then `--note` if given), with one history entry. The skill section keeps the
   removed line and its place, or records that there was none; that is what
   makes the undo exact. No decision is counted, `counts` does not change, and a
   demoted rule is not proposed again and not exported again.

Then it prints one line, `undo: <command>`. Show it to the user as the single
command that undoes the move. A model-judged rule keeps its label in the skill
("no tool verifies it").

## Undoing

`demote.py promote <id> --repo <repo> --write` (the printed command) puts the
line back at its place in the block, byte for byte, when the move took one out
(when it did not, `AGENTS.md` is left alone, needs no block, and the next export
adds the line), removes the section, removes
the skill file and its folder when nothing else is in them, and records the
rule as accepted, which counts as one accepted decision. Without `--write` it
is a dry run. That is also how a user brings a demoted rule back.

## What it refuses

It checks everything before the first write and changes nothing when it
refuses, naming the cause: markers that are not exactly one begin before one end,
a file that is not UTF-8, an `AGENTS.md` or skill path that is a symlink, a
read-only `AGENTS.md` or skill file when it has to be written, a skills folder
with `..`, an absolute path or `.git` in it or a symlink on the way, a skill
file it did not create, a rule that is not in the ledger, in the block twice, an enforced rule,
one that does not meet the trigger or is already demoted. `promote` of a line
that was taken out of the block also refuses a missing block. Each
write is a new file renamed into place after a check that the file is still what
was read; if one changed in between, or a later write fails, the earlier writes
are put back.
