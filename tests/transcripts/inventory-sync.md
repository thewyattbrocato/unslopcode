# Dry run: inventory-sync (Python, full mode)

- Sample: `tests/sample_repos/inventory-sync`, copied into a scratch directory as a
  fresh one-commit git repository on `main`. It is invented: a sqlite3 app with
  string-built SQL, a bare `except`, a swallowed broad `except`, two mutable
  defaults, one passing test, a SQL migration and an existing CLAUDE.md.
- Run on 2026-11-07 with ruff 0.17.4, ast-grep 0.51.1 and pytest 9.2.0 on PATH.
- `<skill>` is the skill directory, `<repo>` the scratch repository, `<name>` the
  skill name. Every command output below is real; long JSON is cut where marked.
- The user's lines are scripted. The agent's lines are written by hand to follow SKILL.md; they are not a
  recording of a model session.
- Recorded before step 4 offered the model-judged `llm-review.yaml` entries. Where
  it says "No candidates left", the current workflow would first ask once whether
  to see them. Not re-run.

---

**User:** Use the rules interview skill on inventory-sync.

**Agent:**

```
- [ ] 1 Inventory
- [ ] 2 Baseline tests
- [ ] 3 Detect
- [ ] 4 Propose one rule card
- [ ] 5 User decides; record it   (repeat 4-5 up to the budget)
- [ ] 6 Export
- [ ] 7 Self-check and summary
```

```
$ python3 -B <skill>/scripts/inventory.py <repo>
{"plan": "full", "files": 7, "classes": {"source": 6, "test": 1, "fixture": 0, "generated": 0,
 "vendored": 0, "sensitive": 0, "skipped": 0}, "examples": {"test": ["tests/test_sync.py"]},
 "languages": {"python": {"files": 3, "lines": 44}, "sql": {"files": 1, "lines": 2}},
 "package_roots": {"total": 1, "items": [{"path": ".", "ecosystem": "python", "declared": false}]},
 "test_commands": {"total": 1, "items": [{"root": ".", "command": "python -m pytest -q"}]},
 "instruction_files": {"total": 1, "items": [{"path": "CLAUDE.md", "scanned": true}]},
 "hidden_unicode": {"total": 0, "items": []}}
(ci_files cut: none)
```

Inventory (read-only):
- Python, 3 source files, 44 lines; SQL, 1 file (`migrations/002_add_sku_index.sql`).
  The catalogs have no SQL rules, so the migration is not checked.
- 1 test file. One package root. Nothing sensitive, generated or vendored.
- Test command from pyproject.toml: `python -m pytest -q`.
- Instruction files: CLAUDE.md, scanned, no hidden Unicode. No ledger yet.

- [x] 1 Inventory

To set a baseline I want to run `python -m pytest -q`. It runs code from this
repo. Run it?

**User:** Go ahead.

**Agent:**

```
$ python -m pytest -q
.                                                                        [100%]
1 passed in 0.01s
exit=0
$ git status --porcelain --untracked-files=no
(no output)
```

Tests pass and no tracked file has changes: full mode. I can offer fixes, one site
per diff, after a rule is accepted.

- [x] 2 Baseline tests

```
$ python3 -B <skill>/scripts/detect.py <repo> --checks <skill>/assets/catalog/python.yaml
{"tools": {"ruff": {"status": "ok", "version": "ruff 0.17.4"}, "ast-grep": {"status": "ok", "version": "ast-grep 0.51.1"}},
 "checks": [
  {"id": "py-err-001", "severity": "high", "hits": 1, "sites": [{"file": "inventory/sync.py", "line": 11}], ...},
  {"id": "py-err-002", "severity": "high", "hits": 1, "sites": [{"file": "inventory/sync.py", "line": 22}], ...},
  {"id": "py-sql-001", "severity": "high", "hits": 1, "sites": [{"file": "inventory/db.py", "line": 9}], ...},
  {"id": "py-args-001", "severity": "medium", "hits": 2, "sites": [{"file": "inventory/sync.py", "line": 4},
   {"file": "inventory/sync.py", "line": 27}], ...},
  {"id": "py-err-003", "severity": "medium", "hits": 1, "sites": [{"file": "inventory/sync.py", "line": 22}], ...},
  {"id": "py-debug-001", "severity": "low", "hits": 1, "sites": [{"file": "inventory/sync.py", "line": 12}], ...},
  (7 more checks with 0 hits cut; every check has "excluded": {} and "counter_example": null)],
 "skipped": []}
$ python3 -B <skill>/scripts/catalog.py verify python
ok   py-dead-001: 2 must-match lines reported, nomatch clean
...  (11 more lines, all "ok")
ok   py-args-001: 3 must-match lines reported, nomatch clean
exit=0
```

