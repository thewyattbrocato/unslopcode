"""detect runs first and lists only the candidates it leaves; each check carries the lists the card shows.

Every test runs the detect command line on a throwaway git repository with the real ruff and reads its JSON. The
expected sites are counted by hand from the files each test writes: a planted `except:` is on the line the test
says, and each file the detector must settle is written to be settled for one named reason.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from helpers import SCRIPTS
import toolskip

BARE = "try:\n    1\nexcept:\n    pass\n"  # one E722 finding, on line 3
CHECK = (
    '- id: py-err-001\n'
    '  severity: high\n'
    '  detection:\n'
    '    method: ruff\n'
    '    ref: "E722"\n'
)
LISTS = (
    '  keep_when:\n'
    '    - "The handler is a bare except that swallows the error."\n'
    '    - "The try body can raise something the handler never meant to recover from."\n'
    '  drop_when:\n'
    '    - "The handler logs the traceback and re-raises."\n'
)
SCOPE = (
    '  scope:\n'
    '    paths:\n'
    '      - "src/**"\n'
    '      - "tests/**"\n'
    '      - "vendor/**"\n'
    '      - "gen/**"\n'
)


class DetectCase(RepoCase):
    def checks_file(self, text):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = Path(scratch.name) / "checks.yaml"
        path.write_text(text)
        return path

    def run_detect(self, root, checks):
        done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks", str(checks)],
                              capture_output=True, text=True, timeout=120)
        self.assertTrue(done.stdout.strip(), done.stderr)
        return json.loads(done.stdout)


@toolskip.skip_unless_on_path("ruff")
class OnlyTheLeftoverCandidatesAreListed(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_sites_the_detector_settles_are_counted_and_never_listed_for_the_model(self):
        root = self.repo({
            "src/a.py": BARE,                     # left for the model: a source file in scope, line 3
            "tests/test_a.py": BARE,              # settled: a test file is not source for this check
            "vendor/v.py": BARE,                  # settled: vendored
            "gen/g.py": "# @generated\n" + BARE,  # settled: generated
            "docs/d.py": BARE,                    # settled: outside the check's declared scope
        })
        result = self.run_detect(root, self.checks_file(CHECK + LISTS + SCOPE))
        (check,) = result["checks"]
        self.assertEqual([(site["file"], site["line"]) for site in check["sites"]], [("src/a.py", 3)])
        self.assertEqual(check["hits"], 1)
        self.assertEqual(check["out_of_scope"], 1)
        self.assertEqual(check["excluded"], {"generated": 1, "test": 1, "vendored": 1})
        self.assertEqual(check["diagnostics"], 5, "1 left + 1 out of scope + 3 excluded")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_in_a_file_that_is_not_tracked_is_settled_too(self):
        root = self.repo({"src/a.py": BARE})
        Path(root, "src", "scratch.py").write_text(BARE)  # not added to git
        result = self.run_detect(root, self.checks_file(CHECK + LISTS))
        (check,) = result["checks"]
        self.assertEqual([site["file"] for site in check["sites"]], ["src/a.py"])
        self.assertEqual(check["excluded"], {"untracked": 1})


@toolskip.skip_unless_on_path("ruff")
class TheCardFactsCarryBothLists(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_carries_the_lists_its_checks_file_gives_it(self):
        root = self.repo({"src/a.py": BARE})
        (check,) = self.run_detect(root, self.checks_file(CHECK + LISTS))["checks"]
        self.assertEqual(check["keep_when"], ["The handler is a bare except that swallows the error.",
                                              "The try body can raise something the handler never meant to recover from."])
        self.assertEqual(check["drop_when"], ["The handler logs the traceback and re-raises."])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_check_without_lists_in_its_file_carries_none(self):
        root = self.repo({"src/a.py": BARE})
        (check,) = self.run_detect(root, self.checks_file(CHECK))["checks"]
        self.assertNotIn("keep_when", check)
        self.assertNotIn("drop_when", check)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_python_catalog_hands_each_ran_check_its_own_lists(self):
        root = self.repo({"src/a.py": BARE})
        catalog = SCRIPTS.parent / "assets" / "catalog" / "python.yaml"
        result = self.run_detect(root, catalog)
        by_id = {check["id"]: check for check in result["checks"]}
        self.assertIn("py-err-001", by_id)
        self.assertEqual(by_id["py-err-001"]["hits"], 1)
        for check in result["checks"]:
            self.assertTrue(check["keep_when"], check["id"])
            if "drop_when" in check:
                self.assertTrue(check["drop_when"], check["id"])
        self.assertNotIn("drop_when", by_id["py-err-001"])
        self.assertNotEqual(by_id["py-err-001"]["keep_when"], by_id["py-dead-001"]["keep_when"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_except_is_still_a_finding_whatever_its_handler_does_under_the_shipped_catalog(self):
        # Oracle: ruff E722 flags every bare `except:` whatever its body does, and py-err-001's instruction is
        # "Never write a bare `except:`". A handler that logs and carries on, or returns a default, still
        # catches Ctrl-C and SystemExit. A plausible wrong behavior: a catalog that lets such a site drop out.
        # (A bare `except:` that re-raises is not reported by ruff E722 at all, so it never reaches the model.)
        handlers = {
            "logs the traceback": "        logging.exception('step failed')\n",
            "returns a default": "        return None\n",
        }
        catalog = SCRIPTS.parent / "assets" / "catalog" / "python.yaml"
        for label, handler in handlers.items():
            with self.subTest(label):
                source = "import logging\n\n\ndef run(step):\n    try:\n        step()\n    except:\n" + handler
                root = self.repo({"src/a.py": source})
                by_id = {check["id"]: check for check in self.run_detect(root, catalog)["checks"]}
                check = by_id["py-err-001"]
                self.assertEqual(check["hits"], 1)
                self.assertEqual([(site["file"], site["line"]) for site in check["sites"]], [("src/a.py", 7)])
                self.assertEqual(check["excluded"], {})
                self.assertEqual(check["out_of_scope"], 0)
                self.assertNotIn("drop_when", check)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_naive_now_used_only_to_display_is_still_a_finding_under_the_shipped_catalog(self):
        # Oracle: ruff DTZ005 flags every datetime.now() without a tz argument whatever the value is used for, and
        # py-time-001's instruction is "never use now() ... without tz". A plausible wrong behavior: a catalog that
        # lets a display-only naive now() drop out of the findings.
        source = (
            "from datetime import datetime\n"
            "\n"
            "\n"
            "def label():\n"
            "    return datetime.now().strftime('%H:%M')\n"
        )
        root = self.repo({"src/a.py": source})
        catalog = SCRIPTS.parent / "assets" / "catalog" / "python.yaml"
        by_id = {check["id"]: check for check in self.run_detect(root, catalog)["checks"]}
        check = by_id["py-time-001"]
        self.assertEqual(check["hits"], 1)
        self.assertEqual([(site["file"], site["line"]) for site in check["sites"]], [("src/a.py", 5)])
        self.assertEqual(check["excluded"], {})
        self.assertEqual(check["out_of_scope"], 0)


class BadLists(DetectCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_list_that_is_empty_or_holds_a_number_is_refused_with_a_message(self):
        root = self.repo({"src/a.py": BARE})
        for label, lists in (("empty", '  keep_when: []\n'), ("number", '  drop_when:\n    - 3\n')):
            with self.subTest(label):
                done = subprocess.run([sys.executable, "-B", str(SCRIPTS / "detect.py"), root, "--checks",
                                       str(self.checks_file(CHECK + lists))], capture_output=True, text=True, timeout=60)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("_when must be a list of non-empty strings", done.stderr)
                self.assertEqual(done.stdout, "")


if __name__ == "__main__":
    unittest.main()
