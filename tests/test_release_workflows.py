"""The staged release workflows do what they declare, and stay off until the owner moves them.

Each workflow is read with a small indentation-based reader (tests/miniworkflow.py, no PyYAML) and checked for its
triggers, its permissions, its steps and every command it runs. The commands are compared with the Makefile and with
the list of allowed commands in this file. The release workflow's archive step is then run for real,
in a throwaway git repository, and the archive and its checksum are checked against plain git and plain hashing.
"""
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Iterator, List, Tuple

import miniworkflow
import releasekit
from releasekit import ACTIVE, MAKEFILE, ROOT, STAGED, WORKFLOWS, clean_env

# Assisted-by: Claude Code (agent worker), approved by the project owner

# The checkers the owner pinned for the detector comparison, and the knip the catalog reference says its fixtures were
# checked with.
PINNED = {"ruff==": "0.17.2", "ast-grep-cli==": "0.51.0", "eslint@": "10.13.0", "vulture==": "2.16", "knip@": "6.44.2"}
ALLOWED_ACTIONS = {"actions/checkout", "actions/setup-python", "actions/setup-node"}
RELEASE_STEP = "Build the archive"
# The Linux image a job runs on and the Node line it installs: the floating labels, or the image and the exact 22.x.y
# the owner pinned. Nothing else (another image, another major, a "22.x" range) is accepted.
RUNNERS = {"ubuntu-latest", "ubuntu-24.04"}
NODE_VERSION = re.compile(r"^22(\.[0-9]+\.[0-9]+)?$")


def load(name: str) -> dict:
    return miniworkflow.loads((WORKFLOWS / name).read_text(encoding="utf-8"))


def steps(workflow: dict, job: str) -> List[dict]:
    return workflow["jobs"][job]["steps"]


def run_text(workflow: dict) -> str:
    return "\n".join(step["run"] for job in workflow["jobs"].values() for step in job["steps"] if "run" in step)


