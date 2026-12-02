"""The staged pull-request guard: its workflow file, its two jobs run for real, the pull request template and SECURITY.md.

The workflow is read with the small reader in tests/miniworkflow.py. Each job's own `run:` text is then executed in a
scratch git repository that holds the guard scripts, with the environment the workflow would build from a pull request
event, so what is judged is what the job would do: a planted hit stops the scan job, a missing sign-off stops the
sign-off job, and the private address of the account that owns the repository is let through.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path
from typing import Dict

import miniworkflow
from guardkit import CASEY, HOME_PATH, OWNER, OWNER_LOGIN, PullRequest, owner_private_address
from releasekit import ROOT, STAGED, WORKFLOWS, ScratchCase, clean_env

GUARD = "guard.yml"
TEMPLATE_STAGED = ROOT / "release" / "pull_request_template.md"
TEMPLATE_ACTIVE = ROOT / ".github" / "pull_request_template.md"
SECURITY = ROOT / "SECURITY.md"
EMAIL = re.compile(r"[^\s@<>()\[\]]+@[^\s@<>()\[\]]+")


def guard() -> dict:
    return miniworkflow.loads((WORKFLOWS / GUARD).read_text(encoding="utf-8"))


def step_with_run(job: str, needle: str) -> dict:
    found = [s for s in guard()["jobs"][job]["steps"] if needle in s.get("run", "")]
    assert len(found) == 1, f"{job}: expected one step that runs {needle}"
    return found[0]


def event_environment(step: dict, pull: PullRequest, title: str = "", body: str = "") -> Dict[str, str]:
    """The `env` of a step with each `${{ ... }}` resolved against a made-up pull request event and repository, which is
    how GitHub fills it, so the test needs no knowledge of what the workflow named its variables. An expression that is
    not one of the event's pull request fields or the repository owner is refused."""
    known = {"github.event.pull_request.base.sha": pull.base, "github.event.pull_request.head.sha": pull.head(),
             "github.event.pull_request.title": title, "github.event.pull_request.body": body,
             "github.repository_owner": OWNER_LOGIN}
    resolved = {}
    for name, value in (step.get("env") or {}).items():
        match = re.fullmatch(r"\$\{\{ ([a-z_.]+) \}\}", value)
        if not match or match.group(1) not in known:
            raise AssertionError(f"{name}: {value} is not a field of the pull request event or the repository owner")
        resolved[name] = known[match.group(1)]
    return resolved


