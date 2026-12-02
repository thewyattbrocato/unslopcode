"""The landing page and the reference run through the repository's real checkers, and their anchors and figures resolve.

The link checker and the self-check are run as commands. The anchors are resolved by the rule a repository host applies
to a heading (lower case, punctuation dropped, spaces to hyphens, a repeated heading numbered), written out here and
tried on known headings first. The figures in the evidence section are compared with the recorded data under
docs/results/, which is where the testing page gets them, and the size of the catalog it states with a count
of the catalog files made here without the project's own counter.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest

from helpers import ROOT, SKILL
from readmedoc import PAGES, outside_fences

CHECKER = ROOT / "scripts" / "check_links.py"
CATALOG = SKILL / "assets" / "catalog"


def plain_catalog_counts() -> tuple:
    """(rules, (rule, source URL) pairs) counted straight from the catalog files, line by line, with no part of the project.

    A rule is a line `- id: ...` that opens an entry (at the top of a list, or two spaces in under `entries:`); a pair is a
    `url:` line inside an entry's `sources:` block. This is the oracle for the size the README states.
    """
    rules = pairs = 0
    for path in sorted(CATALOG.glob("*.yaml")):
        in_sources, sources_indent = False, 0
        for line in path.read_text(encoding="utf-8").splitlines():
            indent = len(line) - len(line.lstrip(" "))
            if re.match(r"^(  )?- id: ", line):
                rules += 1
                in_sources = False
            elif re.match(r"^\s+sources:\s*$", line):
                in_sources, sources_indent = True, indent
            elif in_sources and line.strip() and indent <= sources_indent:
                in_sources = False
            if in_sources and re.match(r"^\s+(- )?url: ", line):
                pairs += 1
    return rules, pairs


def slug(heading: str) -> str:
    text = re.sub(r"[`*_]|<[^>]+>", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors_of(path) -> set:
    found, seen = set(), {}
    for line in outside_fences(path.read_text(encoding="utf-8")).splitlines():
        heading = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
        if heading:
            base = slug(heading.group(1))
            count = seen.get(base, 0)
            seen[base] = count + 1
            found.add(base if count == 0 else f"{base}-{count}")
    return found


def fragments_in(path):
    """(target file, fragment) for every in-repository link with a fragment, Markdown or <a href>."""
    text = outside_fences(path.read_text(encoding="utf-8"))
    targets = re.findall(r"(?<!!)\]\(([^)\s]+)\)", text) + re.findall(r"""<a\s[^>]*href="([^"]+)\"""", text)
    for target in targets:
        if "#" in target and not re.match(r"^[a-z][a-z0-9+.-]*:", target):
            name, _, fragment = target.partition("#")
            yield ((path.parent / name).resolve() if name else path), fragment


class Checkers(unittest.TestCase):
    def test_the_link_checker_passes_on_every_public_page(self):
        done = subprocess.run([sys.executable, "-B", str(CHECKER), *(str(ROOT / name) for name in PAGES)],
                              capture_output=True, text=True, cwd=ROOT)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertRegex(done.stdout, r"^\d+ links checked$")

    def test_every_html_link_and_image_in_the_readme_names_a_file_that_exists(self):
        # the link checker reads Markdown links and bare URLs; the nav and the mark are HTML, so they are resolved here
        text = outside_fences((ROOT / "README.md").read_text(encoding="utf-8"))
        targets = re.findall(r"""<(?:a|img)\s[^>]*(?:href|src)="([^"]+)\"""", text)
        local = [target.split("#")[0] for target in targets if not re.match(r"^[a-z][a-z0-9+.-]*:|^#", target)]
        self.assertGreaterEqual(len(local), 2)
        for target in local:
            with self.subTest(target):
                self.assertTrue((ROOT / target).is_file(), target)

    def test_the_makefile_link_target_names_every_public_page(self):
        done = subprocess.run(["make", "-n", "links"], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(done.returncode, 0, done.stderr)
        for name in PAGES:
            self.assertIn(name, done.stdout)

    def test_the_repository_self_check_passes(self):
        done = subprocess.run([sys.executable, "-B", str(SKILL / "scripts" / "selfcheck.py")], capture_output=True, text=True, cwd=ROOT)
        self.assertEqual((done.returncode, done.stderr), (0, ""))


class Anchors(unittest.TestCase):
    def test_the_slug_rule_gives_the_known_answers(self):
        self.assertEqual(slug("Batched fixes: the plan"), "batched-fixes-the-plan")
        self.assertEqual(slug("The rules ledger"), "the-rules-ledger")
        self.assertEqual(slug("What the evidence says"), "what-the-evidence-says")
        self.assertEqual(slug("Decision counts file"), "decision-counts-file")

    def test_every_fragment_a_page_links_to_is_a_heading_of_its_target(self):
        checked = 0
        for name in PAGES:
            for target, fragment in fragments_in(ROOT / name):
                with self.subTest(page=name, target=f"{target.name}#{fragment}"):
                    self.assertTrue(target.suffix == ".md" and target.is_file(), target)
                    self.assertIn(fragment, anchors_of(target))
                    checked += 1
        self.assertGreaterEqual(checked, 20)

    def test_the_readme_nav_and_the_ideas_page_reach_the_reference_sections(self):
        readme = {fragment for target, fragment in fragments_in(ROOT / "README.md") if target.name == "README.md"}
        self.assertLessEqual({"install", "how-it-works", "sample-output", "what-the-evidence-says"}, readme)
        ideas = {fragment for target, fragment in fragments_in(ROOT / "docs" / "IDEAS.md") if target.name == "REFERENCE.md"}
        self.assertIn("conventions", ideas)

    def test_the_reference_contents_list_every_section_once_with_a_working_anchor(self):
        reference = ROOT / "docs" / "REFERENCE.md"
        body = outside_fences(reference.read_text(encoding="utf-8"))
        contents = body.split("## Contents", 1)[1].split("\n## ", 1)[0]
        listed = re.findall(r"\[([^\]]+)\]\(#([^)]+)\)", contents)
        headings = [line for line in re.findall(r"^#{2,3} (.+?)\s*$", body, re.M) if line != "Contents"]
        self.assertEqual([title for title, _ in listed], headings)
        self.assertEqual({fragment for _, fragment in listed} - anchors_of(reference), set())


class TheEvidenceSection(unittest.TestCase):
    """The figures the README states are the ones the recorded data holds."""

    @classmethod
    def setUpClass(cls):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.section = re.sub(r"\s+", " ", text.split("## What the evidence says", 1)[1].split("\n## ", 1)[0])
        cls.audit = json.loads((ROOT / "docs" / "results" / "audit.json").read_text(encoding="utf-8"))
        cls.results = json.loads((ROOT / "docs" / "results" / "results.json").read_text(encoding="utf-8"))

    def number(self, pattern):
        found = re.search(pattern, self.section)
        self.assertIsNotNone(found, pattern)
        return int(found.group(1))

    def test_the_citation_audit_counts_are_the_recorded_ones(self):
        verdicts = self.audit["verdicts"]
        self.assertEqual(self.number(r"(\d+) pairs across"), self.audit["pairs"])
        self.assertEqual(self.number(r"pairs across (\d+) rules"), self.audit["entries"])
        self.assertEqual(self.number(r"(\d+) back their rule"), verdicts["supports"])
        self.assertEqual(self.number(r"(\d+) only in part"), verdicts["partial"])
        self.assertEqual(self.number(r"(\d+) not at all"), verdicts["does_not_support"])
        self.assertEqual(self.number(r"second reading of (\d+)"), self.audit["reaudit"]["pairs"])
        self.assertEqual((self.audit["reaudit"]["partial"], self.audit["reaudit"]["does_not_support"]), (0, 0))
        self.assertEqual(verdicts["supports"] + verdicts["partial"] + verdicts["does_not_support"] + verdicts["unreachable"], self.audit["pairs"])

    def test_the_catalog_size_it_states_is_what_the_catalog_files_hold(self):
        rules, pairs = plain_catalog_counts()
        self.assertGreater(rules, 0)
        self.assertEqual(self.number(r"grown to (\d+) pairs across"), pairs)
        self.assertEqual(self.number(r"grown to \d+ pairs across (\d+) rules"), rules)

    def test_a_claim_that_the_testing_page_lists_every_planted_change_is_made_only_when_it_does(self):
        defined = {mutant["id"] for mutant in json.loads((ROOT / "scripts" / "mutants.json").read_text(encoding="utf-8"))}
        listed = {mutant["id"] for mutant in self.results["mutation"]["mutants"]}
        page_ids = set(re.findall(r"^\| (M\d+) \|", (ROOT / "docs" / "TESTING.md").read_text(encoding="utf-8"), re.MULTILINE))
        self.assertTrue(page_ids <= defined, "every change on the page is one the repository defines")
        if "lists every planted change" in self.section:
            self.assertEqual(page_ids, defined)
            self.assertEqual(listed, defined)
        else:
            self.assertIn("planted changes of its last recorded run", self.section)

    def test_the_fixture_counts_are_the_recorded_ones(self):
        ran = [entry for entry in self.results["fixtures"] if entry["status"] == "run"]
        not_run = [entry for entry in self.results["fixtures"] if entry["status"] != "run"]
        self.assertEqual(self.number(r"fixtures of (\d+) rules matched"), len(ran))
        self.assertEqual(self.number(r"; (\d+) rules did not run"), len(not_run))
        self.assertTrue(all(f["marked"] == f["reported"] for entry in ran for f in entry["files"]))


if __name__ == "__main__":
    unittest.main()
