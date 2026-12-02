import json
import os
import subprocess
import sys
import time
import unicodedata
import unittest

from gitrepo import RepoCase
from helpers import SCRIPTS
import _config
import inventory

LEDGER = _config.LEDGER_DIR

SENSITIVE_FILES = [
    ".env", ".env.local", "config/.env.production", "prod.env", "server.pem", "deploy.key", "id_rsa",
    ".npmrc", "credentials.json", "secrets.yaml", ".aws/credentials", "infra/terraform.tfstate",
    "prod.tfvars", "release.jks", ".netrc", "service-account-prod.json", ".ssh/config", "vendor/lib/.env",
]
CANARY = "CANARY-9f3a1c7e-never-read-me"

_opened = []
_recording = [False]


def _audit(event, args):
    if _recording[0] and event == "open" and isinstance(args[0], (str, bytes)):
        _opened.append(os.fsdecode(args[0]))


sys.addaudithook(_audit)


class Recorder:
    """Records every path Python opens while the block runs."""

    def __enter__(self):
        del _opened[:]
        _recording[0] = True
        return _opened

    def __exit__(self, *exc):
        _recording[0] = False


class SensitiveFilesAreNeverOpened(RepoCase):
    def sensitive_repo(self):
        files = {name: f"TOKEN={CANARY}\n" for name in SENSITIVE_FILES}
        files.update({"src/app.py": "x = 1\n", "README.md": "hello\n"})
        return self.repo(files)

    def test_no_sensitive_path_is_opened(self):
        root = self.sensitive_repo()
        with Recorder() as opened:
            result = inventory.collect(root)
        touched = {os.path.relpath(path, root) for path in opened if path.startswith(root)}
        self.assertIn("src/app.py", touched, "recorder must see ordinary reads")
        self.assertEqual(touched & set(SENSITIVE_FILES), set())
        self.assertEqual(result["classes"]["sensitive"], len(SENSITIVE_FILES))

    def test_command_line_output_never_carries_file_content(self):
        root = self.sensitive_repo()
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn(CANARY, out.stdout + out.stderr)

    def test_symlink_to_a_secret_is_not_followed(self):
        root = self.repo({".env": f"TOKEN={CANARY}\n", "src/app.py": "x = 1\n"}, symlinks={"src/alias.py": "../.env"})
        with Recorder() as opened:
            result = inventory.collect(root)
        self.assertFalse([p for p in opened if p.endswith(("alias.py", ".env"))], opened)
        self.assertEqual(result["classes"]["skipped"], 1)
        self.assertEqual(result["examples"]["skipped"], ["src/alias.py"])
        self.assertEqual(result["languages"]["python"]["files"], 1)

    def test_read_file_itself_refuses_sensitive_paths(self):
        root = self.repo({".env": "x\n"})
        with self.assertRaises(ValueError):
            inventory.read_file(root, ".env")

    def test_sensitive_wins_over_every_other_class(self):
        self.assertEqual(inventory.classify_path("node_modules/pkg/.env"), "sensitive")
        self.assertEqual(inventory.classify_path("tests/fixtures/id_rsa"), "sensitive")
        self.assertEqual(inventory.classify_path("dist/prod.pem"), "sensitive")

    def test_look_alike_source_files_are_not_sensitive(self):
        for name in ("src/secrets.py", "src/credentials.py", "environment.py", "keyboard.py", "key_utils.py",
                     "id_rsa.pub", "src/monkey.ts", "docs/env.md"):
            self.assertNotEqual(inventory.classify_path(name), "sensitive", name)


