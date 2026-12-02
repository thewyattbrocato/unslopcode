"""The counts file carries nothing but counts, whatever the repository and the ledger hold.

A real git repository and a real ledger are planted with hostile names: a repository folder and a path with a user
name, an author, a branch, a remote address, free text that holds a path, a custom rule id, a waiver owner. The
oracle is a byte search of the written file and of the dry-run output for every planted string, case-insensitive and
in the common encodings, plus a check that the parsed file has only the allowed keys and catalog rule ids. A control
proves the byte search finds a planted string in each encoding, so it cannot pass by looking nowhere.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import base64
import json
import re
import subprocess
import unittest
import urllib.parse
from pathlib import Path

import helpers  # noqa: F401  (puts the skill's scripts on sys.path)
import _config
import ledger
from exportcli import CliCase, instructed
from helpers import SKILL
from samples import counts

DEFAULT_OUT = f"{_config.LEDGER_DIR}/counts.json"
USER = "jdoe-hostile"
REPO_NAME = "acme-secret-repo"
AUTHOR = "Zelda Quokkafarm"
EMAIL = "zelda.quokkafarm@hostile-mail.example"
BRANCH = "feature/hostile-branch-quokka"
REMOTE = "https://git.hostile-host.example/hostile-org/acme-secret-repo.git"
CUSTOM_ID = "acme-billing-001"
OTHER_CUSTOM_ID = "zeta-orders-001"
NOTE_PATH = "/home/jdoe-hostile/secrets/billing_keys.py"
NOTE = f"decided in {NOTE_PATH} after the Quokkafarm incident"
DEVIATION = "we keep src/hostile_module/legacy.py exactly as it is"
WAIVER_OWNER = "Waiver Person Quokkafarm"
CHECK_SCRIPT = "hostile-check-script"
SCOPE_PATH = "src/hostile-scope-dir/**"
TITLE = "Hostile Title Quokkafarm"
INSTRUCTION = "Never edit hostile_secret_file.py by hand."
SOURCE_NOTE = "Read at https://hostile-source.example/quokkafarm"

PLANTED = [
    USER, REPO_NAME, AUTHOR, "quokkafarm", EMAIL, "hostile-mail.example", BRANCH, "hostile-branch", REMOTE,
    "hostile-host.example", "hostile-org", CUSTOM_ID, "acme-billing", OTHER_CUSTOM_ID, "zeta-orders", NOTE_PATH,
    "billing_keys", NOTE, DEVIATION, "hostile_module", WAIVER_OWNER, CHECK_SCRIPT, SCOPE_PATH, "hostile-scope-dir",
    TITLE, INSTRUCTION, "hostile_secret_file", SOURCE_NOTE, "hostile-source",
]


def encodings(text: str) -> list:
    """The ways a string could sit in a file: plain, UTF-16 and UTF-32 either way round, base64 at each of the three
    byte alignments, hex, percent-encoded and as JSON \\u escapes. All lower-cased, to be compared with a lower-cased file."""
    raw = text.encode("utf-8")
    forms = [raw, text.encode("utf-16-le"), text.encode("utf-16-be"), text.encode("utf-32-le"), text.encode("utf-32-be")]
    for shift in range(3):
        encoded = base64.b64encode(b"x" * shift + raw)
        forms += [encoded, base64.urlsafe_b64encode(b"x" * shift + raw)]
        # the part of the encoding that does not depend on the bytes before the string
        forms += [encoded[4:-4] if len(encoded) > 12 else encoded]
    forms += [raw.hex().encode(), urllib.parse.quote(text, safe="").encode(), "".join(f"\\u{ord(c):04x}" for c in text).encode()]
    return [form.lower() for form in forms if form]


def leaked(blob: bytes) -> list:
    haystack = blob.lower()
    return [(planted, form) for planted in PLANTED for form in encodings(planted) if form in haystack]


def catalog_ids() -> set:
    found = set()
    for path in (SKILL / "assets" / "catalog").glob("*.yaml"):
        found |= set(re.findall(r"^\s*(?:-\s+)?id:\s+(\S+)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE))
    return found


class OracleControl(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_byte_search_finds_every_planted_string_in_every_encoding(self):
        for planted in PLANTED:
            for index, form in enumerate(encodings(planted)):
                with self.subTest(planted=planted, form=index):
                    blob = b"\x00 some bytes " + form.upper() + b" more \xff"
                    self.assertTrue(leaked(blob), "the search missed a planted string")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_byte_search_finds_a_planted_string_in_a_file_that_holds_it_in_json(self):
        for planted in (REPO_NAME, NOTE_PATH, CUSTOM_ID, EMAIL):
            blob = json.dumps({"rules": [{"id": "py-dead-001", "note": planted}]}, indent=2).encode()
            self.assertTrue(leaked(blob), planted)
        self.assertEqual(leaked(json.dumps({"rules": [{"id": "py-dead-001", "accepted": 2}]}).encode()), [])


class HostileRepository(CliCase):
    def setUp(self):
        super().setUp()
        self.home = self.scratch / "home" / USER
        self.root = self.home / "work" / REPO_NAME
        (self.root / "src" / "hostile-scope-dir").mkdir(parents=True)
        (self.root / "src" / "hostile-scope-dir" / "hostile_secret_file.py").write_text("x = 1\n")
        git = lambda *args: subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)
        git("init", "-q")
        git("config", "user.name", AUTHOR)
        git("config", "user.email", EMAIL)
        git("checkout", "-q", "-b", BRANCH)
        git("remote", "add", "origin", REMOTE)
        git("add", "-A")
        git("commit", "-q", "-m", f"first commit by {AUTHOR} in {REPO_NAME}")
        self.environment = {"HOME": str(self.home), "USER": USER, "LOGNAME": USER, "GIT_AUTHOR_NAME": AUTHOR, "GIT_AUTHOR_EMAIL": EMAIL}
        self.plant_decisions()

    def plant_decisions(self):
        file = str(self.root / ledger.DEFAULT_FILE)
        catalog = SKILL / "assets" / "catalog"
        steps = [
            ("py-dead-001", "accepted", "--from-catalog", str(catalog / "python.yaml"), "--tier", "instructed", "--baseline", "3", "--note", NOTE),
            ("py-dead-001", "deferred", "--revisit-after", "2027-02-01", "--note", NOTE),
            ("py-sql-001", "skipped", "--from-catalog", str(catalog / "python.yaml"), "--tier", "instructed", "--baseline", "1", "--note", NOTE, "--deviation", DEVIATION),
            ("agent-test-001", "skipped", "--from-catalog", str(catalog / "llm-review.yaml"), "--tier", "advisory", "--note", NOTE),
        ]
        for rule_id, status, *rest in steps:
            done = self.cli("ledger.py", "--file", file, "set", rule_id, status, "--date", "2026-11-10", *rest)
            self.assertEqual(done.returncode, 0, done.stderr)
        data = ledger.load_valid(Path(file))
        custom = instructed(
            CUSTOM_ID, INSTRUCTION, title=TITLE, counts=counts(accepted=3, skipped=2, deviations=1),
            scope={"paths": [SCOPE_PATH], "exclude": ["src/hostile-excluded/**"], "languages": ["python"]},
            sources=[{"kind": "doc", "ref": "Hostile source", "url": "https://hostile-source.example/quokkafarm", "note": SOURCE_NOTE}],
            decision={"date": "2026-11-10", "note": NOTE},
            waiver={"owner": WAIVER_OWNER, "reason": f"owner approved in {NOTE_PATH}", "expiry": "2027-12-31"},
            history=[
                {"date": "2026-11-08", "summary": "added as accepted"},
                {"date": "2026-11-09", "summary": "status accepted -> skipped (deviation)"},
                {"date": "2026-11-10", "summary": "status skipped (deviation) -> accepted"},
                {"date": "2026-11-11", "summary": "status accepted -> skipped"},
                {"date": "2026-11-12", "summary": "status skipped -> accepted"},
            ],
        )
        custom["detection"] = {"method": "script", "ref": f"{_config.LEDGER_DIR}/checks/{CHECK_SCRIPT}.py"}
        second = instructed(OTHER_CUSTOM_ID, INSTRUCTION, counts=counts(accepted=1), decision={"date": "2026-11-10", "note": NOTE})
        data["rules"] += [custom, second]
        data["export"]["check_command"] = f"python3 {_config.LEDGER_DIR}/checks/{CHECK_SCRIPT}.py {REPO_NAME}"
        ledger.save(Path(file), data)

    def counts(self, *args):
        return self.cli("export_counts.py", "--repo", str(self.root), "--date", "2026-11-19", *args, env=self.environment, cwd=self.root)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_planted_names_are_in_the_repository_and_the_ledger(self):
        """The control for the fixture: every kind of hostile text is really there to leak."""
        ledger_text = self.read(str(ledger.DEFAULT_FILE)).decode()
        for planted in (NOTE, DEVIATION, WAIVER_OWNER, CUSTOM_ID, OTHER_CUSTOM_ID, TITLE, SCOPE_PATH, CHECK_SCRIPT, REPO_NAME):
            self.assertIn(planted, ledger_text)
        config = (self.root / ".git" / "config").read_text()
        self.assertIn(REMOTE, config)
        self.assertIn(AUTHOR, config)
        self.assertEqual(subprocess.run(["git", "-C", str(self.root), "branch", "--show-current"], capture_output=True, text=True).stdout.strip(), BRANCH)
        self.assertIn(USER, str(self.root))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_planted_string_is_in_the_written_file_in_any_encoding(self):
        done = self.counts("--write")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(leaked(self.read(DEFAULT_OUT)), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_planted_string_is_in_the_dry_run_output(self):
        done = self.counts()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout)
        self.assertEqual(leaked(done.stdout), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_planted_string_is_in_a_file_written_with_out(self):
        target = self.root / "elsewhere.json"
        done = self.counts("--write", "--out", str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(leaked(target.read_bytes()), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_planted_ledger_text_is_on_any_stream_of_a_dry_run_a_write_or_a_write_with_out(self):
        """Stdout and stderr too, not only the file. The two names that are part of the folder path are left out of the
        search on purpose: the command says where it wrote, and that path holds the user's folder names."""
        inside_the_path = {USER, REPO_NAME}
        wanted = [planted for planted in PLANTED if planted not in inside_the_path]
        for args in ((), ("--write",), ("--write", "--out", str(self.root / "shared.json"))):
            with self.subTest(args):
                done = self.counts(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
                everything = (done.stdout + b"\n" + done.stderr).lower()
                found = [(planted, form) for planted in wanted for form in encodings(planted) if form in everything]
                self.assertEqual(found, [])
                self.assertTrue(done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_control_the_path_the_command_prints_does_hold_the_folder_names(self):
        done = self.counts("--write")
        self.assertIn(str(self.root).encode(), done.stdout)
        self.assertTrue(leaked(done.stdout), "the two names in the path are in what a --write prints; the README says so")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_file_has_only_the_allowed_keys_and_catalog_rule_ids(self):
        self.counts("--write")
        data = json.loads(self.read(DEFAULT_OUT))
        self.assertEqual(set(data), {"catalog_version", "counts_format", "exported", "ledger_schema", "other_rules", "rules"})
        self.assertEqual(set(data["other_rules"]), {"accepted", "deferred", "deviations", "rules", "skipped"})
        self.assertEqual({row["id"] for row in data["rules"]}, {"agent-test-001", "py-dead-001", "py-sql-001"})
        self.assertLessEqual({row["id"] for row in data["rules"]}, catalog_ids())
        for row in data["rules"]:
            self.assertEqual(set(row), {"accepted", "deferred", "deviations", "id", "skipped"})
            self.assertTrue(all(isinstance(row[key], int) and not isinstance(row[key], bool) for key in row if key != "id"))
        self.assertEqual(data["other_rules"], {"rules": 2, "accepted": 4, "skipped": 2, "deferred": 0, "deviations": 1})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counts_of_the_planted_decisions_are_right(self):
        self.counts("--write")
        rows = {row["id"]: row for row in json.loads(self.read(DEFAULT_OUT))["rules"]}
        self.assertEqual((rows["py-dead-001"]["accepted"], rows["py-dead-001"]["deferred"]), (1, 1))
        self.assertEqual((rows["py-sql-001"]["skipped"], rows["py-sql-001"]["deviations"]), (1, 1))
        self.assertEqual((rows["agent-test-001"]["skipped"], rows["agent-test-001"]["deviations"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