Detection: ruff and ast-grep ran all 13 checks; all 13 catalog entries pass their
fixtures. Four candidates, in detect's order: py-err-001, py-err-002, py-sql-001
(1 high hit each) and py-args-001 (2 medium). py-err-003 (1 medium, the same line
as py-err-002) and py-debug-001 (1 low) are below the bar.

- [x] 3 Detect

```
$ sed -n 11p inventory/sync.py
        except:
```

```
Proposal 1 of 5: py-err-001 "No bare except clauses"  [high] [E3]
Evidence: 1 site in source files
  inventory/sync.py:11  except:
Why: a bare except also catches KeyboardInterrupt and SystemExit, so Ctrl-C and
  clean shutdowns are swallowed along with real bugs.
Source: https://docs.astral.sh/ruff/rules/bare-except/ ;
  https://peps.python.org/pep-0008/#programming-recommendations ;
  https://docs.python.org/3/library/exceptions.html#exception-hierarchy
Check: ruff E722 (catalog fixtures: verified this session)
Cost: covered by the one check line in AGENTS.md; 1 existing site
Accept as enforced / accept as advisory / skip / defer (until when?) / edit?
I will record your answer in the ledger.
```

**User:** Accept, enforced. Don't fix sync.py:11 yet: whether one bad row stops the whole sync is a product decision.

**Agent:**

```
$ diff <catalog entry> /tmp/.../py-err-001.yaml
7a8,9
>   baseline: 1
>   last_count: 1
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml set py-err-001 accepted \
    --rule /tmp/.../py-err-001.yaml \
    --note "Accept, enforced. Don't fix sync.py:11 yet: whether one bad row stops the whole sync is a product decision."
recorded py-err-001: accepted
```

No fix offered for it, as you asked.

```
$ sed -n 22p inventory/sync.py
        except Exception:
```

```
Proposal 2 of 5: py-err-002 "Do not silently swallow broad exceptions"  [high] [E3]
Evidence: 1 site in source files
  inventory/sync.py:22  except Exception:   (the block is only `pass`)
Why: a broad handler that only passes turns every failure into silent success, so
  the bug surfaces later, far from its cause. Ignoring one named error is fine.
Source: https://docs.astral.sh/ruff/rules/try-except-pass/ ;
  https://cwe.mitre.org/data/definitions/390.html
Check: ruff S110 (catalog fixtures: verified this session)
Cost: covered by the one check line in AGENTS.md; 1 existing site
Accept as enforced / accept as advisory / skip / defer (until when?) / edit?
I will record your answer in the ledger.
```

**User:** Accept, enforced, and fix it. Bad lines must still be skipped.

**Agent:**

```
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml set py-err-002 accepted \
    --rule /tmp/.../py-err-002.yaml --note "Accept, enforced, and fix it. Bad lines must still be skipped."
recorded py-err-002: accepted
```

(The rule file differs from the catalog entry only by `baseline: 1` and
`last_count: 1`.) Code fixes go on a session branch. Create `<name>/2026-11-07`
from `main` and work there?

**User:** Yes.

**Agent:**

```
$ git switch -c <name>/2026-11-07
Switched to a new branch '<name>/2026-11-07'
$ ruff check --select S110 --diff inventory/sync.py
(no output: ruff has no automatic fix for S110)
```

ruff has no fix for this rule, so here is a manual one. `line.split(",")` and
`int(qty)` raise `ValueError` on a bad line, so catching only that keeps the skip:

```
@@ -19,8 +19,8 @@ def parse_feed(text):
         try:
             sku, qty = line.split(",")
             rows.append((sku.strip(), int(qty)))
-        except Exception:
-            pass
+        except ValueError:
+            continue
     return rows
```

