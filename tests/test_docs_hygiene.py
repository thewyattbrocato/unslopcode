"""The two public pages pass the repository's book-text guard, and the guard still catches what it is for.

Each test copies the repository, plants one problem in a public page and runs selfcheck.py on the copy.
The first one plants nothing: the real pages must pass the real check.
"""
from __future__ import annotations

from helpers import TempTree

PAGES = ("TESTING.md", "IDEAS.md")
TWELVE = " ".join(["word"] * 12)
THIRTEEN = " ".join(["word"] * 13)


class PublicPages(TempTree):
    def selfcheck(self):
        return self.run_script("selfcheck.py", str(self.root))

    def plant(self, page, text):
        path = self.root / "docs" / page
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_pages_exist_and_the_unmodified_copy_passes(self):
        for page in PAGES:
            self.assertTrue((self.root / "docs" / page).is_file(), page)
        done = self.selfcheck()
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_quotation_in_either_page_is_caught(self):
        for page in PAGES:
            with self.subTest(page):
                self.plant(page, f'\nAs they put it: "{THIRTEEN}".\n')
                done = self.selfcheck()
                self.assertEqual(done.returncode, 1)
                self.assertIn(f"docs/{page}", done.stderr)
                self.assertIn("13 words", done.stderr)
                self.setUp()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_short_quotation_is_allowed(self):
        for page in PAGES:
            with self.subTest(page):
                self.plant(page, f'\nShort: "{TWELVE}".\n')
                self.assertEqual(self.selfcheck().returncode, 0)
                self.setUp()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_block_quote_over_the_limit_is_caught(self):
        self.plant("IDEAS.md", "\n> " + THIRTEEN + "\n")
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("block quote", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_page_locator_in_either_page_is_caught(self):
        for page in PAGES:
            for locator in ("see p. 112", "see pages 3-4", "pg. 9"):
                with self.subTest(page=page, locator=locator):
                    self.plant(page, f"\n{locator}\n")
                    done = self.selfcheck()
                    self.assertEqual(done.returncode, 1)
                    self.assertIn("page locator", done.stderr)
                    self.setUp()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_ebook_file_next_to_the_pages_is_caught(self):
        (self.root / "docs" / "results" / "extract.epub").write_bytes(b"not a book")
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("extract.epub", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_quotation_in_the_recorded_data_is_caught_too(self):
        path = self.root / "docs" / "results" / "defects.json"
        path.write_text(path.read_text(encoding="utf-8").replace('"title": "', f'"title": "\\"{THIRTEEN}\\" ', 1),
                        encoding="utf-8")
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("defects.json", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_product_name_may_not_appear_in_the_pages(self):
        from helpers import SKILL
        self.plant("IDEAS.md", f"\nUse {SKILL.name} for this.\n")
        done = self.selfcheck()
        self.assertEqual(done.returncode, 1)
        self.assertIn("docs/IDEAS.md", done.stderr)