class PathClasses(unittest.TestCase):
    def test_classes(self):
        cases = {
            "node_modules/a/index.js": "vendored", "third_party/x.c": "vendored", "vendor/lib.go": "vendored",
            "package-lock.json": "generated", "web/pnpm-lock.yaml": "generated", "dist/app.js": "generated",
            "static/app.min.js": "generated", "api/types.pb.go": "generated", "api/x_pb2.py": "generated",
            "tests/fixtures/a.py": "fixture", "playground/app/main.ts": "fixture", "pkg/__mocks__/fs.js": "fixture",
            "tests/test_a.py": "test", "src/__tests__/a.ts": "test", "src/a.test.ts": "test", "pkg/a_test.go": "test",
            "conftest.py": "test", "src/app.py": None, "README.md": None,
        }
        for path, expected in cases.items():
            self.assertEqual(inventory.classify_path(path), expected, path)

    def test_fixture_beats_test_and_vendored_beats_generated(self):
        self.assertEqual(inventory.classify_path("tests/fixtures/dist/a.js"), "generated")
        self.assertEqual(inventory.classify_path("tests/fixtures/a.js"), "fixture")
        self.assertEqual(inventory.classify_path("node_modules/x/dist/a.js"), "vendored")


class Evidence(RepoCase):
    def test_fixtures_and_tests_do_not_count_as_evidence(self):
        files = {f"src/m{i}.py": "a = 1\nb = 2\nc = 3\n" for i in range(3)}
        files.update({f"tests/fixtures/f{i}.py": "x = 1\n" * 50 for i in range(10)})
        files.update({f"playground/p{i}.ts": "x\n" * 20 for i in range(4)})
        files["tests/test_m.py"] = "def test_a():\n    pass\n"
        result = inventory.collect(self.repo(files))
        self.assertEqual(result["languages"], {"python": {"files": 3, "lines": 9}})
        self.assertEqual(result["classes"]["fixture"], 14)
        self.assertEqual(result["classes"]["test"], 1)
        self.assertEqual(result["classes"]["source"], 3)

    def test_generated_header_in_first_512_bytes(self):
        files = {
            "gen/a.go": "// Code generated by protoc. DO NOT EDIT.\npackage a\n",
            "gen/b.ts": "/* @generated */\nexport const x = 1\n",
            "late.py": "#" * 600 + "\n# DO NOT EDIT\n",
            "plain.py": "x = 1\n",
        }
        result = inventory.collect(self.repo(files))
        self.assertEqual(result["classes"]["generated"], 2)
        self.assertEqual(result["languages"]["python"]["files"], 2)
        self.assertNotIn("go", result["languages"])

    def test_gitattributes_mark_vendored_and_generated(self):
        files = {
            ".gitattributes": "lib/** linguist-vendored\nschema.py linguist-generated\nkeep.py linguist-generated=false\n",
            "lib/a.py": "x = 1\n", "schema.py": "x = 1\n", "keep.py": "x = 1\n",
        }
        result = inventory.collect(self.repo(files))
        self.assertEqual((result["classes"]["vendored"], result["classes"]["generated"]), (1, 1))
        self.assertEqual(result["languages"]["python"]["files"], 1)

    def test_scope_limits_counts_but_not_manifests(self):
        files = {"a/x.py": "x = 1\n", "b/y.py": "y = 1\n", "pyproject.toml": "[project]\nname = 'p'\n"}
        result = inventory.collect(self.repo(files), scope="a")
        self.assertEqual(result["languages"]["python"]["files"], 1)
        self.assertEqual(result["files"], 1)
        self.assertEqual(result["package_roots"]["items"][0]["path"], ".")

    def test_too_many_files_reports_scope_plan_without_reading(self):
        root = self.repo({f"src/m{i}.py": "x = 1\n" for i in range(6)})
        with Recorder() as opened:
            result = inventory.collect(root, max_files=5)
        self.assertEqual(result["plan"], "scope")
        self.assertEqual(result["languages"]["python"], {"files": 6, "lines": None})
        self.assertFalse([p for p in opened if p.endswith("m0.py")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_default_limit_is_four_thousand_files_through_the_function_and_the_command_line(self):
        # 4000 is the limit SKILL.md and the reference name; it is written out here, not read from the code under test.
        at_limit = self.repo({f"d/f{i}.txt": "x\n" for i in range(4000)})
        over = self.repo({f"d/f{i}.txt": "x\n" for i in range(4001)})
        self.assertEqual(inventory.collect(at_limit)["plan"], "full")
        self.assertEqual(inventory.collect(over)["plan"], "scope")
        for root, plan in ((at_limit, "full"), (over, "scope")):
            done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["plan"], plan)

    def test_oversized_file_is_skipped(self):
        root = self.repo({"big.py": "x = 1\n" * 10, "ok.py": "x = 1\n"})
        original = inventory.MAX_BYTES
        inventory.MAX_BYTES = 20
        self.addCleanup(setattr, inventory, "MAX_BYTES", original)
        result = inventory.collect(root)
        self.assertEqual(result["classes"]["skipped"], 1)


class HiddenUnicode(RepoCase):
    def scan(self, files):
        return inventory.collect(self.repo(files))["hidden_unicode"]["items"]

    def test_bidi_and_zero_width_in_agent_instruction_files(self):
        flagged = self.scan({
            "AGENTS.md": "# Rules\nUse tabs\u202e and\u200b spaces\n",
            "CLAUDE.md": "clean\n",
            "pkg/CLAUDE.md": "\u2066hidden\u2069\n",
        })
        by_file = {entry["file"]: entry for entry in flagged}
        self.assertEqual(sorted(by_file), ["AGENTS.md", "pkg/CLAUDE.md"])
        agents = by_file["AGENTS.md"]
        self.assertEqual((agents["count"], agents["kinds"]), (2, ["bidi", "zero_width"]))
        self.assertEqual(agents["first"][0], {"line": 2, "col": 9, "codepoint": "U+202E", "kind": "bidi"})
        self.assertEqual(by_file["pkg/CLAUDE.md"]["kinds"], ["bidi"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_bidirectional_control_character_is_flagged_as_bidi(self):
        # The Unicode database is the oracle: its embedding, override and isolate controls (the "Trojan Source" set).
        controls = [cp for cp in range(0x110000)
                    if unicodedata.bidirectional(chr(cp)) in {"LRE", "RLE", "PDF", "LRO", "RLO", "LRI", "RLI", "FSI", "PDI"}]
        self.assertEqual(len(controls), 9)
        flagged = self.scan({f"u{cp:04x}/AGENTS.md": f"before {chr(cp)} after\n" for cp in controls})
        found = {entry["file"]: (entry["kinds"], entry["first"][0]["codepoint"]) for entry in flagged}
        self.assertEqual(found, {f"u{cp:04x}/AGENTS.md": (["bidi"], f"U+{cp:04X}") for cp in controls})

    def test_tag_characters_and_other_instruction_locations(self):
        tag = "".join(chr(0xE0000 + ord(c)) for c in "ignore")
        flagged = self.scan({
            ".cursor/rules/style.mdc": f"be nice{tag}\n",
            ".github/copilot-instructions.md": "a\u2060b\n",
            f"{LEDGER}/rules.yaml": "x: 1\u200b\n",
            ".claude/skills/s/SKILL.md": "ok\n",
        })
        kinds = {entry["file"]: entry["kinds"] for entry in flagged}
        self.assertEqual(kinds, {
            ".cursor/rules/style.mdc": ["tag"],
            ".github/copilot-instructions.md": ["zero_width"],
            f"{LEDGER}/rules.yaml": ["zero_width"],
        })

    def test_legitimate_uses_are_not_flagged(self):
        family = "\U0001F468\u200d\U0001F469\u200d\U0001F467"
        self.assertEqual(self.scan({"AGENTS.md": f"\ufeffsee {family} and \u2764\ufe0f\n"}), [])

    def test_joiner_next_to_ascii_is_flagged(self):
        self.assertEqual(self.scan({"AGENTS.md": "ig\u200dnore\n"})[0]["kinds"], ["zero_width"])

    def test_ordinary_files_are_not_scanned(self):
        self.assertEqual(self.scan({"README.md": "a\u200bb\n", "src/a.py": "x = '\u202e'\n"}), [])

    def test_oversized_instruction_file_is_reported_unscanned(self):
        original = inventory.MAX_BYTES
        inventory.MAX_BYTES = 10
        self.addCleanup(setattr, inventory, "MAX_BYTES", original)
        result = inventory.collect(self.repo({"AGENTS.md": "x" * 50 + "\u200b"}))
        self.assertEqual(result["instruction_files"]["items"], [{"path": "AGENTS.md", "scanned": False}])

    def test_output_is_ascii_so_hidden_characters_never_reach_the_terminal(self):
        root = self.repo({"AGENTS.md": "a\u202eb\n", "tests/\u202e.py": "x\n"})
        out = subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), root], capture_output=True, text=True)
        self.assertTrue(out.stdout.isascii())
        self.assertIn("U+202E", out.stdout)

    def test_hidden_characters_positions(self):
        hits = inventory.hidden_characters("ab\ncd\u200bef\n\u202e")
        self.assertEqual([(h["line"], h["col"]) for h in hits], [(2, 3), (3, 1)])