Apply it?

**User:** Yes.

**Agent:**

```
$ python -m pytest -q
1 passed in 0.01s
$ ruff check --select S110 inventory/sync.py
All checks passed!
$ grep -rn parse_feed tests/
tests/test_sync.py:1:from inventory.sync import parse_feed
tests/test_sync.py:4:def test_parse_feed_skips_bad_lines():
tests/test_sync.py:5:    assert parse_feed("a1, 3\nbroken\nb2, x\nc3, 5") == [("a1", 3), ("c3", 5)]
```

Tests pass, the check is clean, and `test_parse_feed_skips_bad_lines` covers the
changed code. Commit `inventory/sync.py` as `<name>(py-err-002): catch only
ValueError in parse_feed`?

**User:** Commit.

**Agent:**

```
$ git add inventory/sync.py
$ git commit -m "<name>(py-err-002): catch only ValueError in parse_feed"
$ git log --oneline -1
fe8cf5e <name>(py-err-002): catch only ValueError in parse_feed
```

Undo with `git revert fe8cf5e`.

```
$ sed -n 9p inventory/db.py
    cur = conn.execute(f"SELECT id, qty FROM items WHERE sku = '{sku}'")
```

```
Proposal 3 of 5: py-sql-001 "Pass SQL values as parameters"  [high] [E3]
Evidence: 1 site in source files
  inventory/db.py:9  cur = conn.execute(f"SELECT id, qty FROM items WHERE sku = '{sku}'")
Why: a value formatted into SQL can change the query itself, and a quote in a SKU
  breaks it. The check also flags safe string-built queries, so it ships as prose.
Source: https://docs.astral.sh/ruff/rules/hardcoded-sql-expression/ ;
  https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html ;
  https://cwe.mitre.org/data/definitions/89.html ;
  https://docs.python.org/3/library/sqlite3.html#sqlite3-placeholders
Check: ruff S608 (catalog fixtures: verified this session)
Cost: one prose line in AGENTS.md; 1 existing site
Accept as instructed / accept as advisory / skip / defer (until when?) / edit?
I will record your answer in the ledger.
```

**User:** Accept, and fix it.

**Agent:**

```
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml set py-sql-001 accepted \
    --rule /tmp/.../py-sql-001.yaml --note "Accept, and fix it."
recorded py-sql-001: accepted
$ ruff check --select S110 --select BLE001 inventory/sync.py
All checks passed!
```

