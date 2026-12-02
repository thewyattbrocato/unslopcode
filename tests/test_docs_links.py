"""scripts/check_links.py checks the links of the public docs without opening the network.

An absolute link must be https, to a named public host from a short allow list; a relative link must name a
file that exists. The tests run the checker on small files built here, and on the real pages.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL

CHECKER = ROOT / "scripts" / "check_links.py"


def check(*paths):
    return subprocess.run([sys.executable, "-B", str(CHECKER), *map(str, paths)], capture_output=True, text=True)


class Links(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)

    def page(self, text, name="page.md"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def fails(self, text, expect):
        done = check(self.page(text))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1:", done.stderr)
        self.assertIn(expect, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_public_https_link_passes(self):
        done = check(self.page("See [the rule](https://docs.astral.sh/ruff/rules/bare-except/) here.\n"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_plain_http_fails(self):
        self.fails("[a](http://docs.astral.sh/ruff/)\n", "https")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_other_schemes_fail(self):
        for target in ("ftp://docs.astral.sh/x", "javascript:alert(1)", "mailto:a@b.example", "file:///etc/passwd"):
            with self.subTest(target):
                self.fails(f"[a]({target})\n", "https")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_or_malformed_host_fails(self):
        for target in ("https://", "https:///path", "https://localhost/x", "https://127.0.0.1/x",
                       "https://nodot/x", "https://-bad.example.com/x", "https://docs.astral.sh:8443/x"):
            with self.subTest(target):
                done = check(self.page(f"[a]({target})\n"))
                self.assertEqual(done.returncode, 1, target)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_credentials_in_the_link_fail(self):
        self.fails("[a](https://user:secret@docs.astral.sh/x)\n", "credentials")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_host_outside_the_public_allow_list_fails_and_is_named(self):
        self.fails("[a](https://www.example-bookshop.test/product/1)\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_empty_link_text_fails(self):
        self.fails("[](https://eslint.org/docs/latest/rules/no-empty)\n", "text")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_url_is_checked_too(self):
        self.fails("see http://eslint.org/docs/latest/rules/no-empty for more\n", "https")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_relative_link_must_name_a_file_that_exists(self):
        (self.dir / "other.md").write_text("x\n", encoding="utf-8")
        self.assertEqual(check(self.page("[o](other.md#top)\n")).returncode, 0)
        self.fails("[o](missing.md)\n", "missing.md")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fenced_example_is_not_a_link(self):
        done = check(self.page("```\n[a](http://not-checked.example/)\n```\n\nText.\n"))
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_problem_is_reported_not_only_the_first(self):
        done = check(self.page("[a](http://eslint.org/x)\n\n[b](https://docs.python.org/3/library/ast.html)\n\n[c](ftp://x.test/)\n"))
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr.count("page.md:"), 2)
        self.assertIn("page.md:1:", done.stderr)
        self.assertIn("page.md:5:", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_cannot_be_read_is_a_problem_not_a_traceback(self):
        done = check(self.dir / "absent.md")
        self.assertEqual(done.returncode, 1)
        self.assertIn("absent.md: cannot read", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_arguments_is_a_usage_error(self):
        done = check()
        self.assertEqual(done.returncode, 2)
        self.assertIn("usage", done.stderr.lower())


    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_with_a_title_is_checked_like_any_other(self):
        self.fails('[a](https://www.example-bookshop.test/p/1 "a title")\n', "www.example-bookshop.test")
        self.fails("[a](http://docs.astral.sh/ruff/ 'single quoted')\n", "https")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_autolink_in_angle_brackets_is_checked(self):
        self.fails("see <https://www.example-bookshop.test/p/2> for it\n", "www.example-bookshop.test")
        self.fails("see <http://docs.astral.sh/ruff/>\n", "https")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_link_form_is_counted(self):
        done = check(self.page(
            "[a](https://docs.astral.sh/x \"t\") <https://eslint.org/y> [b](https://docs.python.org/3/)\n"
            "[ref]: https://arxiv.org/abs/2306.05685\nhttps://owasp.org/z\n"))
        self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "5 links checked"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_allow_list_holds_exactly_the_documentation_hosts_and_no_shop_or_book_host(self):
        allowed = ("docs.astral.sh docs.python.org peps.python.org eslint.org typescript-eslint.io "
                   "eslint-community.github.io pylint.readthedocs.io docs.pytest.org www.typescriptlang.org knip.dev "
                   "ast-grep.github.io nodejs.org arxiv.org doi.org cwe.mitre.org cheatsheetseries.owasp.org owasp.org "
                   "agents.md www.cos.io www.gradeworkinggroup.org en.wikipedia.org semver.org testsmells.org "
                   "google.github.io").split()
        for host in allowed:
            with self.subTest(allowed=host):
                self.assertEqual(check(self.page(f"[a](https://{host}/x)\n")).returncode, 0, host)
        for host in ("www.amazon.com", "amazon.com", "www.goodreads.com", "books.google.com", "www.oreilly.com",
                     "www.pearson.com", "www.penguinrandomhouse.com", "bookshop.org", "www.barnesandnoble.com",
                     "essays.example.org", "github.com", "twitter.com", "medium.com"):
            with self.subTest(refused=host):
                done = check(self.page(f"[a](https://{host}/x)\n"))
                self.assertEqual(done.returncode, 1, host)
                self.assertIn(host, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_allow_list_the_script_enforces_is_exactly_the_documented_one(self):
        documented = ("docs.astral.sh docs.python.org peps.python.org eslint.org typescript-eslint.io "
                      "eslint-community.github.io pylint.readthedocs.io docs.pytest.org www.typescriptlang.org knip.dev "
                      "ast-grep.github.io nodejs.org arxiv.org doi.org cwe.mitre.org cheatsheetseries.owasp.org owasp.org "
                      "agents.md www.cos.io www.gradeworkinggroup.org en.wikipedia.org semver.org testsmells.org "
                      "google.github.io").split()
        done = check("--hosts")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.split("\n")[:-1], sorted(documented))  # a host added or dropped fails here
        self.assertEqual(check("--hosts", "extra.md").returncode, 1)  # --hosts is not mixed with files

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_url_right_after_an_opening_parenthesis_is_checked(self):
        self.fails("a (https://www.example-bookshop.test/dp/1) b\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_parenthesised_title_or_a_title_on_the_next_line_does_not_hide_the_link(self):
        self.fails("[a](https://www.example-bookshop.test/dp/10 (a title))\n", "www.example-bookshop.test")
        self.fails("[a](https://www.example-bookshop.test/dp/8\n\"a title\")\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_title_in_any_of_its_three_forms_does_not_hide_a_missing_file_or_empty_link_text(self):
        (self.dir / "here.md").write_text("x\n", encoding="utf-8")
        for title in ('"a title"', "'a title'", "(a title)"):
            with self.subTest(title):
                self.fails(f"[o](missing.md {title})\n", "missing.md")
                self.fails(f"[](https://eslint.org/x {title})\n", "link text is empty")
                done = check(self.page(f"[o](here.md {title})\n"))
                self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "1 links checked"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_target_in_angle_brackets_with_a_space_is_still_checked(self):
        self.fails("[a](<https://www.example-bookshop.test/a b>)\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_upper_case_scheme_does_not_hide_a_link(self):
        self.fails("HTTP://DOCS.ASTRAL.SH/x\n", "https")
        self.fails("[a](HTTPS://WWW.EXAMPLE-BOOKSHOP.TEST/x)\n", "www.example-bookshop.test")
        self.assertEqual(check(self.page("[a](HTTPS://DOCS.ASTRAL.SH/x) HTTPS://Eslint.ORG/y\n")).returncode, 0)

    def flagged_at(self, text, line, host):
        done = check(self.page(text))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual([row.split(" ")[0] for row in done.stderr.splitlines()], [f"page.md:{line}:"], done.stderr)
        self.assertIn(host, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_after_a_four_backtick_fence_that_holds_a_shorter_fence_is_checked(self):
        link = "[a](https://www.example-bookshop.test/dp/2)"
        self.flagged_at(f"````\n```\nx\n````\n{link}\n", 5, "www.example-bookshop.test")
        # and inside that fence it is still not a link, and a shorter run does not close it
        done = check(self.page(f"````\n```\n{link}\n```\n{link}\n````\nend\n"))
        self.assertEqual((done.returncode, done.stderr, done.stdout.strip()), (0, "", "0 links checked"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fence_closes_only_on_its_own_character(self):
        link = "[a](https://www.example-bookshop.test/dp/4)"
        self.flagged_at(f"~~~\n```\n~~~\n{link}\n", 4, "www.example-bookshop.test")
        self.flagged_at(f"```\n~~~\n```\n{link}\n", 4, "www.example-bookshop.test")
        done = check(self.page(f"~~~\n```\n{link}\n~~~\n"))  # inside the tilde fence the backticks are text
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_of_backticks_with_text_and_backticks_after_it_is_code_not_a_fence(self):
        link = "[a](https://www.example-bookshop.test/dp/3)"
        self.flagged_at(f"```inline```\n{link}\n", 2, "www.example-bookshop.test")
        self.flagged_at(f"``` not `a fence`\n{link}\n", 2, "www.example-bookshop.test")
        done = check(self.page(f"```python\n{link}\n```\n"))  # an info string without a backtick is a fence
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_closing_fence_carries_nothing_after_it_and_an_unclosed_fence_runs_to_the_end(self):
        link = "[a](https://www.example-bookshop.test/dp/5)"
        done = check(self.page(f"```\n``` still inside\n{link}\n```\n"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        done = check(self.page(f"```\n{link}\nnever closed\n"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.flagged_at(f"   ```\n   ```\n{link}\n", 3, "www.example-bookshop.test")  # three spaces still make a fence

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_indented_four_spaces_is_not_a_fence_so_it_hides_nothing(self):
        self.flagged_at("    ```\n[a](https://www.example-bookshop.test/dp/7)\n", 2, "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_tilde_fence_hides_its_links_and_ends(self):
        link = "[a](https://www.example-bookshop.test/dp/6)"
        done = check(self.page(f"~~~\n{link}\n~~~\n"))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.flagged_at(f"~~~\n{link}\n~~~\n{link}\n", 4, "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_bare_url_may_end_a_sentence_with_any_punctuation(self):
        for mark in (".", ",", ";", ":"):
            with self.subTest(mark):
                done = check(self.page(f"See https://eslint.org{mark} And more.\n"))
                self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_host_is_compared_in_lower_case(self):
        self.assertEqual(check(self.page("[a](https://DOCS.Astral.SH/x)\n")).returncode, 0)
        self.fails("[a](https://WWW.Example-Bookshop.TEST/x)\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_autolink_inside_an_inline_link_is_counted_once(self):
        done = check(self.page("[a](<https://docs.python.org/3/>) and <https://owasp.org/z>\n"))
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "2 links checked"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_of_thousands_of_unclosed_brackets_is_checked_in_moments(self):
        done = subprocess.run([sys.executable, "-B", str(CHECKER), str(self.page("[" * 200000 + "\n"))],
                              capture_output=True, text=True, timeout=30)  # quadratic matching takes minutes here
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "0 links checked"))

    def check_quickly(self, text):
        return subprocess.run([sys.executable, "-B", str(CHECKER), str(self.page(text))],
                              capture_output=True, text=True, timeout=10)  # quadratic matching takes tens of seconds here

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_of_thousands_of_link_openings_is_reported_in_moments_not_scanned(self):
        done = self.check_quickly("[x](" * 16000 + "\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1: line is longer than 10000 characters", done.stderr)
        self.assertEqual(done.stdout.strip(), "0 links checked")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_link_opening_followed_by_a_very_long_run_of_spaces_is_reported_in_moments_not_scanned(self):
        done = self.check_quickly("[x](" + " " * 100000 + "\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1: line is longer than 10000 characters", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_line_of_exactly_ten_thousand_characters_is_still_checked_and_one_more_is_not(self):
        link = "[a](https://www.example-bookshop.test/dp/9)"
        at_limit = link + "x" * (10000 - len(link))
        done = self.check_quickly(at_limit + "\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1: host www.example-bookshop.test is not on the public allow list", done.stderr)
        self.assertNotIn("longer than", done.stderr)
        done = self.check_quickly(at_limit + "x\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1: line is longer than 10000 characters", done.stderr)
        self.assertNotIn("allow list", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_line_with_no_link_opening_is_still_scanned_for_a_bare_address(self):
        done = self.check_quickly("[" * 50000 + " https://www.example-bookshop.test/dp/15\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:1: host www.example-bookshop.test is not on the public allow list", done.stderr)
        self.assertNotIn("longer than", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_long_line_inside_a_fence_is_not_a_problem_and_the_next_line_is_still_checked(self):
        link = "[a](https://www.example-bookshop.test/dp/14)"
        done = self.check_quickly("```\n" + "[x](" * 5000 + "\n```\n" + link + "\n")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("page.md:4: host www.example-bookshop.test is not on the public allow list", done.stderr)
        self.assertNotIn("longer than", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_code_span_of_three_backticks_on_the_same_line_does_not_hide_a_link(self):
        self.fails("```code``` [a](https://www.example-bookshop.test/dp/12)\n", "www.example-bookshop.test")
        self.fails("```[a](https://www.example-bookshop.test/dp/13)```\n", "www.example-bookshop.test")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_relative_link_with_a_very_long_name_is_a_problem_not_a_traceback(self):
        done = check(self.page(f"[o]({'a' * 300}.md)\n"))
        self.assertEqual(done.returncode, 1)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("page.md:1:", done.stderr)


class HtmlPages(unittest.TestCase):
    """The same checker reads a built page: its own files must exist and every address out must be https to a known host."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        (self.dir / "assets").mkdir()
        (self.dir / "assets" / "a.svg").write_text("<svg/>", encoding="utf-8")
        (self.dir / "style.css").write_text("p{}", encoding="utf-8")

    def page(self, body, head=""):
        path = self.dir / "index.html"
        path.write_text(f'<!doctype html><html><head>{head}</head><body>\n{body}\n</body></html>\n', encoding="utf-8")
        return path

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_page_whose_files_exist_and_whose_addresses_are_known_passes_and_is_counted(self):
        path = self.page('<a href="/">home</a><a href="#top">t</a><img src="/assets/a.svg" alt="x">'
                         '<a href="https://github.com/someone/repo/blob/main/x.md">r</a>'
                         '<a href="https://wyattbrocato.site/" rel="noopener">o</a>'
                         f'<link rel="canonical" href="https://{SKILL.name}.wyattbrocato.site/">',
                         head='<link rel="stylesheet" href="/style.css">'
                              '<script defer src="https://cloud.umami.is/script.js" data-website-id="x"></script>')
        done = check(path)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout.strip(), "8 links checked")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_file_a_plain_http_address_and_an_unknown_host_each_fail_with_their_line(self):
        cases = {
            "a root file that is not there": ('<a href="/nope.html">x</a>', "does not exist"),
            "an image that is not there": ('<img src="/assets/gone.svg" alt="x">', "does not exist"),
            "a relative file that is not there": ('<a href="nope.html">x</a>', "does not exist"),
            "plain http": ('<a href="http://github.com/a/b">x</a>', "https"),
            "another host": ('<a href="https://example.org/x">x</a>', "allow list"),
            "credentials": ('<a href="https://user@github.com/a/b">x</a>', "credentials"),
            "a script from another host": ('<script src="https://cdn.example/x.js"></script>', "allow list"),
            "a source set candidate": ('<picture><source srcset="/assets/a.svg, /assets/gone.svg"></picture>', "does not exist"),
            "another subdomain of the owner's site": ('<a href="https://some-other.wyattbrocato.site/">x</a>', "allow list"),
            "a javascript address": ('<a href="javascript:x()">x</a>', "https"),
        }
        for label, (body, expect) in cases.items():
            with self.subTest(label):
                done = check(self.page(body))
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("index.html:2:", done.stderr)
                self.assertIn(expect, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_hosts_a_page_may_name_are_exactly_the_hosts_the_listing_prints(self):
        run = lambda flag: subprocess.run([sys.executable, "-B", str(CHECKER), flag], capture_output=True, text=True).stdout.split()
        listed, docs = run("--page-hosts"), run("--hosts")
        self.assertEqual(listed, sorted(listed))
        self.assertEqual(set(listed), set(docs) | {"github.com", "wyattbrocato.site", f"{SKILL.name}.wyattbrocato.site", "cloud.umami.is"})
        for host in listed:
            with self.subTest(listed=host):
                done = check(self.page(f'<a href="https://{host}/x">x</a>'))
                self.assertEqual((done.returncode, done.stderr), (0, ""))
        for host in ("example.org", "some-other.wyattbrocato.site", "wyattbrocato.site.example.org"):
            with self.subTest(unlisted=host):
                self.assertNotIn(host, listed)
                done = check(self.page(f'<a href="https://{host}/x">x</a>'))
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("allow list", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_real_site_page_passes_and_make_links_reads_it(self):
        done = check(ROOT / "site" / "index.html")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertGreaterEqual(int(done.stdout.split(" links checked")[0]), 20)
        import shutil
        if shutil.which("make") is None:
            self.skipTest("make is not installed")
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch) / "repo"
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", ".ruff_cache"))
            run = lambda: subprocess.run(["make", "-C", str(copy), "links"], capture_output=True, text=True)
            self.assertEqual(run().returncode, 0)
            page = copy / "site" / "index.html"
            page.write_text(page.read_text(encoding="utf-8").replace('href="/style.css"', 'href="/gone.css"'), encoding="utf-8")
            broken = run()
            self.assertNotEqual(broken.returncode, 0)
            self.assertIn("index.html:", broken.stderr)


class RealPages(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ideas_page_links_pass_and_the_page_has_links(self):
        page = ROOT / "docs" / "IDEAS.md"
        done = check(page)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("links checked", done.stdout)
        count = int(done.stdout.split(" links checked")[0].split()[-1])
        self.assertGreaterEqual(count, 8)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_readme_links_to_the_pages_and_they_resolve(self):
        done = check(ROOT / "README.md", ROOT / "docs" / "REFERENCE.md", ROOT / "docs" / "TESTING.md", ROOT / "docs" / "IDEAS.md")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        # a link the checker resolved is a link that is there: break one and the README fails
        with tempfile.TemporaryDirectory() as scratch:
            broken = Path(scratch) / "README.md"
            broken.write_text((ROOT / "README.md").read_text(encoding="utf-8").replace("docs/IDEAS.md", "docs/NOPE.md"),
                              encoding="utf-8")
            self.assertEqual(check(broken).returncode, 1)


if __name__ == "__main__":
    unittest.main()