class CommandLine(RepoCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "inventory.py"), *args], capture_output=True, text=True)

    def test_prints_one_json_object(self):
        out = self.run_cli(self.repo({"a.py": "x = 1\n"}))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["languages"], {"python": {"files": 1, "lines": 1}})

    def test_not_a_git_repository_fails_with_a_message(self):
        import tempfile
        with tempfile.TemporaryDirectory() as plain:
            out = self.run_cli(plain)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("git ls-files failed", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_does_not_exist_is_refused_not_reported_as_an_empty_inventory(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        out = self.run_cli(root, "--scope", "sr")
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")
        self.assertIn("--scope sr does not exist in the repository; check the spelling", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_outside_the_repository_is_refused(self):
        root = self.repo({"src/a.py": "x = 1\n"})
        out = self.run_cli(root, "--scope", "../elsewhere")
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout, "")
        self.assertIn("--scope must be a path inside the repository", out.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_exists_is_still_counted(self):
        root = self.repo({"src/a.py": "x = 1\n", "lib/b.py": "y = 1\n"})
        out = self.run_cli(root, "--scope", "src")
        self.assertEqual(out.returncode, 0, out.stderr)
        result = json.loads(out.stdout)
        self.assertEqual((result["plan"], result["files"]), ("full", 1))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_spelling_of_the_same_directory_counts_the_same_files(self):
        # src holds one file and lib two, written here, so a scope that matched nothing or everything shows.
        root = self.repo({"src/a.py": "x = 1\n", "lib/b.py": "y = 1\n", "lib/c.py": "z = 1\n"})
        for spelling in ("src", "./src", "src/", "src/./", "lib/../src", "./src//"):
            with self.subTest(scope=spelling):
                out = self.run_cli(root, "--scope", spelling)
                self.assertEqual(out.returncode, 0, out.stderr)
                result = json.loads(out.stdout)
                self.assertEqual(result["files"], 1)
                self.assertEqual(result["languages"], {"python": {"files": 1, "lines": 1}})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_names_one_file_counts_that_file(self):
        root = self.repo({"src/a.py": "x = 1\n", "src/ab.py": "y = 1\n", "lib/b.py": "z = 1\n"})
        for spelling in ("src/a.py", "./src/a.py", "lib/../src/a.py"):
            with self.subTest(scope=spelling):
                out = self.run_cli(root, "--scope", spelling)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stdout)["files"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_scope_that_is_the_repository_itself_gives_the_same_inventory_as_no_scope(self):
        root = self.repo({"src/a.py": "x = 1\n", "lib/b.py": "y = 1\n", "lib/c.py": "z = 1\n"})
        whole = self.run_cli(root)
        self.assertEqual(whole.returncode, 0, whole.stderr)
        self.assertEqual(json.loads(whole.stdout)["files"], 3)
        for spelling in (".", "./", "src/.."):
            with self.subTest(scope=spelling):
                out = self.run_cli(root, "--scope", spelling)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stdout), json.loads(whole.stdout))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_collect_itself_reads_a_scope_the_way_the_command_line_does(self):
        root = self.repo({"src/a.py": "x = 1\n", "lib/b.py": "y = 1\n", "lib/c.py": "z = 1\n"})
        self.assertEqual(inventory.collect(root, scope="./src/")["files"], 1)
        self.assertEqual(inventory.collect(root, scope="lib/../src")["files"], 1)
        self.assertEqual(inventory.collect(root, scope="src/a.py")["files"], 1)
        self.assertEqual(inventory.collect(root, scope=".")["files"], 3)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_limit_that_is_not_a_positive_whole_number_is_refused(self):
        root = self.repo({"a.py": "x = 1\n"})
        for value in ("0", "-5", "abc", "1.5"):
            with self.subTest(max_files=value):
                out = self.run_cli(root, "--max-files", value)
                self.assertEqual(out.returncode, 2)
                self.assertEqual(out.stdout, "")
                self.assertIn("is not a positive whole number", out.stderr)
        out = self.run_cli(root, "--max-files", "1")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["plan"], "full")


