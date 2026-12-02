"""An accepted enforced script check, through export.py: the project must run it without the skill."""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
from checkrun import script_of
from samples import ledger as make_ledger, mutated, rule
from test_export import ExportCase

COPY = f"{_config.LEDGER_DIR}/checks/py-err-005.py"
COMMAND = f"python3 {COPY} ."
CLEAN = "try:\n    int('1')\nexcept ValueError:\n    pass\nexcept Exception:\n    pass\n"
PLANTED = "try:\n    int('1')\nexcept Exception:\n    pass\nexcept ValueError:\n    pass\n"


def script_rule(**overrides):
    return rule(id="py-err-005", detection={"method": "script", "ref": COPY}, **overrides)


class ExportScriptChecks(ExportCase):
    def ledger_with(self, check_command=COMMAND, **overrides):
        data = mutated(make_ledger(script_rule(**overrides)), lambda d: d["export"].update(check_command=check_command))
        self.put_ledger(data)

    def copy_script(self):
        target = self.root / COPY
        target.parent.mkdir(parents=True)
        shutil.copy(script_of("py-err-005"), target)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_refused_when_the_script_is_not_in_the_repository(self):
        self.ledger_with()
        status, _, err = self.export("--write")
        self.assertEqual(status, 1)
        self.assertIn(f"py-err-005: enforced script check {COPY} is not in the repository", err)
        self.assertFalse(self.exists("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_refused_when_the_ref_is_a_directory_or_missing(self):
        (self.root / COPY).mkdir(parents=True)
        self.ledger_with()
        self.assertEqual(self.export()[0], 1)
        self.put_ledger(mutated(make_ledger(script_rule()), lambda d: d["rules"][0]["detection"].pop("ref")))
        status, _, err = self.export()
        self.assertEqual(status, 1)
        self.assertIn("py-err-005: enforced script check", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_refused_when_the_check_command_does_not_run_the_script(self):
        self.copy_script()
        self.ledger_with(check_command="ruff check src")
        status, _, err = self.export("--write")
        self.assertEqual(status, 1)
        self.assertIn(f"py-err-005: export.check_command does not run {COPY}", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_refused_when_the_command_only_mentions_the_path_without_running_it(self):
        self.copy_script()
        for command in (f"echo {COPY}", f"cat {COPY}", f"true # python3 {COPY} .", f"python3 {COPY}.bak .",
                        f"python3 x{COPY} .", f"python3 other.py {COPY}", f"python3 -m pytest {COPY}",
                        f"sh -c 'python3 {COPY} .'", f"python3 -c 'print(1)' {COPY}", f"git add {COPY}", f"python3 '{COPY}"):
            with self.subTest(command):
                self.ledger_with(check_command=command)
                status, _, err = self.export()
                self.assertEqual(status, 1, command)
                self.assertIn(f"py-err-005: export.check_command does not run {COPY}", err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_accepted_when_one_command_of_the_line_runs_the_script_in_any_usual_form(self):
        self.copy_script()
        for command in (f"python3 {COPY} .", f"python {COPY}", f"python3.12 {COPY} src", f"python3 -I -B {COPY} .",
                        f"python3 ./{COPY} .", f'python3 "{COPY}" .', f"ruff check . && python3 {COPY} .",
                        f"ruff check .; python3 {COPY} .", f"PYTHONDONTWRITEBYTECODE=1 python3 {COPY} .",
                        f"make lint || python3 {COPY} . | cat"):
            with self.subTest(command):
                self.ledger_with(check_command=command)
                status, _, err = self.export()
                self.assertEqual(status, 0, err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_command_is_accepted_exactly_when_the_interpreter_runs_the_script(self):
        # Oracle: run each command line through sh with a script that leaves a marker. Only a line that
        # really started the file may be accepted; the interpreter reads its options, not this program.
        target = self.root / COPY
        target.parent.mkdir(parents=True)
        target.write_text("open('ran', 'w').close()\n", encoding="utf-8")
        for command in (f"python3 {COPY}", f"python3 -I -B {COPY} .", f"python3 -W error {COPY}", f"python3 -X dev {COPY}",
                        f"python3 -Werror {COPY}", f"python3 -u -- {COPY}", f"python3 -Bu {COPY}", f"python3 --check-hash-based-pycs always {COPY}",
                        f"python3 --check-hash-based-pycs=always {COPY}", f"python3 - {COPY}", f"python3 --help x {COPY}", f"python3 --bogus x {COPY}",
                        f"python3 -c {COPY} .", f"python3 -m {COPY}", f"python3 -Ic {COPY}", f"python3 -Im {COPY}",
                        f"python3 -h {COPY}", f"python3 -V {COPY}", f"python3 --version {COPY}", f"python3 --help {COPY}",
                        f"python3 -W {COPY}", f"python3 -X {COPY}", f"python3 -c 'pass' {COPY}"):
            with self.subTest(command):
                (self.root / "ran").unlink(missing_ok=True)
                subprocess.run(command, shell=True, cwd=self.root, capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
                ran = (self.root / "ran").exists()
                self.ledger_with(check_command=command)
                accepted = self.export()[0] == 0
                self.assertEqual(accepted, ran, f"{command}: the script {'ran' if ran else 'did not run'}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ref_may_be_spelled_with_a_dot_segment_and_still_match_the_command(self):
        self.copy_script()
        for ref in (f"./{COPY}", f"{COPY.split('/')[0]}/./checks/py-err-005.py"):
            for command in (COMMAND, f"python3 ./{COPY} .", f"python3 {ref} ."):
                with self.subTest(ref=ref, command=command):
                    self.put_ledger(mutated(make_ledger(rule(id="py-err-005", detection={"method": "script", "ref": ref})),
                                            lambda d: d["export"].update(check_command=command)))
                    status, _, err = self.export()
                    self.assertEqual(status, 0, err)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_script_outside_the_repository_does_not_count_as_the_projects_own_copy(self):
        # An absolute ref and a ref that climbs out both name a file that exists, but not one the project holds.
        with tempfile.TemporaryDirectory() as outside:
            elsewhere = Path(outside) / "check.py"
            shutil.copy(script_of("py-err-005"), elsewhere)
            refs = (str(elsewhere), os.path.relpath(elsewhere, self.root))
            for ref in refs:
                with self.subTest(ref=ref):
                    self.assertTrue((self.root / ref).is_file())  # the file is there; only its place is wrong
                    # A short command, so the ledger's 300-character limit on check_command does not depend on how long the
                    # temporary folder's path is (the absolute ref is as long as that path).
                    self.put_ledger(mutated(make_ledger(rule(id="py-err-005", detection={"method": "script", "ref": ref})),
                                            lambda d: d["export"].update(check_command="python3 check.py .")))
                    status, _, err = self.export("--write")
                    self.assertEqual(status, 1)
                    self.assertIn(f"py-err-005: enforced script check {ref} is not in the repository", err)
                    self.assertFalse(self.exists("AGENTS.md"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_accepted_enforced_script_rules_are_held_to_it(self):
        for change in ({"tier": "instructed"}, {"tier": "advisory"}, {"status": "skipped", "counts": {
                "accepted": 1, "skipped": 1, "deferred": 0, "deviations": 0}}):
            with self.subTest(change):
                self.ledger_with(check_command="ruff check src", **change)
                self.assertEqual(self.export()[0], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_exported_command_runs_in_the_repository_without_the_skill(self):
        self.copy_script()
        self.ledger_with()
        status, _, _ = self.export("--write")
        self.assertEqual(status, 0)
        text = self.read("AGENTS.md").decode()
        self.assertIn(f"run `{COMMAND}`", text)
        self.assertNotIn("assets/catalog", text)
        (self.root / "src" / "service.py").write_text(CLEAN, encoding="utf-8")
        clean = subprocess.run(COMMAND, shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertEqual((clean.returncode, clean.stdout), (0, ""), clean.stderr)
        (self.root / "src" / "service.py").write_text(PLANTED, encoding="utf-8")
        planted = subprocess.run(COMMAND, shell=True, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(planted.returncode, 1)
        self.assertTrue(planted.stdout.startswith("src/service.py:5: py-err-005: "), planted.stdout)


if __name__ == "__main__":
    unittest.main()
