"""The label check, run as a command against real scratch git repositories.

Each case builds a pull request with plain git, then runs scripts/check_trailers.py on the range. The expected verdict and the
commits or files it must name come from how the scenario was built, never from the script.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import unittest

import guardkit
from guardkit import PullRequest, run_script
from releasekit import ScratchCase, ROOT

TRAILERS = ROOT / "scripts" / "check_trailers.py"
GOOD = "Assisted-by: Claude Code, approved by Casey Clean"


def run_trailers(pull: PullRequest):
    return run_script(TRAILERS, "--repo", str(pull.dir), "--base", pull.base, "--head", pull.head())


class Labels(ScratchCase):
    def pull(self, name: str = "pr") -> PullRequest:
        return PullRequest(self.tmp / name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_well_formed_trailer_and_a_commit_with_none_pass(self):
        pull = self.pull()
        pull.commit(f"add a rule\n\n{GOOD}")
        pull.commit("a change made by hand")
        done = run_trailers(pull)
        self.assertEqual((done.returncode, done.stderr), (0, ""), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_assisted_by_trailer_fails_and_only_that_commit_is_named(self):
        pull = self.pull()
        good = pull.commit(f"fine\n\n{GOOD}")
        bad = pull.commit("no approver\n\nAssisted-by: Claude Code")
        done = run_trailers(pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(bad[:12], done.stdout)
        self.assertNotIn(good[:12], done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_co_author_trailer_for_an_agent_fails_and_one_for_a_person_passes(self):
        for trailer, verdict in (("Co-authored-by: Claude <noreply@anthropic.example>", 1),
                                 ("Co-authored-by: copilot-swe-agent[bot] <bot@example.test>", 1),
                                 ("Co-authored-by: Dana Dev <dana@example.test>", 0),
                                 ("Co-authored-by: Devin Smith <devin@corp.example>", 0),
                                 ("Co-authored-by: Ai Tran <ai@x.example>", 0),
                                 ("Co-authored-by: Sam Lee <sam@ai.example>", 0)):
            with self.subTest(trailer=trailer):
                pull = self.pull(f"pr-{verdict}-{abs(hash(trailer)) % 1000}")
                pull.commit(f"a change\n\n{trailer}")
                self.assertEqual(run_trailers(pull).returncode, verdict)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_malformed_comment_label_above_a_test_names_the_file(self):
        pull = self.pull()
        pull.commit("add tests", files={"tests/test_ok.py": f"# Assisted-by: Claude Code, approved by Casey Clean\ndef test_a(): pass\n",
                                        "tests/test_bad.py": "# Assisted-by: Claude Code\ndef test_b(): pass\n"})
        done = run_trailers(pull)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("tests/test_bad.py", done.stdout)
        self.assertNotIn("tests/test_ok.py", done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bad_base_is_a_usage_error_with_the_message_on_the_error_stream(self):
        pull = self.pull()
        pull.commit("a change")
        done = run_script(TRAILERS, "--repo", str(pull.dir), "--base", "no-such-commit", "--head", pull.head())
        self.assertEqual((done.returncode, done.stdout), (2, ""))
        self.assertIn("check_trailers", done.stderr)


if __name__ == "__main__":
    unittest.main()