class Staged(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_template_is_in_exactly_one_place_and_never_under_github_while_staged(self):
        staged, active = TEMPLATE_STAGED.is_file(), TEMPLATE_ACTIVE.is_file()
        self.assertTrue(staged != active, f"staged {staged}, active {active}")
        if STAGED.is_dir():
            self.assertFalse((ROOT / ".github").exists(), "nothing under .github while the guard is staged")


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.guard = guard()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_has_a_scan_job_and_a_sign_off_job_and_nothing_else(self):
        self.assertEqual(set(self.guard["jobs"]), {"scan", "sign-off"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_runs_on_pull_requests_only_and_again_when_the_title_or_body_change(self):
        self.assertEqual(set(self.guard["on"]), {"pull_request"})
        self.assertEqual(set(self.guard["on"]["pull_request"]["types"]), {"opened", "synchronize", "reopened", "edited"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_can_only_read_the_repository_and_no_job_widens_that(self):
        self.assertEqual(self.guard["permissions"], {"contents": "read"})
        for name, job in self.guard["jobs"].items():
            self.assertNotIn("permissions", job, name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_job_runs_on_the_pinned_linux_image_with_a_time_limit(self):
        for name, job in self.guard["jobs"].items():
            self.assertEqual(job["runs-on"], "ubuntu-24.04", name)
            self.assertRegex(job["timeout-minutes"], r"^[1-9][0-9]?$", name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_job_runs_on_the_minimum_supported_python(self):
        floor = re.search(r"Python (\d+\.\d+) or newer", (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")).group(1)
        for name, job in self.guard["jobs"].items():
            setup = [s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python@")]
            self.assertEqual([s["with"]["python-version"] for s in setup], [floor], name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_checkout_has_the_history_it_needs_and_leaves_no_token_behind(self):
        for name, job in self.guard["jobs"].items():
            checkout = [s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout@")]
            self.assertEqual([c["with"] for c in checkout], [{"fetch-depth": "0", "persist-credentials": "false"}], name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_jobs_run_the_two_guard_scripts_and_use_no_private_patterns_file(self):
        scan_words = " ".join(s.get("run", "") for s in self.guard["jobs"]["scan"]["steps"]).split()
        self.assertIn("scripts/scan_pull_request.py", scan_words)
        self.assertNotIn("--patterns-file", scan_words, "private terms cannot be on the runner, so the job runs without them")
        signoff_words = " ".join(s.get("run", "") for s in self.guard["jobs"]["sign-off"]["steps"]).split()
        self.assertIn("scripts/check_signoff.py", signoff_words)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_pull_request_values_reach_the_scripts_through_the_environment(self):
        for job, needle in (("scan", "scan_pull_request.py"), ("sign-off", "check_signoff.py")):
            step = step_with_run(job, needle)
            fields = set(step["env"].values())
            self.assertLessEqual({"${{ github.event.pull_request.base.sha }}", "${{ github.event.pull_request.head.sha }}",
                                  "${{ github.repository_owner }}"}, fields, job)
        scan_fields = set(step_with_run("scan", "scan_pull_request.py")["env"].values())
        self.assertLessEqual({"${{ github.event.pull_request.title }}", "${{ github.event.pull_request.body }}"}, scan_fields)


class RunTheJobs(ScratchCase):
    """Each job's own command, run in a scratch pull request that holds the guard scripts."""

    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name, with_scripts=True)

    def run_job(self, job: str, needle: str, pull: PullRequest, title: str = "", body: str = ""):
        step = step_with_run(job, needle)
        env = clean_env(**event_environment(step, pull, title, body))
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=pull.dir,
                              capture_output=True, text=True, env=env)

    def scan(self, pull: PullRequest, **text: str):
        return self.run_job("scan", "scan_pull_request.py", pull, **text)

    def signoff(self, pull: PullRequest):
        return self.run_job("sign-off", "check_signoff.py", pull)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_scan_job_passes_a_clean_pull_request_and_stops_one_with_a_planted_hit(self):
        clean = self.pull("clean")
        clean.commit("add a note", files={"docs/note.md": "nothing private\n"}, signoff=True)
        done = self.scan(clean)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        planted = self.pull("planted")
        planted.commit("add a note", files={"docs/note.md": f"see {HOME_PATH}\n"}, signoff=True)
        done = self.scan(planted)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertNotIn(HOME_PATH, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_scan_job_reads_the_title_and_the_body_of_the_pull_request(self):
        for field in ("title", "body"):
            with self.subTest(field):
                pull = self.pull(f"text-{field}")
                pull.commit("add a note", signoff=True)
                done = self.scan(pull, **{field: f"as seen in {HOME_PATH}"})
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_scan_job_lets_the_private_address_of_the_repository_owner_through_in_a_changed_file_and_no_other(self):
        pull = self.pull("owner")
        pull.commit("name the maintainer", files={"docs/maintainers.md": f"maintainer: {owner_private_address()}\n"}, signoff=True)
        done = self.scan(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        other = self.pull("other")
        other.commit("name someone", files={"docs/maintainers.md": f"someone: {owner_private_address('mallory-mal')}\n"}, signoff=True)
        self.assertEqual(self.scan(other).returncode, 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_sign_off_job_passes_a_signed_commit_and_stops_an_unsigned_one(self):
        good = self.pull("good")
        good.commit("signed", signoff=True)
        done = self.signoff(good)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        bad = self.pull("bad")
        sha = bad.commit("unsigned")
        done = self.signoff(bad)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_sign_off_job_stops_a_commit_signed_by_someone_else(self):
        pull = self.pull()
        sha = pull.commit("written by Dana, signed by Casey", author=("Dana Dev", "dana@example.test"), committer=CASEY, signoff=True)
        done = self.signoff(pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_sign_off_job_lets_the_private_address_of_the_repository_owner_through_unsigned_and_nobody_else(self):
        owner = self.pull("owner")
        owner.commit("the owner's own work", author=(OWNER[0], owner_private_address()))
        done = self.signoff(owner)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        other = self.pull("other")
        sha = other.commit("an unsigned commit by a stand-in", author=OWNER)
        done = self.signoff(other)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(sha[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_jobs_change_nothing_in_the_repository(self):
        pull = self.pull()
        pull.commit("unsigned, with a hit", files={"docs/note.md": f"see {HOME_PATH}\n"})
        before, refs = pull.untouched(), pull.repo.refs()
        self.scan(pull)
        self.signoff(pull)
        self.assertEqual((pull.untouched(), pull.repo.refs()), (before, refs))


class PublishedFiles(ScratchCase):
    """The template and the security policy are text people read; what can be judged by running something is that the
    guard's own scan accepts them, so a pull request that adds them, or opens with the template as its body, passes."""

    def pull(self) -> PullRequest:
        return PullRequest(self.tmp / "pr", with_scripts=True)

    def template(self) -> Path:
        return TEMPLATE_STAGED if TEMPLATE_STAGED.is_file() else TEMPLATE_ACTIVE

    def scan(self, pull: PullRequest, body: str = ""):
        step = step_with_run("scan", "scan_pull_request.py")
        env = clean_env(**event_environment(step, pull, body=body))
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]], cwd=pull.dir,
                              capture_output=True, text=True, env=env)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pull_request_opened_with_the_template_as_its_body_passes_the_scan(self):
        pull = self.pull()
        pull.commit("add a note", signoff=True)
        done = self.scan(pull, body=self.template().read_text(encoding="utf-8"))
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_security_policy_is_at_the_root_and_a_pull_request_that_adds_it_passes_the_scan_and_holds_no_address(self):
        text = SECURITY.read_text(encoding="utf-8")
        pull = self.pull()
        pull.commit("add the policy", files={"SECURITY.md": text}, signoff=True)
        done = self.scan(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)
        self.assertEqual(EMAIL.findall(text), [], "reports go through the platform's private reporting, not an address")


if __name__ == "__main__":
    unittest.main()
