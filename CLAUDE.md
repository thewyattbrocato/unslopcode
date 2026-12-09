# Contributor notes

- A commit made with a coding agent ends with one trailer line, `Assisted-by: <tool name>, approved by <approver>`. Never add a `Co-authored-by` trailer for an agent.
- A test written with an agent has one comment line above it: `# Assisted-by: <tool name>, approved by <approver>`.
- A test must be able to fail: it runs a real interface (a script as a command, a script's `main`, a function a script exposes) and asserts an expected value that does not come from the code under test. A test that only reads source text is not accepted.
- The skill's scripts use Python 3.10+ and the standard library only, and make no network calls.
- A catalog rule needs a public http(s) source (never a book), an honest evidence grade E1 to E5, a check that can fail with must-match and must-not-match fixtures, and your own words.
- Never edit a detector, check file, allowlist, ignore list or the ledger just to reach zero findings.