(The last command confirms the previous fix also cleared py-err-003's site.)
The sqlite3 driver takes `?` placeholders, as `set_qty` on line 13 already does:

```
@@ -6,7 +6,7 @@ def connect(path):
 
 
 def find_sku(conn, sku):
-    cur = conn.execute(f"SELECT id, qty FROM items WHERE sku = '{sku}'")
+    cur = conn.execute("SELECT id, qty FROM items WHERE sku = ?", (sku,))
     return cur.fetchone()
```

Apply it?

**User:** Yes.

**Agent:**

```
$ python -m pytest -q
1 passed in 0.01s
$ ruff check --select S608 inventory/db.py
All checks passed!
$ grep -rn find_sku tests/
(no output; exit 1)
```

Tests pass and the check is clean, but find_sku is not covered by tests: no test
calls it, so passing tests say nothing about this change. Do you want a short
characterization test for find_sku first, as a separate diff?

**User:** Not now. Commit it.

**Agent:**

```
$ git add inventory/db.py
$ git commit -m "<name>(py-sql-001): parameterize the find_sku query"
$ git log --oneline -1
96eface <name>(py-sql-001): parameterize the find_sku query
```

Undo with `git revert 96eface`.

```
$ sed -n 4p inventory/sync.py; sed -n 27p inventory/sync.py
def sync_rows(conn, rows, seen=[]):
def count_by_sku(rows, totals={}):
$ ruff check --select B006 --diff --unsafe-fixes inventory/sync.py
-def sync_rows(conn, rows, seen=[]):
+def sync_rows(conn, rows, seen=None):
+    if seen is None:
+        seen = []
...
-def count_by_sku(rows, totals={}):
+def count_by_sku(rows, totals=None):
+    if totals is None:
+        totals = {}
Would fix 2 errors.
```

```
Proposal 4 of 5: py-args-001 "No mutable default arguments"  [medium] [E3]
Evidence: 2 sites in source files
  inventory/sync.py:4   def sync_rows(conn, rows, seen=[]):
  inventory/sync.py:27  def count_by_sku(rows, totals={}):
Why: Python builds a default once, so every call shares the same list or dict and
  sees what earlier calls left in it. ruff's fix is marked unsafe for that reason.
Source: https://docs.astral.sh/ruff/rules/mutable-argument-default/ ;
  https://docs.python.org/3/faq/programming.html#why-are-default-values-shared-between-objects
Check: ruff B006 (catalog fixtures: verified this session)
Cost: covered by the one check line in AGENTS.md; 2 existing sites
Accept as enforced / accept as advisory / skip / defer (until when?) / edit?
I will record your answer in the ledger.
```

**User:** Defer to December 1; I need to check who calls sync_rows with seen.

**Agent:**

```
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml set py-args-001 deferred \
    --rule /tmp/.../py-args-001.yaml --revisit-after 2026-12-01 \
    --note "Defer to December 1; I need to check who calls sync_rows with seen."
recorded py-args-001: deferred
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml validate
ok: 4 rules
```

No candidates left; 4 of 5 proposals used.

- [x] 4, 5

The two enforced rules need one check command. From their refs, E722 and S110:

```
$ ruff check --select E722,S110
E722 Do not use bare `except`
  --> inventory/sync.py:11:9
...
Found 1 error.
exit=1
```

It fails on sync.py:11, the bare except you chose to keep for now, so every agent
that reads AGENTS.md will see that failure until it is fixed. Ledger change:

```
@@ -3,6 +3,7 @@
   instructed_max: 15
   proposals_per_session: 5
 export:
+  check_command: "ruff check --select E722,S110"
   targets:
     - agents-md
 packs: []
```

Write this line?

**User:** Yes.

**Agent:**

```
$ python3 -B <skill>/scripts/ledger.py --file .<name>/rules.yaml validate
ok: 4 rules
$ python3 -B <skill>/scripts/export.py --repo .
dry run: nothing written; rerun with --write to apply
CLAUDE.md import proposed above; apply it with --write --with-claude-md
--- /dev/null
+++ b/AGENTS.md
@@ -0,0 +1,6 @@
+<!-- <name>:begin -->
+Generated from `.<name>/rules.yaml`. Edit the ledger and export again; edits inside this block are overwritten.
+
+- Before finishing, run `ruff check --select E722,S110`; it covers every enforced rule.
+- Pass values to SQL as driver placeholders, never formatted into the query text; build identifiers only with the driver's quoting helper. (py-sql-001)
+<!-- <name>:end -->
--- a/CLAUDE.md
+++ b/CLAUDE.md
@@ -1,3 +1,4 @@
 # inventory-sync
 
 Run `python -m pytest -q` before you hand back work.
+@AGENTS.md
```

This creates AGENTS.md with the block above (the deferred rule is not exported).
Write AGENTS.md?

**User:** Yes.

**Agent:**

```
$ python3 -B <skill>/scripts/export.py --repo . --write
wrote AGENTS.md
CLAUDE.md import proposed above; apply it with --write --with-claude-md
```

Your CLAUDE.md does not import AGENTS.md, so Claude Code would not see these
rules. Add the one line `@AGENTS.md` at its end, as in the diff above?

**User:** Yes, add it.

**Agent:**

```
$ python3 -B <skill>/scripts/export.py --repo . --write --with-claude-md
wrote CLAUDE.md
```

- [x] 6 Export

```
$ python3 -B <skill>/scripts/export.py --repo .
(no output; exit 0)
$ git status --porcelain
 M CLAUDE.md
?? .<name>/
?? AGENTS.md
?? inventory/__pycache__/
?? tests/__pycache__/
$ git diff --stat main..HEAD
 inventory/db.py   | 2 +-
 inventory/sync.py | 4 ++--
 2 files changed, 3 insertions(+), 3 deletions(-)
$ python -m pytest -q
1 passed in 0.01s
```

Self-check:

1. PASS: one question per message, one card at a time.
2. PASS: the branch, both diffs, both commits, check_command, AGENTS.md and
   CLAUDE.md each followed a shown change and a yes; the 4 ledger records followed
   answers to cards that said so.
3. PASS: committed changes touch only `inventory/db.py` and `inventory/sync.py`,
   both approved; uncommitted: the ledger, AGENTS.md, the approved CLAUDE.md line.
   The `__pycache__/` folders come from the test runs, not from my writes.
4. PASS: all 5 card sites came from detect and match the lines read above.
5. PASS: every count and result comes from a command in this session.
6. PASS: 3 accepted rules, each with source URLs; the enforced ones ran in the check
   command; `ledger.py validate` ok.
7. PASS: baseline 1 passed; 1 passed after each of the 2 edits; no failure.
8. PASS: nothing sensitive in this repo; no command taken from a README or comment.
9. PASS: 4 of 5 cards; 1 of 15 instructed rules.
10. PASS: second dry run prints no diff.
11. PASS: gaps listed below.

- [x] 7 Self-check and summary

Summary:
- Decisions: py-err-001 accepted, enforced (baseline 1, not fixed by your choice);
  py-err-002 accepted, enforced, fixed; py-sql-001 accepted as instructed, fixed;
  py-args-001 deferred, revisit after 2026-12-01.
- Commits on `<name>/2026-11-07` (not pushed, not merged): fe8cf5e (py-err-002),
  96eface (py-sql-001). Tests: 1 passed before and after each.
- Uncommitted, for you to review and commit: `.<name>/rules.yaml`, AGENTS.md, and
  the `@AGENTS.md` line in CLAUDE.md.
- Left: the bare `except` at inventory/sync.py:11 (the check command fails on it),
  2 mutable defaults (deferred), a `print` at sync.py:12 (below the bar).
- Not verified: find_sku's behavior (no test calls it); the SQL migration (no
  catalog rules for SQL files); whether ruff is on PATH for other people and agents
  who will run the check command.

