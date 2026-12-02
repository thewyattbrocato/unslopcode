"""Where and how the apply command runs: linked worktrees, shallow clones, a folder below the top, eslint, signals, a git that fails, and state that was tampered with."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

import toolskip
from fixapply_support import LEDGER_FILE, STATE_FOLDER
from fixapply_support import (ApplyCase, FIXAPPLY, RULE, fixed, git, git_dir_of, log_lines, test_module,
                              tree_files)

GIT_SHIM = """#!/bin/sh
real="{real}"
for word in "$@"; do
  case "$word" in
    commit) {on_commit} ;;
    revert) {on_revert} ;;
  esac
done
exec "$real" "$@"
"""

FAKE_ESLINT = r'''#!{python}
import json, os, re, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
if args == ["--version"]:
    print("v9.0.0")
    sys.exit(0)
with open(os.path.join(here, "eslint.argv"), "a") as log:
    log.write(json.dumps(args) + "\n")
targets, skip, after = [], False, False
for item in args:
    if after:
        targets.append(item)
    elif skip:
        skip = False
    elif item == "--":
        after = True
    elif item in ("--format", "--rule"):
        skip = True
    elif not item.startswith("-"):
        targets.append(item)
def files():
    for target in targets or ["."]:
        if os.path.isdir(target):
            for folder, dirs, names in os.walk(target):
                dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules"))
                for name in sorted(names):
                    if name.endswith(".js"):
                        yield os.path.join(folder, name)
        else:
            yield target
rules = [args[i + 1].split(":")[0] for i, item in enumerate(args) if item == "--rule"]  # a rule is fixed only when it was asked for
if "--fix" in args:
    for name in files():
        text = open(name).read()
        new = re.sub(r"^var ", "let ", text, flags=re.M) if "no-var" in rules else text
        new = new.replace(" == ", " === ") if "eqeqeq" in rules else new
        if new != text:
            open(name, "w").write(new)
    sys.exit(0)
out = []
for name in files():
    text, offset, messages = open(name).read(), 0, []
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        if line.startswith("var "):
            messages.append({{"ruleId": "no-var", "severity": 2, "message": "m", "line": number, "endLine": number, "column": 1,
                              "fix": {{"range": [offset, offset + 3], "text": "let"}}}})
        if " == " in line:
            at = offset + line.index(" == ") + 1
            messages.append({{"ruleId": "eqeqeq", "severity": 2, "message": "m", "line": number, "endLine": number, "column": 1,
                              "fix": {{"range": [at, at + 2], "text": "==="}}}})
        offset += len(line)
    out.append({{"filePath": os.path.abspath(name), "messages": messages}})
print(json.dumps(out))
sys.exit(1 if any(item["messages"] for item in out) else 0)
'''


class EslintTwoRules(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_with_two_rules_where_only_one_is_a_safe_fix_applies_that_rules_sites_and_leaves_the_other_alone(self):
        (self.bin / "eslint").write_text(FAKE_ESLINT.format(python=sys.executable))
        (self.bin / "eslint").chmod(0o755)
        (self.bin / "npm").write_text(f"#!/bin/sh\necho run >> {self.test_log}\nexit 0\n")
        (self.bin / "npm").chmod(0o755)
        source = "var a = 1;\nvar b = 2;\nif (a == b) {}\nmodule.exports = { a, b };\n"
        files = {"eslint.config.js": "module.exports = [];\n", "package.json": json.dumps({"name": "x", "scripts": {"test": "jest"}}),
                 "src/a.js": source, "src/a.test.js": "const a = require('./a');\n", **self.ledger_file("accepted", RULE)}
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "eslint", "ref": "no-var,eqeqeq"})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks, rule=RULE, recorded=True, env=self.apply_env())
        self.assertEqual(code, 0, err + out)
        self.assertEqual([s["line"] for b in plan["batches"] for s in b["sites"]], [1, 2])  # only the no-var sites are safe in the plan
        done = self.apply(str(self.scratch / "plan.json"), "--allow-repo-code", "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(Path(root, "src", "a.js").read_text(), "let a = 1;\nlet b = 2;\nif (a == b) {}\nmodule.exports = { a, b };\n")
        log = [json.loads(line) for line in (self.bin / "eslint.argv").read_text().splitlines()]
        self.assertEqual([argv for argv in log if "--fix" in argv], [["--fix", "--no-cache", "--rule", "no-var: error", "--", "src/a.js"]])


@toolskip.skip_unless_on_path("eslint", "node")
class RealEslintTwoRules(ApplyCase):
    """The same check against the real eslint, which fixes every rule it is given: asking it for the unsafe rule too rewrites that rule's sites."""

    def setUp(self):
        super().setUp()
        (self.bin / "npm").write_text(f"#!/bin/sh\necho run >> {self.test_log}\nexit 0\n")
        (self.bin / "npm").chmod(0o755)
        self.tool_dirs = [os.path.dirname(shutil.which(name)) for name in ("eslint", "node")]

    def apply_env(self, **extra):
        env = super().apply_env(**extra)
        env["PATH"] = os.pathsep.join([env["PATH"], *self.tool_dirs])
        return env

    def planted(self, source, ref="no-var,eqeqeq"):
        files = {"eslint.config.js": "module.exports = [{ files: ['**/*.js'], rules: {} }];\n",
                 "package.json": json.dumps({"name": "x", "scripts": {"test": "jest"}}),
                 "src/a.js": source, "src/a.test.js": "const a = require('./a');\n", **self.ledger_file("accepted", RULE)}
        root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "eslint", "ref": ref})
        code, out, err, plan = self.run_plan(root, "--allow-repo-code", checks=checks, rule=RULE, recorded=True, env=self.apply_env(), timeout=120)
        self.assertEqual(code, 0, err + out)
        return root, plan

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_with_a_safe_and_an_unsafe_rule_fixes_only_the_safe_rules_sites_and_commits_them(self):
        source = "var a = 1;\nvar b = 2;\nif (typeof a == 'number') {}\nmodule.exports = { a, b };\n"
        root, plan = self.planted(source)
        self.assertEqual([(s["line"], s["rule"]) for b in plan["batches"] for s in b["sites"]], [(1, "no-var"), (2, "no-var")])
        self.assertEqual([(m["line"], m["rule"]) for m in plan["manual"]], [(3, "eqeqeq")])  # the oracle: lines 1 and 2 are safe, line 3 is not
        before_log = log_lines(root)
        done = self.apply(str(self.scratch / "plan.json"), "--allow-repo-code", "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(Path(root, "src", "a.js").read_bytes(),
                         b"let a = 1;\nlet b = 2;\nif (typeof a == 'number') {}\nmodule.exports = { a, b };\n")
        self.assertEqual(len(log_lines(root)), len(before_log) + 1)
        self.assertEqual(git(root, "status", "--porcelain=v1").stdout, b"")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_safe_rules_on_one_check_are_both_fixed(self):
        source = "var a = 1;\nlet c = 3;\na = 2;\nmodule.exports = { a, c };\n"
        root, plan = self.planted(source, "no-var,prefer-const")
        self.assertEqual([(s["line"], s["rule"]) for b in plan["batches"] for s in b["sites"]], [(1, "no-var"), (2, "prefer-const")])
        done = self.apply(str(self.scratch / "plan.json"), "--allow-repo-code", "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(Path(root, "src", "a.js").read_bytes(), b"let a = 1;\nconst c = 3;\na = 2;\nmodule.exports = { a, c };\n")


class Places(ApplyCase):
    def three(self):
        return self.standard_files(mod_a={"unused": 2}, mod_b={})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_linked_worktree_keeps_its_state_in_its_own_git_folder_and_leaves_the_main_checkout_alone(self):
        main = self.committed_repo(self.three())
        worktree = self.scratch / "linked"
        git(main, "worktree", "add", "-q", "-b", "fixes", str(worktree))
        plan_path, _ = self.plan(str(worktree), "--max-sites", "2")
        main_before = self.snapshot(main)
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(len(log_lines(worktree)), len(main_before["log"]) + 3)  # two batches and the ledger note
        self.assertEqual(self.snapshot(main), main_before)
        folder = Path(git(worktree, "rev-parse", "--absolute-git-dir").stdout.decode().strip()) / STATE_FOLDER
        self.assertTrue((folder / f"{self.digest_of(plan_path)}.json").is_file())
        undone = self.undo(self.digest_of(plan_path), str(worktree))
        self.assertEqual((undone.returncode, undone.stderr), (0, ""), undone.stdout)
        changed = git(worktree, "diff", "--name-only", main_before["tree"], "HEAD").stdout.decode().split()
        self.assertEqual(changed, [LEDGER_FILE])  # the undo keeps the ledger's note; every other file is as it was

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_shallow_clone_is_fine_and_nothing_goes_back_to_the_origin(self):
        origin = self.committed_repo(self.three())
        clone = self.scratch / "clone"
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{origin}", str(clone)], check=True)
        self.assertEqual(git(clone, "rev-parse", "--is-shallow-repository").stdout.decode().strip(), "true")
        before = self.snapshot(origin)
        plan_path, _ = self.plan(str(clone), "--max-sites", "2")
        done = self.apply(plan_path)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(self.snapshot(origin), before)
        self.assertEqual(len(log_lines(clone)), 1 + 3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_made_for_a_folder_below_the_top_of_the_repository_applies_there(self):
        files = {f"pkg/{name}": text for name, text in self.three().items()}
        files["README.md"] = "top\n"
        top = self.committed_repo(files)
        folder = Path(top, "pkg")
        plan_path, plan = self.plan(str(folder), "--max-sites", "2")
        self.assertEqual(plan["prefix"], "pkg/")
        before = tree_files(top)
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        shown = git(top, "show", "--name-only", "--format=", "HEAD~1").stdout.decode().split()
        self.assertEqual(shown, ["pkg/mod_a.py"])
        after = tree_files(top)
        self.assertEqual(after["pkg/mod_a.py"][2], fixed(before["pkg/mod_a.py"][2]))
        self.assertEqual(after["README.md"], before["README.md"])
        self.assertEqual(done.stdout.count("  committed "), 2)
        again = self.apply(plan_path, "--no-ledger")
        self.assertEqual(again.returncode, 2)  # every batch of the plan is done
        self.assertIn("no batch left", again.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_plan_for_one_folder_is_refused_for_the_top_of_the_same_repository(self):
        files = {f"pkg/{name}": text for name, text in self.three().items()}
        top = self.committed_repo(files)
        plan_path, plan = self.plan(str(Path(top, "pkg")), "--max-sites", "2")
        data = json.loads(Path(plan_path).read_text())
        data["root"], data["prefix"] = top, ""
        edited = self.scratch / "top.json"
        edited.write_text(json.dumps(data))
        done = self.apply(str(edited))
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.fix_commands(), [])


class ChangedGit(ApplyCase):
    def shim_dir(self, on_commit=":", on_revert=":", root=""):
        folder = self.scratch / "gitshim"
        folder.mkdir(exist_ok=True)
        real = shutil.which("git", path="/usr/bin:/opt/homebrew/bin:/usr/local/bin") or "/usr/bin/git"
        (folder / "git").write_text(GIT_SHIM.format(real=real, on_commit=on_commit, on_revert=on_revert))
        (folder / "git").chmod(0o755)
        return folder

    def env_with(self, folder):
        env = self.apply_env()
        env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
        return env

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_commit_that_holds_more_than_the_batch_is_reported_and_left_exactly_as_git_made_it(self):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root, "--max-sites", "2")
        folder = self.shim_dir(on_commit=f'echo x > "{root}/extra.txt"; "$real" -C "{root}" add -- extra.txt')
        done = self.apply(plan_path, env=self.env_with(folder))
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("is not exactly this unit's files", done.stdout)
        self.assertIn("was made, is recorded, and is left as it is", done.stdout)
        shown = git(root, "show", "--name-only", "--format=", "HEAD").stdout.decode().split()
        self.assertEqual(sorted(shown), ["extra.txt", "mod_a.py"])
        self.assertEqual(len(log_lines(root)), 2)  # nothing was reset, rewritten or removed; the second batch never started
        self.assertEqual(len(self.state_of(root, plan_path)["commits"]), 1)  # recorded before it was checked, so undo covers it

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_undo_whose_revert_fails_stops_names_the_state_and_leaves_history_alone(self):
        root = self.committed_repo(self.standard_files(mod_a={"unused": 2}, mod_b={}))
        plan_path, _ = self.plan(root, "--max-sites", "2")
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        before = self.snapshot(root)
        folder = self.shim_dir(on_revert="exit 1")
        done = self.undo(self.digest_of(plan_path), root, env=self.env_with(folder))
        self.assertEqual(done.returncode, 5, done.stdout + done.stderr)
        self.assertIn("STOPPED after 0 of 2 reverts", done.stdout)
        self.assertEqual(self.snapshot(root), before)


class Interrupts(ApplyCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_terminate_signal_during_the_tests_kills_them_and_restores_the_batch(self):
        signal_file, pid_file = self.scratch / "after-run", self.scratch / "child-pid"
        body = (f"        if '# UNUSED mod_a 0' not in open('mod_a.py').read():\n            import os, time\n"
                f"            open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n            open({str(signal_file)!r}, 'w').write('x')\n"
                f"            time.sleep(60)\n")
        files = self.standard_files(mod_a={"unused": 2})
        files["tests/test_mod_a.py"] = test_module("mod_a", None, body)
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root)
        before = tree_files(root)
        run = subprocess.Popen([sys.executable, "-B", str(FIXAPPLY), "apply", plan_path, "--yes-apply", "--run-tests", "--no-ledger"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.apply_env())
        try:
            for _ in range(300):
                if signal_file.exists():
                    break
                time.sleep(0.1)
            self.assertTrue(signal_file.exists())
            run.send_signal(signal.SIGTERM)
            out, err = run.communicate(timeout=60)
        finally:
            if run.poll() is None:
                run.kill()
        self.assertEqual(run.returncode, 4, out + err)
        self.assertIn("interrupted", out)
        self.assertEqual(tree_files(root), before)
        child = int(pid_file.read_text())
        for _ in range(50):
            try:
                os.kill(child, 0)
            except ProcessLookupError:
                break
            time.sleep(0.1)
        else:
            self.fail("the test process was left running")
        self.assertEqual(len(log_lines(root)), 1)


class TamperedState(ApplyCase):
    def stopped_run(self):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        files["tests/test_mod_b.py"] = test_module("mod_b", None, "        self.assertIn('# UNUSED mod_b 0', open('mod_b.py').read())\n")
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root, "--max-sites", "2")
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 4)
        return root, plan_path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_state_file_that_is_not_valid_is_refused_by_apply_and_by_undo_and_nothing_changes(self):
        root, plan_path = self.stopped_run()
        state = git_dir_of(root) / STATE_FOLDER / f"{self.digest_of(plan_path)}.json"
        for text in ("not json", "[]", json.dumps({"version": 2, "plan": self.digest_of(plan_path)}), json.dumps({"version": 1, "plan": "0" * 64})):
            with self.subTest(text[:20]):
                state.write_text(text)
                before = self.snapshot(root)
                for done in (self.apply(plan_path, "--no-ledger"), self.undo(self.digest_of(plan_path), root)):
                    self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                    self.assertIn("state", done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_state_folder_that_is_a_link_is_never_read_or_written_through(self):
        root, plan_path = self.stopped_run()
        folder = git_dir_of(root) / STATE_FOLDER
        elsewhere = self.scratch / "elsewhere"
        shutil.move(str(folder), str(elsewhere))
        os.symlink(elsewhere, folder)
        before = self.snapshot(root)
        listing = sorted(p.name for p in elsewhere.iterdir())
        done = self.apply(plan_path, "--no-ledger")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("is not a folder", done.stderr)
        self.assertEqual(sorted(p.name for p in elsewhere.iterdir()), listing)
        self.assertEqual(self.snapshot(root), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_state_that_names_a_commit_the_repository_does_not_have_is_not_used_to_undo_anything(self):
        files = self.standard_files(mod_a={"unused": 2}, mod_b={})
        root = self.committed_repo(files)
        plan_path, _ = self.plan(root, "--max-sites", "2")
        self.assertEqual(self.apply(plan_path, "--no-ledger").returncode, 0)
        state_path = git_dir_of(root) / STATE_FOLDER / f"{self.digest_of(plan_path)}.json"
        state = json.loads(state_path.read_text())
        state["commits"][0]["commit"] = "1" * 40
        state_path.write_text(json.dumps(state))
        before = self.snapshot(root)
        done = self.undo(self.digest_of(plan_path), root)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(self.snapshot(root), before)


class Eslint(ApplyCase):
    def setUp(self):
        super().setUp()
        (self.bin / "eslint").write_text(FAKE_ESLINT.format(python=sys.executable))
        (self.bin / "eslint").chmod(0o755)
        (self.bin / "npm").write_text(f"#!/bin/sh\necho run >> {self.test_log}\nexit 0\n")
        (self.bin / "npm").chmod(0o755)
        files = {"eslint.config.js": "module.exports = [];\n", "package.json": json.dumps({"name": "x", "scripts": {"test": "jest"}}),
                 "src/a.js": "var a = 1;\nvar b = 2;\nmodule.exports = { a, b };\n", "src/a.test.js": "const a = require('./a');\n",
                 **self.ledger_file("accepted", RULE)}
        self.root = self.repo(files)
        checks = self.checks_file({"id": RULE, "method": "eslint", "ref": "no-var"})
        code, out, err, self.plan_json = self.run_plan(self.root, "--allow-repo-code", checks=checks, rule=RULE, recorded=True, env=self.apply_env())
        self.assertEqual(code, 0, err + out)
        self.plan_path = str(self.scratch / "plan.json")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_eslint_batch_needs_allow_repo_code_again_and_then_applies_the_rules_own_fix_only(self):
        self.assertEqual([b["files"] for b in self.plan_json["batches"]], [["src/a.js"]])
        before = self.snapshot(self.root)
        done = self.apply(self.plan_path)
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("--allow-repo-code", done.stderr)
        self.assert_untouched(self.root, before)
        done = self.apply(self.plan_path, "--allow-repo-code")
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(Path(self.root, "src", "a.js").read_text(), "let a = 1;\nlet b = 2;\nmodule.exports = { a, b };\n")
        log = [json.loads(line) for line in (self.bin / "eslint.argv").read_text().splitlines()]
        fixes = [argv for argv in log if "--fix" in argv]
        self.assertEqual(fixes, [["--fix", "--no-cache", "--rule", "no-var: error", "--", "src/a.js"]])


if __name__ == "__main__":
    unittest.main()
