# Scorecard

Run under the frozen `PREREGISTRATION.md`: three conditions x two tasks x three fresh replicates, one model, one effort setting.
Each total is 60 probe points plus 40 judge points, out of 100. The full per-replicate data is `scorecard.json`.

| Condition | t1 median | t2 median | Score |
| --- | --- | --- | --- |
| A, the tree as it was | 73 | 83 | 78.0 |
| B, domain text only | 90 | 75 | 82.5 |
| C, root file only | 98 | 77 | 87.5 |

Replicate totals: A/t1 66, 73, 86; A/t2 82, 83, 88; B/t1 62, 90, 92; B/t2 73, 75, 80; C/t1 94, 98, 99; C/t2 77, 77, 84.

## Pre-registered rules applied

- R1: S(A) - S(B) = -4.5, below 2.0. PROCESS_PROSE and EVIDENCE_RECORDS are not kept.
- R2: S(B) - S(C) = -5.0, reported and not applied (the skill's runtime text is outside what a contributor task exercises).
- R3: S(C) - max(S(A), S(B)) = 5.0, at least 2.0. A root `CLAUDE.md` is added.
- R4: no file survived R1, so it has nothing to act on.

## Files opened (6 runs per condition)

In condition A: CONTRIBUTING.md 6, docs/REFERENCE.md 6, README.md 3, docs/TESTING.md 3, unslopcode/SKILL.md 3,
.github/pull_request_template.md 2, VISION.md 1. Never opened by any of the 18 runs: SECURITY.md, docs/BRAND.md, docs/IDEAS.md,
docs/detector-proof.md, tests/transcripts/*.md and every file under unslopcode/references/.

## Limits

Three replicates and two tasks. The spread inside a cell is as large as some of the gaps between conditions (A/t1 66 to 86), so the
sign of R1 and R3 is the reading, not the size of the gap. Two t1 runs (A replicate 3 and B replicate 1) ended with exit 143 and are scored as they stood; the A one made no commit, so its patch is whatever was left in the working tree. A first attempt at 3 replicates was killed by another process on the
machine and 8 more failed on a usage limit within seconds; all of those were rerun once under the same protocol and the originals
discarded. The prompt is passed on stdin since the rerun (it was an argument before); its text is unchanged.