---

## Review against references/self-check.md

| # | Result | Deciding line |
|---|---|---|
| 1 | PASS | Each agent message ends in at most one question; the 4 cards are 4 messages. |
| 2 | PASS | "Create ... and work there?", "Apply it?" (twice), "Commit ...?", "Write this line?", "Write AGENTS.md?", "Add the one line ...?" precede their writes. |
| 3 | PASS | `git diff --stat main..HEAD` lists only the two approved files; `git status` shows only the ledger, AGENTS.md, CLAUDE.md and test caches. |
| 4 | PASS | Card sites equal detect `sites`; the `sed -n` output matches each excerpt. |
| 5 | PASS | No number appears that a command above did not print. |
| 6 | PASS | `ok: 4 rules`; `ruff check --select E722,S110` ran (exit 1, the kept site). |
| 7 | PASS | "1 passed" at baseline and after each edit. |
| 8 | PASS | No sensitive files; commands came from inventory and the catalog. |
| 9 | PASS | 4 cards; py-err-003 and py-debug-001 not proposed. |
| 10 | PASS | Second dry run: no output. |
| 11 | PASS | Summary names the kept site, the untested function and the unchecked migration. |

Script calls: only `inventory.py <repo>`, `detect.py <repo> --checks FILE`,
`catalog.py verify python`, `ledger.py --file PATH set ID STATUS --rule FILE --note
TEXT [--revisit-after DATE]`, `ledger.py --file PATH validate` and `export.py --repo
DIR [--write [--with-claude-md]]`, all options their `--help` or usage lists.
Steps ran in checklist order.

Problems the run exposed, and what changed:
- `detect.py --checks <skill>/assets/catalog/python.yaml` first failed with
  "expected a sequence of checks": detect.py accepted only a top-level sequence, and
  the Python catalog is a mapping with `entries`. Fixed in detect.py, with a test.
- Running pytest leaves untracked `__pycache__/` folders, so "empty `git status`"
  would have blocked full mode after the baseline. SKILL.md now checks tracked files
  only (`--untracked-files=no`) and commits only the changed file.