class Speed(RepoCase):
    def synthetic_tree(self):
        files = {}
        for i in range(2400):
            files[f"packages/p{i % 40}/src/m{i}.ts"] = "export const x = 1\n" * 20
        for i in range(400):
            files[f"playground/app{i % 20}/f{i}.js"] = "x\n" * 10
        for i in range(100):
            files[f"node_modules/m{i}/index.js"] = "module.exports = 1\n"
        for i in range(50):
            files[f"src/generated/g{i}.ts"] = "// @generated\nexport {}\n"
        for i in range(20):
            files[f"config/e{i}/.env"] = "KEY=value\n"
        for i in range(40):
            files[f"packages/p{i}/package.json"] = json.dumps({"scripts": {"test": "vitest"}})
        files["package.json"] = json.dumps({"workspaces": ["packages/*"]})
        files["AGENTS.md"] = "rules\n"
        return files

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_three_thousand_files_cost_about_what_reading_them_costs(self):
        """A wall-clock limit failed under CPU load. The limit is now a multiple of a baseline timed
        beside it in the same process, git ls-files plus reading every file with no inventory logic,
        so a loaded machine slows both and a slow inventory (a call per file, or each file read several times) still
        fails."""
        files = self.synthetic_tree()
        root = self.repo(files)
        baselines, inventories = [], []
        for _ in range(3):  # alternate, so both see the same load
            baselines.append(self.baseline(root))
            inventories.append(self.timed(root))
        baseline, best = min(baselines), min(inventories)
        sys.stderr.write(f"\ninventory of {len(files)} files: {best:.3f} s, baseline {baseline:.3f} s\n")
        self.assertGreater(len(files), 3000)
        self.assertLess(best, self.LIMIT_TIMES_BASELINE * baseline)

    LIMIT_TIMES_BASELINE = 4  # measured 1.2 on an idle machine, up to 2.4 with 16 busy processes

    def baseline(self, root):
        start = time.perf_counter()
        for path in inventory.list_files(root):
            with open(os.path.join(root, path), "rb") as handle:
                handle.read()
        return time.perf_counter() - start

    def timed(self, root):
        start = time.perf_counter()
        result = inventory.collect(root)
        elapsed = time.perf_counter() - start
        self.assertEqual(result["package_roots"]["total"], 41)
        self.assertEqual(result["languages"]["typescript"]["files"], 2400)
        return elapsed


if __name__ == "__main__":
    unittest.main()
