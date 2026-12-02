"""inventory's `instruction_health`: a section copied word for word between CLAUDE.md and AGENTS.md.

A section is a heading and the body under it up to the next heading, and it counts when the body has at least three
non-blank lines. The comparison is exact: a near-copy (one word differs) is not a copy.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import difflib
import unittest

from gitrepo import RepoCase
from healthkit import COPIED_SECTION, found, health, items, lines_of

TESTING = (
    "## Testing\n"
    "Run the unit tests before every commit.\n"
    "Use `python3 -m unittest` from the repository root.\n"
    "A red run blocks the commit.\n"
)
STYLE_A = "## Style\nKeep functions short.\nPrefer early returns over nesting.\nName things for what they hold.\n"
STYLE_B = "## Style\nKeep functions short.\nPrefer early returns over nesting.\nName things for what they contain.\n"
SHORT = "## Short\nOne line.\nTwo lines.\n"


def one_word_apart(a: str, b: str) -> bool:
    """The test's own check that two sections differ in exactly one word (difflib, not the project's code)."""
    words_a, words_b = a.split(), b.split()
    changed = [op for op in difflib.SequenceMatcher(None, words_a, words_b).get_opcodes() if op[0] != "equal"]
    return len(changed) == 1 and changed[0][0] == "replace" and (changed[0][2] - changed[0][1], changed[0][4] - changed[0][3]) == (1, 1)


class Sections(RepoCase):
    def pair(self, claude, agents, **more):
        return health(self.repo({"CLAUDE.md": claude, "AGENTS.md": agents, **more}))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_section_copied_verbatim_is_reported_once_with_both_places(self):
        claude = "# Claude\n\n" + TESTING + "\n" + STYLE_A
        agents = "# Agents\nIntro line.\n\n" + SHORT + "\n" + TESTING
        report = self.pair(claude, agents)
        self.assertEqual(found(report), {("CLAUDE.md", lines_of(claude, "## Testing")[0], COPIED_SECTION)})
        item = items(report)[0]
        self.assertEqual(item["other_file"], "AGENTS.md")
        self.assertEqual(item["other_line"], lines_of(agents, "## Testing")[0])
        self.assertIn("Testing", item["reason"])
        self.assertIn("AGENTS.md", item["reason"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_near_copy_with_one_word_changed_is_not_a_copy(self):
        self.assertTrue(one_word_apart(STYLE_A, STYLE_B))
        report = self.pair("# C\n" + STYLE_A, "# A\n" + STYLE_B)
        self.assertEqual(report["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_same_pair_with_the_word_restored_is_a_copy(self):
        report = self.pair("# C\n" + STYLE_A, "# A\n" + STYLE_A)
        self.assertEqual(report["findings"]["total"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_section_with_fewer_than_three_body_lines_is_not_counted(self):
        report = self.pair("# C\n" + SHORT, "# A\n" + SHORT)
        self.assertEqual(report["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_blank_lines_do_not_count_toward_the_three(self):
        spaced = "## Spaced\nfirst line\n\n\nsecond line\n\n"
        self.assertEqual(self.pair("# C\n" + spaced, "# A\n" + spaced)["findings"]["total"], 0)
        spaced3 = spaced + "third line\n"
        self.assertEqual(self.pair("# C\n" + spaced3, "# A\n" + spaced3)["findings"]["total"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_different_heading_over_the_same_body_is_not_a_copy_and_a_blank_line_between_is_not_a_difference(self):
        body = "one\ntwo\nthree\n"
        self.assertEqual(self.pair("# C\n## Alpha\n" + body, "# A\n## Beta\n" + body)["findings"]["total"], 0)
        self.assertEqual(self.pair("# C\n## Alpha\n" + body, "# A\n## Alpha\n\n" + body)["findings"]["total"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_the_pair_in_one_folder_is_compared_and_other_files_are_not(self):
        report = health(self.repo({
            "CLAUDE.md": "# C\n" + TESTING, "pkg/AGENTS.md": "# A\n" + TESTING,
            "GEMINI.md": "# G\n" + TESTING, "docs/CLAUDE.md": "# C\n" + TESTING, "docs/AGENTS.md": "# A\n" + TESTING,
        }))
        self.assertEqual([(i["file"], i["other_file"]) for i in items(report)], [("docs/CLAUDE.md", "docs/AGENTS.md")])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_that_looks_like_a_heading_inside_a_fence_does_not_end_a_section(self):
        body = "## Run\nbefore\n```sh\n# a comment, not a heading\nmake test\n```\nafter\n"
        report = self.pair("# C\n" + body, "# A\n" + body)
        self.assertEqual([i["line"] for i in items(report)], [2])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_windows_line_endings_and_trailing_spaces_do_not_hide_a_copy(self):
        crlf = TESTING.replace("\n", "  \r\n")
        report = self.pair("# C\r\n" + crlf, "# A\n" + TESTING)
        self.assertEqual(report["findings"]["total"], 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_claude_file_that_imports_agents_has_nothing_to_copy(self):
        self.assertEqual(self.pair("@AGENTS.md\n", "# A\n" + TESTING)["findings"]["total"], 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_several_copied_sections_are_each_reported_in_order(self):
        claude = "# C\n" + TESTING + STYLE_A
        agents = "# A\n" + STYLE_A + TESTING
        report = self.pair(claude, agents)
        self.assertEqual([i["line"] for i in items(report)], [lines_of(claude, "## Testing")[0], lines_of(claude, "## Style")[0]])


if __name__ == "__main__":
    unittest.main()
