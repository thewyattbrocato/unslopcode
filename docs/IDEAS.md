# Ideas

The ideas behind this skill, in our own words. Each section is one idea, what it changes in the skill, and,
where there is one, a public page that shows the same move. A link is an example, not proof that the idea
works here. What is and is not proven is on the [testing page](TESTING.md).

## A rule needs a public source and a check that can fail

A coding rule that is only someone's taste costs the reader attention and cannot be argued with. So every rule
in the catalog cites a page anyone can open, and every rule a tool can check comes with a check and fixtures:
files the check must flag, line by line, and files it must leave alone. If the check stops reporting the marked
lines, reports a line that is not marked, or reports anything on the clean file, a test goes red. The model-judged
rules have fixtures too, but no tool runs them, and the testing page says so. Linters already publish rules this way: [Ruff's page on bare `except`](https://docs.astral.sh/ruff/rules/bare-except/)
and [ESLint's `no-empty`](https://eslint.org/docs/latest/rules/no-empty) each say what is flagged and why, which
is the shape each catalog entry follows.

## One rule at a time, and the owner decides

The skill's bet is that a long list of rules at once gets accepted wholesale or skimmed. So it shows one rule per card: the claim, the source,
what your own repository shows, what it costs, and the choice to accept, decline or ask later. A declined rule is
never offered again in that repository. Decisions go into a ledger the user owns and can review in version
control, and the accepted ones are exported into a block of the plain instruction file that coding agents read,
[AGENTS.md](https://agents.md/).

## Grade how well a practice is supported

A measured study, a tool's documentation and a team's style guide do not carry the same weight, and one list
of citations hides that. Each rule has an evidence grade, E1 to E5 (or RC for a rule that rests only on a repository's own practice), saying what kind of backing it has, and the
card shows it before asking. The scale is our own and deliberately coarse. Rating how certain the evidence is,
instead of counting sources, is common in other fields; [GRADE](https://www.gradeworkinggroup.org/) is a public
example from health guidelines.

## Label what is unchecked

Some rules no tool can check, such as whether a name is clear. The skill keeps those apart: they are called
model-judged, shown after the tool-checked rules, and advisory only: they are not exported unless the user picks one
by id, and then it is one line labelled as unchecked, inside the export budget. A model's judgement is itself uncertain. A
[public paper that measures language models as judges](https://arxiv.org/abs/2306.05685) exists, so the skill never
presents such a judgement as a measurement.

## Match the enforcement to what a check can carry

A rule can be enforced by a command that fails, instructed in one sentence in the agent's file, or left advisory.
A check that cannot honour a rule's scope, such as one that must skip some paths or look only at tests, cannot
carry the enforced form, so that rule is instructed instead. The agent's file is read at the start of every
session, so each line there costs attention: the skill caps the instructed lines and lets one command stand for
all the enforced rules.

## Measure before claiming

The skill claims no effect on any model's output, because none has been measured. A claim that it helps would
need a comparison fixed in writing before the runs, on tasks the agents under test have never seen, with a null
result reported as plainly as a gain. [Preregistration](https://www.cos.io/initiatives/prereg) is the usual name
for writing the plan first. For contrast, one published [study](https://arxiv.org/abs/2511.04427) compared repositories that adopted an AI coding tool
with matched ones; it concerns one tool and says nothing about this skill.

## Record a deliberate deviation

A repository may keep its own convention over a catalog rule on purpose. Treating that as a plain no loses the
reason, and treating it as a defect nags forever. The skill records a skipped rule together with the reason, so
the choice is visible in review, is never proposed again, is never exported and is shown as a deviation, not as
an omission. Linters push the same way for suppressions: a
[blanket suppression comment](https://docs.astral.sh/ruff/rules/blanket-noqa/) should name what it suppresses, and
a [directive comment can be required to say why](https://eslint-community.github.io/eslint-plugin-eslint-comments/rules/require-description.html).

## Propose rules from a repository's own practice, without calling it good

When a repository does something the same way in most places, that is information: the practice may be
deliberate. The skill measures a small set of practices, such as how test files are named, which import form is
used or what a caught exception is called, and offers one as a candidate only when it is consistent across enough
sites and files, written by more than one author, and not fading in recent commits. The card shows the counts,
sample sites, the author spread and the trend, labels the rule as the repository's own convention at the lowest
evidence grade, and says whether the practice looks consistent or split, never whether it is good. See the
[Conventions](REFERENCE.md#conventions) section of the reference. The set of practices is small and fixed apart from files a
project adds; what it measures says nothing about whether the practice is a good one.

## Tests that try to fail

A test suite is judged by whether it notices a problem planted on purpose. The rule for contributors, in
[CONTRIBUTING.md](../CONTRIBUTING.md#write-tests-that-can-fail), is that a test is written first and shown failing,
and the checks get small planted changes to see whether a test turns red. The testing
page lists the changes that no test noticed, by name. Planting changes this way is a known technique called
[mutation testing](https://en.wikipedia.org/wiki/Mutation_testing).

## Small steps the user can undo

A fix touches one site at a time, in one commit, so one command undoes it. Batched fixes are built: for an
accepted rule a read-only plan ranks the sites the tool marks safe by risk, so the first batch holds the riskiest
site, and an apply command runs each batch with the tool's own fix on the batch's files only, checks that every
changed line belongs to a reported site, runs the tests before and after, commits once per batch, restores a batch
that fails any check and prints the one command that undoes the whole run. The sites that rest on a file-name hint
for being tested are listed in its summary as a hint, not proof.

## Local by default

A tool that reads your code should not need your trust on where it sends things. The skill's scripts use only the
standard library, make no network calls and send no telemetry; counts of decisions stay in the user's own ledger, and the user can export them to a file to read and share by hand; nothing sends it.
A check scans the scripts' imports for network modules. That is a guard on imports, not a trace of what a process
does, and the testing page says so.

## Contributions written by an agent are labelled and checked

A test or change drafted by a coding agent carries a label, passes the same checks as any other, and gets an
independent review. The label is there so a reader knows what to look at harder, not to excuse the work.