def strings(node) -> Iterator[str]:
    """Every key and every text value anywhere in a parsed workflow: jobs, steps, env, with, run."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from strings(item)
    elif isinstance(node, str):
        yield node


def permission_maps(workflow: dict) -> List[Tuple[str, object]]:
    """The parsed `permissions` of the workflow and of each job that sets its own."""
    found: List[Tuple[str, object]] = [("workflow", workflow.get("permissions"))]
    found += [(f"job {name}", job["permissions"]) for name, job in workflow["jobs"].items() if "permissions" in job]
    return found


def makefile_targets() -> set:
    return set(re.findall(r"^([A-Za-z0-9_.-]+):", MAKEFILE.read_text(encoding="utf-8"), re.MULTILINE))


# The commands, besides Makefile targets, that a workflow's `run:` may use. Any other command fails the test below, so a new
# one is a decision made here, in review. Each entry is the leading words of a command.
ALLOWED_COMMANDS: List[List[str]] = [
    ["python3", "-m", "pip", "install"],   # the pinned ruff, ast-grep-cli and vulture
    ["npm", "install", "--global"],        # the pinned eslint and knip
    ["mkdir", "-p"],                       # the dist folder
    ["git", "ls-files"],                   # finds the skill folder, the one that holds SKILL.md
    ["git", "archive"],                    # the zip of the committed skill folder
    ["cd"],                                # enters dist before the checksum
    ["shasum", "-a", "256"],               # the checksum file next to the archive
    ["gh", "release", "create"],           # the release, from the archive and the checksum
    ["python3", "scripts/scan_pull_request.py"],  # the guard's scan job
    ["python3", "scripts/check_signoff.py"],      # the guard's sign-off job
    ["python3", "scripts/check_trailers.py"],     # the guard's agent-label step
]


def commands_in(text: str) -> List[List[str]]:
    """The simple commands of a `run:` script: split on newlines, `&&`, `;`, `|` and subshell parentheses."""
    found = []
    for line in text.splitlines():
        for inner in re.findall(r"\$\(([^()]*)\)", line):  # a command substitution is a command too
            found += commands_in(inner)
        for part in re.split(r"&&|\|\||;|\|", line.strip().strip("()")):
            words = shlex.split(part.strip().strip("()"), comments=True)
            while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
                words = words[1:]
            if words:
                found.append(words)
    return found


def install_arguments(commands: List[List[str]]) -> List[str]:
    """The package arguments of every parsed `python3 -m pip install` and `npm install --global` command."""
    found: List[str] = []
    for command in commands:
        if command[:4] == ["python3", "-m", "pip", "install"]:
            found += command[4:]
        elif command[:3] == ["npm", "install", "--global"]:
            found += command[3:]
    return found


class Reader(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_reader_reads_the_subset_the_workflows_use(self):
        text = (
            "# a comment\n"
            "name: demo\n"
            "on:\n"
            "  push:\n"
            "  pull_request:\n"
            "jobs:\n"
            "  one:\n"
            "    strategy:\n"
            "      matrix:\n"
            "        python-version: [\"3.9\", \"3.x\"]\n"
            "    steps:\n"
            "      - uses: actions/checkout@v4\n"
            "        with:\n"
            "          fetch-depth: 0 # keep\n"
            "      - name: Run it\n"
            "        run: |\n"
            "          make check\n"
            "\n"
            "          echo \"a: b\"\n"
            "      - run: echo done\n"
        )
        self.assertEqual(miniworkflow.loads(text), {
            "name": "demo", "on": {"push": None, "pull_request": None},
            "jobs": {"one": {"strategy": {"matrix": {"python-version": ["3.9", "3.x"]}}, "steps": [
                {"uses": "actions/checkout@v4", "with": {"fetch-depth": "0"}},
                {"name": "Run it", "run": "make check\n\necho \"a: b\"\n"},
                {"run": "echo done"}]}}})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_text_outside_the_subset_is_refused_with_a_line_number(self):
        for text, line in (("a: &anchor x\n", 1), ("a:\n\tb: 1\n", 2), ("a: 1\na: 2\n", 2), ("a: [x\n", 1), ("a: {b: 1}\n", 1)):
            with self.subTest(text):
                with self.assertRaisesRegex(ValueError, f"line {line}"):
                    miniworkflow.loads(text)


class Staged(unittest.TestCase):
    """Staged means off: the workflows are not where GitHub reads them, and the repository still says CI is absent. The
    move and the declaration change together, and these tests hold either state, never a mixture."""

    def declares_no_ci(self) -> bool:
        config = miniworkflow.loads((ROOT / ".no-mistakes.yaml").read_text(encoding="utf-8"))
        return isinstance(config, dict) and config.get("no_ci") == "true"

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_workflows_are_in_exactly_one_place(self):
        staged = {p.name for p in STAGED.glob("*.yml")} if STAGED.is_dir() else set()
        active = {p.name for p in ACTIVE.glob("*.yml")} if ACTIVE.is_dir() else set()
        every = {"ci.yml", "guard.yml", "release.yml"}
        self.assertTrue(staged == every and not active or active == every and not staged,
                        f"staged {sorted(staged)}, active {sorted(active)}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_while_they_are_staged_nothing_runs_and_the_repository_says_ci_is_absent(self):
        if not STAGED.is_dir():
            self.skipTest("the workflows have been moved into place")
        self.assertFalse(ACTIVE.is_dir() and any(ACTIVE.iterdir()), "a workflow under .github/workflows would run before the owner moves it")
        self.assertTrue(self.declares_no_ci())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_once_they_are_moved_the_repository_no_longer_says_ci_is_absent(self):
        if STAGED.is_dir():
            self.skipTest("the workflows are still staged")
        self.assertFalse(self.declares_no_ci(), "the workflows are active, so no_ci: true must be gone")


class CiWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ci = load("ci.yml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_runs_on_push_and_on_pull_request(self):
        self.assertEqual(set(self.ci["on"]), {"push", "pull_request"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_can_only_read_the_repository(self):
        self.assertEqual(self.ci["permissions"], {"contents": "read"})
        for name, job in self.ci["jobs"].items():
            self.assertNotIn("permissions", job, f"job {name} must not widen the permissions")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_runs_on_the_minimum_supported_python_and_the_latest_one(self):
        contributing = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        floor = re.search(r"Python (\d+\.\d+) or newer", contributing).group(1)
        matrix = self.ci["jobs"]["check"]["strategy"]["matrix"]["python-version"]
        self.assertEqual(matrix, [floor, "3.x"])
        setup = [s for s in steps(self.ci, "check") if s.get("uses", "").startswith("actions/setup-python@")]
        self.assertEqual([s["with"]["python-version"] for s in setup], ["${{ matrix.python-version }}"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_checkout_leaves_no_token_behind(self):
        checkout = [s for s in steps(self.ci, "check") if s.get("uses", "").startswith("actions/checkout@")]
        self.assertEqual([c["with"] for c in checkout], [{"persist-credentials": "false"}])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_installs_each_checker_at_its_pinned_version_and_runs_make_check_with_the_tools_required(self):
        commands = commands_in(run_text(self.ci))
        self.assertEqual(sorted(install_arguments(commands)), sorted(prefix + version for prefix, version in PINNED.items()),
                         "each checker is installed once, by an install command, at its pinned version, and nothing else is")
        self.assertIn(["make", "check", "REQUIRE_TOOLS=1"], commands)
        self.assertEqual(commands_in(steps(self.ci, "check")[-1]["run"]), [["make", "check", "REQUIRE_TOOLS=1"]], "the check is the last step")


class ReleaseWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.release = load("release.yml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_runs_on_a_version_tag_and_nothing_else(self):
        self.assertEqual(set(self.release["on"]), {"push"})
        self.assertEqual(set(self.release["on"]["push"]), {"tags"})
        patterns = self.release["on"]["push"]["tags"]
        self.assertEqual(patterns, ["v[0-9]+.[0-9]+.[0-9]+"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_checks_run_with_read_access_and_only_the_release_job_can_write(self):
        self.assertEqual(self.release["permissions"], {"contents": "read"})
        jobs = self.release["jobs"]
        self.assertEqual(set(jobs), {"check", "release"})
        self.assertNotIn("permissions", jobs["check"])
        self.assertEqual(jobs["release"]["permissions"], {"contents": "write"})
        self.assertEqual(jobs["release"]["needs"], "check")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_check_job_runs_the_same_checks_as_the_ci_workflow(self):
        ci_text = run_text(load("ci.yml"))
        check = "\n".join(step["run"] for step in steps(self.release, "check") if "run" in step)
        self.assertEqual([c for c in commands_in(check)], [c for c in commands_in(ci_text)])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_release_job_builds_the_archive_writes_a_checksum_and_creates_the_release_with_the_built_in_token(self):
        names = [s.get("name") for s in steps(self.release, "release")]
        self.assertEqual(names, [None, RELEASE_STEP, "Create the release"])
        create = [s for s in steps(self.release, "release") if s.get("name") == "Create the release"][0]
        self.assertEqual(create["env"], {"GH_TOKEN": "${{ github.token }}"})
        self.assertEqual(commands_in(create["run"]), [["gh", "release", "create", "${GITHUB_REF_NAME}", "dist/*", "--title",
                                                       "${GITHUB_REF_NAME}", "--generate-notes"]])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_release_job_does_not_leave_a_token_in_the_checkout(self):
        for job in ("check", "release"):
            checkout = [s for s in steps(self.release, job) if s.get("uses", "").startswith("actions/checkout@")][0]
            self.assertEqual(checkout["with"], {"persist-credentials": "false"}, job)


class BothWorkflows(unittest.TestCase):
    """The rules every staged workflow keeps, the pull-request guard included."""
    NAMES = ("ci.yml", "guard.yml", "release.yml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_job_runs_on_the_floating_or_the_pinned_linux_image_and_all_of_them_on_the_same_one(self):
        images = {(name, job): spec["runs-on"] for name in self.NAMES for job, spec in load(name)["jobs"].items()}
        self.assertEqual(len(images), 5)  # ci: 1 job, guard: 2, release: 2
        for where, image in images.items():
            self.assertIn(image, RUNNERS, f"{where} runs on {image}")
        self.assertEqual(len(set(images.values())), 1, images)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_node_is_the_22_line_floating_or_one_exact_patch_and_the_same_in_every_job(self):
        versions = [(name, step["with"]["node-version"]) for name in self.NAMES for job in load(name)["jobs"]
                    for step in steps(load(name), job) if step.get("uses", "").startswith("actions/setup-node@")]
        self.assertEqual(len(versions), 2)
        for where, version in versions:
            self.assertRegex(version, NODE_VERSION, f"{where} installs Node {version}")
        self.assertEqual(len({version for _, version in versions}), 1, versions)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    # judged on the parsed workflow: a mention of "secrets" in any key or value, the set of triggers, and each permissions
    # mapping (a scalar such as write-all is not a mapping; id-token is a key the mapping must not have)
    def test_no_workflow_refers_to_a_secret_or_to_a_trigger_that_runs_foreign_code_with_write_access(self):
        for name in self.NAMES:
            workflow = load(name)
            with self.subTest(name):
                self.assertEqual([t for t in strings(workflow) if "secrets" in t.lower()], [])
                self.assertEqual(set(workflow["on"]) & {"pull_request_target", "workflow_run"}, set())
                for scope, permissions in permission_maps(workflow):
                    self.assertIsInstance(permissions, dict, scope)
                    self.assertEqual(set(permissions) - {"contents"}, set(), scope)
                    self.assertIn(permissions["contents"], {"read", "write"}, scope)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_third_party_action_is_an_allowed_one_and_is_pinned_by_a_tag_or_a_commit(self):
        for name in self.NAMES:
            workflow = load(name)
            for job in workflow["jobs"].values():
                for step in job["steps"]:
                    if "uses" in step:
                        action, _, ref = step["uses"].partition("@")
                        self.assertIn(action, ALLOWED_ACTIONS)
                        self.assertRegex(ref, r"^(v\d+|[0-9a-f]{40})$", step["uses"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_command_a_workflow_runs_is_a_make_target_or_an_allowed_command(self):
        targets = makefile_targets()
        documented = ALLOWED_COMMANDS
        scripts = "\n".join(run_text(load(name)) for name in self.NAMES)  # raw text: a command inside $( ) with parentheses is not parsed
        for allowed in documented:
            self.assertIn(" ".join(allowed), scripts, f"{allowed} is allowed but no workflow runs it")
        for name in self.NAMES:
            for command in commands_in(run_text(load(name))):
                with self.subTest(f"{name}: {' '.join(command)}"):
                    if command[0] == "make":
                        self.assertTrue([w for w in command[1:] if "=" not in w], "make names a target")
                        for word in command[1:]:
                            if "=" not in word:
                                self.assertIn(word, targets)
                    else:
                        self.assertTrue(any(command[: len(d)] == d for d in documented),
                                        f"{command[:3]} is not an allowed command")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_make_target_a_workflow_names_exists_and_check_runs_the_suite(self):
        self.assertIn("check", makefile_targets())
        done = subprocess.run(["make", "-n", "-C", str(ROOT), "check", "REQUIRE_TOOLS=1"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("tests/run_suite.py", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_run_step_never_puts_an_expression_into_a_shell_script(self):
        for name in self.NAMES:
            workflow = load(name)
            for job in workflow["jobs"].values():
                for step in job["steps"]:
                    for command in commands_in(step.get("run", "")):
                        for word in command:
                            self.assertNotIn("${{", word, "pass values through env, not into the script text")


class Archive(unittest.TestCase):
    """The release job's archive step, run for real in a throwaway repository."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name) / "repo"
        self.repo = releasekit.Repo(self.dir)
        skill = next(ROOT.glob("*/SKILL.md")).parent
        shutil.copytree(skill, self.dir / skill.name, ignore=shutil.ignore_patterns("__pycache__"))
        self.repo.write("README.md", "outside the skill folder\n")
        self.repo.commit("release content")
        self.skill = skill.name

    def run_step(self, script: str, tag: str = "v9.9.9"):
        env = clean_env(GITHUB_REF_NAME=tag)
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=self.dir,
                              capture_output=True, text=True, env=env)

    def build_step(self) -> str:
        release = load("release.yml")
        return [s for s in steps(release, "release") if s.get("name") == RELEASE_STEP][0]["run"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_archive_holds_exactly_the_files_git_tracks_in_the_skill_folder_and_the_checksum_verifies(self):
        done = self.run_step(self.build_step())
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        dist = self.dir / "dist"
        self.assertEqual(sorted(p.name for p in dist.iterdir()), [f"{self.skill}-v9.9.9.zip", f"{self.skill}-v9.9.9.zip.sha256"])
        archive = dist / f"{self.skill}-v9.9.9.zip"
        tracked = set(self.repo.git("ls-files", self.skill).split("\n")) - {""}
        with zipfile.ZipFile(archive) as bundle:
            members = {n for n in bundle.namelist() if not n.endswith("/")}
            self.assertEqual(members, tracked)
            for name in tracked:
                self.assertEqual(bundle.read(name), (self.dir / name).read_bytes(), name)
        self.assertNotIn("README.md", members, "only the skill folder goes in the archive")
        recorded = (dist / f"{self.skill}-v9.9.9.zip.sha256").read_text(encoding="utf-8").split()
        self.assertEqual(recorded, [hashlib.sha256(archive.read_bytes()).hexdigest(), archive.name])
        check = subprocess.run(["shasum", "-a", "256", "-c", archive.name + ".sha256"], cwd=dist, capture_output=True, text=True)
        self.assertEqual((check.returncode, check.stdout.strip()), (0, f"{archive.name}: OK"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_changed_archive_fails_its_checksum(self):
        self.run_step(self.build_step())
        dist = self.dir / "dist"
        archive = dist / f"{self.skill}-v9.9.9.zip"
        archive.write_bytes(archive.read_bytes() + b"x")
        check = subprocess.run(["shasum", "-a", "256", "-c", archive.name + ".sha256"], cwd=dist, capture_output=True, text=True)
        self.assertNotEqual(check.returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_archive_is_named_by_the_tag(self):
        done = self.run_step(self.build_step(), tag="v1.2.3")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.dir / "dist" / f"{self.skill}-v1.2.3.zip").is_file())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_dirty_working_tree_does_not_change_what_is_archived(self):
        (self.dir / self.skill / "SKILL.md").write_text("uncommitted edit\n", encoding="utf-8")
        done = self.run_step(self.build_step())
        self.assertEqual(done.returncode, 0, done.stderr)
        with zipfile.ZipFile(self.dir / "dist" / f"{self.skill}-v9.9.9.zip") as bundle:
            committed = self.repo.git("show", f"HEAD:{self.skill}/SKILL.md")
            self.assertEqual(bundle.read(f"{self.skill}/SKILL.md").decode("utf-8"), committed)


if __name__ == "__main__":
    unittest.main()
