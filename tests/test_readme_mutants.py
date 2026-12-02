"""Break the landing page, the brand files and the name rules on purpose, one place at a time, and show a named test notices.

Each mutant is a one-place edit of one file in a throwaway copy of the whole project; the one test named for it runs against
the copy, and the mutant is killed when that test fails (and is the failing one). A control run of every named test with no
edit must pass, so a kill is never the harness breaking. The text to replace must occur exactly once. A mutant whose claim is
false only when two places disagree (a sentence that claims, and a page that falls short of it) lists its further one-place
edits as a sixth field; every one of them must occur exactly once, and all are put back afterwards.

The product name is written @NAME@ in the texts below (the self-check allows the real name only in a few files) and is
filled in from the skill directory's name when a mutant runs.

Every test here is agent-written.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import contextlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL
import mutantgate

README, BRAND, REFERENCE = "README.md", "docs/BRAND.md", "docs/REFERENCE.md"
HOW, MARK, WORDMARK, SOCIAL = "assets/how-it-works.svg", "assets/brand/mark.svg", "assets/brand/wordmark.svg", "assets/brand/social-preview.svg"
RENAME, SELFCHECK = f"{SKILL.name}/scripts/rename.py", f"{SKILL.name}/scripts/selfcheck.py"

ASSETS = "test_readme_assets."
IMAGES = ASSETS + "ReferencedImages."
SVGS = ASSETS + "Svgs."
CONTRAST = "test_brand_contrast."
PALETTE = CONTRAST + "ThePaletteOfTheBrandPage."
FILLS = CONTRAST + "TheFillsOfTheSvgFiles."
INSTALL = "test_readme_install.Install."
UPDATE = "test_readme_install.Update."
REMOVE = "test_readme_install.Remove."
SAMPLE = "test_readme_sample.SampleOutput."
LINKS = "test_readme_links."
CLAIM = LINKS + "TheEvidenceSection.test_a_claim_that_the_testing_page_lists_every_planted_change_is_made_only_when_it_does"
PUBLIC = "test_public_pages.WhereTheNameMayAppear."
RENAMES = "test_public_pages.RenameThePublicPages."

DEST = 'dest="${SKILLS_DIR:-$HOME/.claude/skills}/'
# (file, what the weakening is, text in it, its replacement, the test that must notice[, further edits: ((file, text, replacement), ...)])
MUTANTS = [
    # a path to an image that is not a file
    (README, "the diagram path is broken", "(assets/how-it-works.svg)", "(assets/how-it-workz.svg)",
     IMAGES + "test_every_image_a_page_references_is_a_file_that_exists"),
    (README, "the mark path is broken", 'src="assets/brand/mark.svg"', 'src="assets/brand/mark-2.svg"',
     IMAGES + "test_every_image_a_page_references_is_a_file_that_exists"),
    # an SVG that is not well-formed or not self-contained
    (MARK, "the title element is gone", '  <title id="t">@NAME@ mark</title>\n', "",
     SVGS + "test_every_svg_parses_as_xml_with_a_viewbox_and_a_title"),
    (MARK, "the viewBox is gone", 'viewBox="0 0 64 64" ', "", SVGS + "test_every_svg_parses_as_xml_with_a_viewbox_and_a_title"),
    (WORDMARK, "the XML is broken", "</svg>", "</svgx>", SVGS + "test_every_svg_parses_as_xml_with_a_viewbox_and_a_title"),
    (HOW, "the diagram loads an outside style sheet", "    .bg { fill: #FAFAF7; }\n    .box {", '    @import url("https://fonts.example.test/x.css");\n    .bg { fill: #FAFAF7; }\n    .box {',
     SVGS + "test_every_svg_is_self_contained"),
    (HOW, "the diagram names a web font", "font-family: system-ui, -apple-system,", "font-family: Inter, system-ui, -apple-system,",
     SVGS + "test_text_uses_only_system_font_stacks"),
    (SOCIAL, "the preview image is the wrong size", 'viewBox="0 0 1280 640" width="1280" height="640"', 'viewBox="0 0 1280 600" width="1280" height="600"',
     SVGS + "test_the_social_preview_is_1280_by_640"),
    # a fill that fails contrast, and a palette that disagrees with the page
    (HOW, "secondary text in the diagram is too light on a light card", ".sub { fill: #52606D;", ".sub { fill: #A9B8C4;",
     FILLS + "test_all_text_in_every_svg_reaches_aa_in_both_colour_schemes"),
    (HOW, "secondary text in the dark diagram is too dark", ".sub { fill: #A9B8C4; }\n      .lbl", ".sub { fill: #52606D; }\n      .lbl",
     FILLS + "test_all_text_in_every_svg_reaches_aa_in_both_colour_schemes"),
    (WORDMARK, "the wordmark's ink is a pale grey", 'fill="#14212B">unslop', 'fill="#A9B8C4">unslop',
     FILLS + "test_all_text_in_every_svg_reaches_aa_in_both_colour_schemes"),
    (SOCIAL, "the preview's accent is the dark teal", 'fill="#5EEAD4">code', 'fill="#0F766E">code',
     FILLS + "test_all_text_in_every_svg_reaches_aa_in_both_colour_schemes"),
    (MARK, "the mark uses a colour that is not in the palette", 'fill="#5EEAD4"', 'fill="#5EEAD5"',
     FILLS + "test_every_colour_in_an_svg_is_a_palette_colour_written_as_hex"),
    (BRAND, "the page prints a wrong ratio", "| Accent text, light | Teal #0F766E | Paper #FAFAF7 | 5.2:1 |", "| Accent text, light | Teal #0F766E | Paper #FAFAF7 | 7.2:1 |",
     PALETTE + "test_every_documented_text_pair_reaches_aa_and_prints_the_ratio_it_has"),
    (BRAND, "the page lists a pair that fails AA", "| Accent text, dark | Mint #5EEAD4 | Ink #14212B | 11.1:1 |", "| Accent text, dark | Teal #0F766E | Ink #14212B | 3.0:1 |",
     PALETTE + "test_every_documented_text_pair_reaches_aa_and_prints_the_ratio_it_has"),
    (BRAND, "the palette gives teal another hex", "| Teal | #0F766E |", "| Teal | #0F766F |",
     PALETTE + "test_every_documented_pair_uses_a_palette_colour_under_its_own_name"),
    # the install command
    (README, "the install goes to the wrong folder", DEST + '@NAME@" &&', 'dest="${SKILLS_DIR:-$HOME/.claude/skill}/@NAME@" &&',
     INSTALL + "test_it_puts_the_skill_folder_in_the_claude_code_skills_folder_byte_for_byte"),
    (README, "the install copies the whole clone, not the skill folder", 'cp -R "$tmp/@NAME@" "$dest.new"', 'cp -R "$tmp/." "$dest.new"',
     INSTALL + "test_it_puts_the_skill_folder_in_the_claude_code_skills_folder_byte_for_byte"),
    (README, "the temporary folder is left behind", '  rm -rf "$tmp" "$dest.new"\n', '  rm -rf "$dest.new"\n',
     INSTALL + "test_nothing_is_left_in_the_temporary_folder_and_nothing_else_is_created_in_home"),
    (README, "the old install is deleted before the clone is known to work", 'git clone --depth 1 https://github.com/thewyattbrocato/@NAME@ "$tmp" &&\n  mkdir -p "$(dirname "$dest")" && rm -rf "$dest.new" &&',
     'rm -rf "$dest" &&\n  git clone --depth 1 https://github.com/thewyattbrocato/@NAME@ "$tmp" &&\n  mkdir -p "$(dirname "$dest")" && rm -rf "$dest.new" &&',
     INSTALL + "test_a_clone_that_fails_leaves_an_existing_install_untouched_and_fails"),
    (README, "the old install is deleted before the copy is known to work", 'mkdir -p "$(dirname "$dest")" && rm -rf "$dest.new" &&',
     'mkdir -p "$(dirname "$dest")" && rm -rf "$dest.new" "$dest" &&',
     INSTALL + "test_a_copy_that_fails_leaves_an_existing_install_untouched_and_fails"),
    (README, "a failure is hidden: the command exits 0 whatever happened", 'exit "$result"', "exit 0",
     INSTALL + "test_a_clone_that_fails_leaves_an_existing_install_untouched_and_fails"),
    (README, "skills_dir is ignored", '${SKILLS_DIR:-$HOME/.claude/skills}/@NAME@" &&', '$HOME/.claude/skills/@NAME@" &&',
     INSTALL + "test_a_different_skills_folder_can_be_chosen_with_skills_dir"),
    # the update: the old folder is not replaced
    (README, "an update merges into the old folder", 'rm -rf "$dest" && mv "$dest.new" "$dest"', 'mkdir -p "$dest" && cp -R "$dest.new/." "$dest"', UPDATE + "test_running_the_command_again_changes_a_planted_older_file_back"),
    # the remove command
    (README, "remove deletes the whole skills folder", 'rm -rf "${SKILLS_DIR:-$HOME/.claude/skills}/@NAME@"\n', 'rm -rf "${SKILLS_DIR:-$HOME/.claude/skills}"\n',
     REMOVE + "test_it_removes_only_the_skills_folder_and_what_is_beside_it_stays"),
    (README, "remove does nothing", 'rm -rf "${SKILLS_DIR:-$HOME/.claude/skills}/@NAME@"\n', "true\n",
     REMOVE + "test_the_remove_command_leaves_nothing_of_the_skill"),
    # the sample output
    (README, "a shown date is edited", '  date: "2026-01-15"\n  evidence:', '  date: "2026-01-16"\n  evidence:',
     SAMPLE + "test_the_block_is_the_real_output_with_only_marked_omissions"),
    (README, "the shown grade is invented", "evidence_grade: E3", "evidence_grade: E1", SAMPLE + "test_the_block_is_the_real_output_with_only_marked_omissions"),
    (README, "a line of the shown output is dropped without an ellipsis", "tier: instructed\nversion: 1\n--- /dev/null", "tier: instructed\n--- /dev/null",
     SAMPLE + "test_the_block_is_the_real_output_with_only_marked_omissions"),
    (README, "the documented command no longer matches the shown output", '--note "a bare except hides real bugs"', '--note "a bare except hides real bug"',
     SAMPLE + "test_the_block_is_the_real_output_with_only_marked_omissions"),
    # links, anchors, figures
    (README, "a nav anchor points at no heading", 'href="#how-it-works"', 'href="#how-it-work"', LINKS + "Anchors.test_every_fragment_a_page_links_to_is_a_heading_of_its_target"),
    (README, "the reference link in the nav is broken", 'href="docs/REFERENCE.md"', 'href="docs/REFERENCES.md"',
     LINKS + "Checkers.test_every_html_link_and_image_in_the_readme_names_a_file_that_exists"),
    (REFERENCE, "a section is missing from the contents", "- [Org packs](#org-packs)\n", "", LINKS + "Anchors.test_the_reference_contents_list_every_section_once_with_a_working_anchor"),
    (README, "the audit figure is off by one", "153 back their rule", "154 back their rule", LINKS + "TheEvidenceSection.test_the_citation_audit_counts_are_the_recorded_ones"),
    (README, "the catalog size is off by one", "181 pairs across 67 rules", "180 pairs across 67 rules",
     LINKS + "TheEvidenceSection.test_the_catalog_size_it_states_is_what_the_catalog_files_hold"),
    # the sentence claims every planted change and the page loses the row of one, so the claim is false whatever the record holds
    (README, "the testing page is said to list every planted change but has no row for one", "lists the planted changes of its last recorded run,",
     "lists every planted change,", CLAIM, (("docs/TESTING.md", "\n| M02 | ", "\n| M0x | "),)),
    (README, "the fixture figure is off by one", "fixtures of 49 rules", "fixtures of 50 rules", LINKS + "TheEvidenceSection.test_the_fixture_counts_are_the_recorded_ones"),
    # the name rules
    (RENAME, "the readme is no longer a public file", 'PUBLIC_FILES = ("README.md", ', "PUBLIC_FILES = (",
     PUBLIC + "test_the_list_of_public_files_is_what_is_documented"),
    (SELFCHECK, "the public files are not exempt from the name check", "if is_public(Path(*parts)):", "if False:",
     PUBLIC + "test_the_real_public_pages_pass_and_say_the_name"),
    (RENAME, "a star in a public glob crosses folders again", "        if len(wanted) == len(parts) and all(fnmatch.fnmatchcase(part, want) for part, want in zip(parts, wanted)):",
     "        if fnmatch.fnmatchcase(relative.as_posix(), pattern):", PUBLIC + "test_the_name_in_a_page_that_is_not_listed_still_fails"),
    (RENAME, "a rename also rewrites a sibling project's name", r'r"(?<![\w-])" + re.escape(name) + r"(?![\w-])"', r're.escape(name)',
     RENAMES + "test_a_rename_leaves_a_sibling_name_and_other_pages_alone"),
    (RENAME, "a rename leaves the public pages alone", "        if count:\n            public[path] = changed", "        if False:\n            public[path] = changed",
     RENAMES + "test_a_rename_rewrites_every_use_of_the_name_in_the_public_pages"),
    (RENAME, "a dry run forgets the public files", '        for path in public:\n            print(f"would rewrite {path.relative_to(root)}")\n', "",
     RENAMES + "test_a_dry_run_names_the_public_files_and_changes_nothing"),
]


def edits(mutant) -> list:
    """Every one-place edit of a mutant, (file, text, replacement) with the product name filled in: its own, then any further ones."""
    relative, _, old, new, _, *further = mutant
    return [(r, o.replace("@NAME@", SKILL.name), n.replace("@NAME@", SKILL.name)) for r, o, n in [(relative, old, new), *(further[0] if further else ())]]


@contextlib.contextmanager
def plant(project: Path, mutant):
    """Make every edit of the mutant in the copy, each of which must occur exactly once, and put every file back afterwards."""
    with contextlib.ExitStack() as stack:
        for relative, old, new in edits(mutant):
            stack.enter_context(mutantgate.planted(project / relative, old, new))
        yield


def run_test(project: Path, test: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=project / "tests", capture_output=True, text=True)


class ReadmeMutants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.project = Path(cls.scratch.name) / "project"
        shutil.copytree(ROOT, cls.project, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    @mutantgate.full_only
    def test_with_no_edit_every_named_test_passes_through_the_copy(self):
        for test in sorted({mutant[4] for mutant in MUTANTS}):
            with self.subTest(test):
                done = run_test(self.project, test)
                self.assertEqual(done.returncode, 0, done.stderr)

    @mutantgate.full_only
    def test_every_mutant_is_killed_by_its_named_test(self):
        for mutant in MUTANTS:
            what, test = mutant[1], mutant[4]
            with self.subTest(what):
                with plant(self.project, mutant):
                    done = run_test(self.project, test)
                name = test.rsplit(".", 1)[1]
                self.assertNotEqual(done.returncode, 0, "survived")
                self.assertRegex(done.stderr, rf"(FAIL|ERROR): {name} ", "killed by something other than its named test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_control_a_planted_change_of_two_places_is_killed_and_both_places_are_put_back(self):
        mutant = next(m for m in MUTANTS if m[4] == CLAIM)
        files = [self.project / relative for relative, _, _ in edits(mutant)]
        self.assertGreater(len(set(files)), 1, "the claim is false only when the sentence and the page both change")
        before = [path.read_bytes() for path in files]
        self.assertEqual(run_test(self.project, CLAIM).returncode, 0)
        with plant(self.project, mutant):
            self.assertNotEqual(run_test(self.project, CLAIM).returncode, 0)
        self.assertEqual([path.read_bytes() for path in files], before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    @mutantgate.full_only  # the gate allows one cheap control per harness; the two-place control above is that one
    def test_control_one_mutant_is_killed_by_its_named_test_and_the_test_passes_without_the_edit(self):
        (relative, old, new), test = edits(MUTANTS[0])[0], MUTANTS[0][4]
        mutantgate.control(self, self.project / relative, old, new, lambda: run_test(self.project, test).returncode == 0)


if __name__ == "__main__":
    unittest.main()
