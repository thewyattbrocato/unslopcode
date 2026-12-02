"""The generator fails closed: a README it cannot render exactly is refused with the line number, a forbidden string
never reaches the output, and the output check rejects what the page's security policy forbids.

Planted strings are built from fragments, so this file does not itself hold what the release scanner looks for.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import ROOT, SKILL  # first: it puts the skill's scripts on the path
from sitekit import (BUILD, FOOTER_TEXT, FOOTER_URL, PUBLISHED, README, SITE, UMAMI_ID, UMAMI_PLACEHOLDER, UMAMI_SCRIPT,
                     UMAMI_DOMAINS, counter_tag, fresh_site, make_tree, readme_repo_url, run_build, tree_bytes)

HOME = "/" + "Users" + "/" + "casey-test" + "/code"
TEMP = "/" + "tmp" + "/" + "scratch-abc"
EMAIL = "jane.doe" + "@" + "corp-private.com"

# (what it is, the planted lines, which of them the generator is expected to name: 0 = the first, and optionally the
# heading to plant them before: the default is the first section, None is the end of the file)
UNSUPPORTED = [
    ("raw html in a sentence", ["A line with <b>raw html</b> in it."], 0),
    ("a script tag", ["<script>alert(1)</script>"], 0),
    ("an iframe", ['<iframe src="https://evil.example/"></iframe>'], 0),
    ("an html comment", ["<!-- hidden -->"], 0),
    ("an autolink", ["See <https://example.com/x> for more."], 0),
    ("a third-level heading", ["### Deeper"], 0),
    ("a first-level heading", ["# Another title"], 0),
    ("a heading with no space", ["##Tight"], 0),
    ("a table", ["| a | b |", "|---|---|", "| 1 | 2 |"], 0),
    ("a block quote", ["> quoted"], 0),
    ("a numbered list", ["1. one", "2. two"], 0),
    ("a star bullet", ["* item"], 0),
    ("a nested list", ["- top", "  - nested"], 1),
    ("a rule", ["---"], 0),
    ("a setext heading", ["Title", "====="], 1),
    ("indented code", ["    indented code"], 0),
    ("a tilde fence", ["~~~", "code", "~~~"], 0),
    ("a four-backtick fence", ["````", "code", "````"], 0),
    ("a fence that never closes", ["```sh", "code"], 0, None),
    ("emphasis with stars", ["Some *emphasis* here."], 0),
    ("emphasis with underscores", ["Some _emphasis_ here."], 0),
    ("strikethrough", ["Some ~~gone~~ text."], 0),
    ("an unclosed bold", ["Some **bold that never ends."], 0),
    ("an html entity", ["Fish &amp; chips."], 0),
    ("a backslash escape", ["a back\\*slash"], 0),
    ("a reference link", ["A [reference][1] link."], 0),
    ("a reference definition", ["[1]: https://example.com/"], 0),
    ("a link to another site", ["[site](https://example.org/page)"], 0),
    ("a link over plain http", ["[site](http://example.org/)"], 0),
    ("a javascript link", ["[x](javascript:alert(1))"], 0),
    ("a link to a script in the repository", ["[x](scripts/release_scan.py)"], 0),
    ("a link up the tree", ["[x](../secret.md)"], 0),
    ("a link to an absolute path", ["[x](/etc/passwd)"], 0),
    ("a link to a heading that does not exist", ["[x](#nowhere)"], 0),
    ("an image inside a sentence", ["Text ![alt](assets/how-it-works.svg) more."], 0),
    ("an image with no alt text", ["![](assets/how-it-works.svg)"], 0),
    ("an image the site does not publish", ["![alt](assets/brand/social-preview.svg)"], 0),
    ("an image from another site", ["![alt](https://evil.example/x.png)"], 0),
    ("a hard line break", ["a line ending in two spaces  ", "and the next"], 0),
    ("a bare address", ["Visit https://example.com for more."], 0),
]


def planted(lines, before="## Install"):
    """The README with the lines planted before a heading (or at the end), and the 1-based line number of the first."""
    original = README.read_text(encoding="utf-8").splitlines()
    at = original.index(before) if before else len(original)
    text = "\n".join(original[:at] + [""] + lines + [""] + original[at:]) + "\n"
    return text, at + 2


class Refusals(unittest.TestCase):
    def build(self, readme):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        tree = make_tree(Path(scratch.name), readme=readme)
        out = Path(scratch.name) / "out"
        done = run_build(tree, "--out", str(out))
        self.assertNotIn("Traceback", done.stderr, "a refusal must be a message, not a crash")
        if done.returncode:
            self.assertTrue(done.stderr.startswith("build_site: "), done.stderr)
        return done, out

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_construct_it_cannot_render_stops_the_build_at_its_line_and_writes_nothing(self):
        for label, lines, offset, *where in UNSUPPORTED:
            with self.subTest(label):
                text, first = planted(lines, *where)
                done, out = self.build(text)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn(f"README.md:{first + offset}:", done.stderr)
                self.assertFalse(out.exists() and any(out.iterdir()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_heading_with_the_same_name_is_refused(self):
        text, first = planted(["## Install", "", "Again."], before="## More")
        done, out = self.build(text)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"README.md:{first}:", done.stderr)
        self.assertFalse(out.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_carriage_return_inside_a_line_is_refused(self):
        text, first = planted(["half\rway"])
        done, out = self.build(text)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"README.md:{first}:", done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_readme_that_has_lost_its_header_block_or_changed_the_install_address_is_refused(self):
        original = README.read_text(encoding="utf-8")
        cases = {"no header block": original[original.index("## What it does"):],
                 "a header that is not the expected block": original.replace('<h1 align="center">', '<h1>', 1),
                 "a header with another name": original.replace(f">{SKILL.name}</h1>", ">other-name</h1>", 1),
                 "an install address that is not the one it links to":
                     original.replace(readme_repo_url(), readme_repo_url() + "-other")}
        for label, text in cases.items():
            with self.subTest(label):
                done, out = self.build(text)
                self.assertEqual(done.returncode, 1)
                self.assertFalse(out.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_forbidden_string_never_reaches_the_output_wherever_the_readme_puts_it(self):
        things = {"home-path": HOME, "temp-path": TEMP, "email": EMAIL}
        places = {
            "a paragraph": lambda s: [f"Before {s} after."],
            "a list item": lambda s: [f"- item {s}"],
            "link text": lambda s: [f"[{s}](docs/BRAND.md)"],
            "a code block": lambda s: ["```text", f"line {s}", "```"],
        }
        for category, string in things.items():
            for where, make in places.items():
                with self.subTest(category=category, place=where):
                    text, _ = planted(make(string))
                    done, out = self.build(text)
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn(category, done.stderr)
                    self.assertNotIn(string, done.stdout + done.stderr)
                    self.assertFalse(out.exists() and any(out.iterdir()))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_address_on_a_reserved_example_domain_is_allowed(self):
        text, _ = planted(["Write to casey" + "@" + "example.test about it."])
        done, out = self.build(text)
        self.assertEqual(done.returncode, 0, done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_code_block_keeps_its_indentation_and_trailing_spaces(self):
        text, _ = planted(["```text", "  indented line", "trailing   ", "", "```"])
        done, out = self.build(text)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("<code>  indented line\ntrailing   \n</code>", (out / "index.html").read_text(encoding="utf-8"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_sample_diff_markers_in_the_readme_are_not_taken_for_an_email_address(self):
        done, out = self.build(README.read_text(encoding="utf-8"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(set(tree_bytes(out)), PUBLISHED)


def load_generator():
    spec = importlib.util.spec_from_file_location("build_site_under_test", BUILD)
    module = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(module)
    return module


class OutputCheck(unittest.TestCase):
    """The check that runs over everything about to be written, called directly with files a README could never make."""

    @classmethod
    def setUpClass(cls):
        cls.generator = load_generator()
        cls.clean = tree_bytes(SITE)
        cls.repo = readme_repo_url()

    def problems(self, name, data):
        files = dict(self.clean)
        files[name] = data if isinstance(data, bytes) else data.encode("utf-8")
        return self.generator.check_output(files)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_real_site_has_no_problem(self):
        self.assertEqual(self.generator.check_output(self.clean), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_html_that_can_run_code_or_load_from_elsewhere_is_refused(self):
        page = self.clean["index.html"].decode("utf-8")
        bad = {
            "a script": "<script>x()</script>",
            "a script with no body from another host": '<script src="https://evil.example/x.js"></script>',
            "an empty script": "<script></script>",
            "an iframe": '<iframe src="/"></iframe>',
            "a javascript address": '<a href="javascript:x()">x</a>',
            "javascript: in running text": "<p>javascript:x()</p>",
            "an event handler": '<p onclick="x()">x</p>',
            "an inline style attribute": '<p style="color: red">x</p>',
            "a style element": "<style>p{}</style>",
            "a form": '<form action="/"></form>',
            "an object": '<object data="/assets/mark.svg"></object>',
            "a refresh": '<meta http-equiv="refresh" content="0;url=/">',
            "another site": '<a href="https://evil.example/">x</a>',
            "a protocol-relative address": '<img src="//evil.example/x.png" alt="x">',
            "a data address": '<img src="data:image/png;base64,AAAA" alt="x">',
            "a stylesheet from elsewhere": '<link rel="stylesheet" href="https://cdn.example/x.css">',
            "a lookalike of the repository address": f'<a href="{self.repo}-evil/x">x</a>',
            "a link to a file that is not published": '<a href="/assets/secret.svg">x</a>',
            "an image from elsewhere in a source set": '<picture><source srcset="/assets/mark.svg, https://evil.example/x.svg"></picture>',
        }
        for label, snippet in bad.items():
            with self.subTest(label):
                self.assertTrue(self.problems("index.html", page.replace("</body>", snippet + "</body>")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_address_in_the_repository_or_the_site_is_not_a_problem(self):
        page = self.clean["index.html"].decode("utf-8")
        link = f'<a href="{self.repo}/blob/main/docs/BRAND.md">x</a><a href="#install">y</a><a href="/assets/mark.svg">z</a>'
        self.assertEqual(self.problems("index.html", page.replace("</body>", link + "</body>")), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_private_shape_in_any_published_file_is_refused_without_printing_it(self):
        for name in ("index.html", "robots.txt", "sitemap.xml", "style.css", "assets/mark.svg", "assets/mark.png"):
            for label, string in (("home path", HOME), ("temp path", TEMP), ("email", EMAIL)):
                with self.subTest(file=name, what=label):
                    found = self.problems(name, self.clean[name] + f" {string} ".encode("utf-8"))
                    self.assertTrue(found)
                    self.assertFalse([line for line in found if string in line], "a report must not repeat what it found")
                    self.assertTrue(all(name in line for line in found))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_stylesheet_may_not_import_load_a_font_or_name_a_url(self):
        css = self.clean["style.css"].decode("utf-8")
        for label, rule in (("an import", '@import "x.css";'), ("a font file", '@font-face { font-family: x; src: local(x); }'),
                            ("an address", "p { background: url(/assets/mark.svg); }")):
            with self.subTest(label):
                self.assertTrue(self.problems("style.css", css + rule + "\n"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_image_file_may_not_carry_a_script_or_a_link_out(self):
        svg = self.clean["assets/mark.svg"].decode("utf-8")
        for label, snippet in (("a script", "<script>x()</script>"), ("a link out", '<a href="https://evil.example/">x</a>'),
                               ("an event handler", '<rect onload="x()" width="1" height="1"/>'),
                               ("a javascript address", '<a href="javascript:x()">x</a>')):
            with self.subTest(label):
                self.assertTrue(self.problems("assets/mark.svg", svg.replace("</svg>", snippet + "</svg>")))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_on_the_list_or_a_missing_one_is_a_problem(self):
        self.assertTrue(self.generator.check_output({**self.clean, "notes.txt": b"x"}))
        self.assertTrue(self.generator.check_output({k: v for k, v in self.clean.items() if k != "404.html"}))


class ApprovedExceptions(unittest.TestCase):
    """The output check allows the one footer link, and the one counter script only when a website id is set, and no more."""

    @classmethod
    def setUpClass(cls):
        cls.repo = readme_repo_url()
        cls.off = tree_bytes(fresh_site(UMAMI_PLACEHOLDER))
        cls.on = tree_bytes(fresh_site(UMAMI_ID))
        cls.generator = load_generator()

    def problems(self, files, name, edit, umami):
        """The generator's problems for `files` with `edit` applied to the text of `name`, the id set to `umami`."""
        page = files[name].decode("utf-8")
        edited = edit(page)
        self.assertNotEqual(edited, page, "the edit must change the page")
        self.generator.UMAMI_WEBSITE_ID = umami
        return self.generator.check_output({**files, name: edited.encode("utf-8")})

    def count_state(self, umami):
        self.generator.UMAMI_WEBSITE_ID = umami
        return self.generator.check_output(self.on if umami == UMAMI_ID else self.off)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_real_output_of_each_state_passes_its_own_check(self):
        self.assertEqual(self.count_state(UMAMI_PLACEHOLDER), [])
        self.assertEqual(self.count_state(UMAMI_ID), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_second_external_link_is_refused_in_the_footer_in_the_text_and_in_the_head(self):
        for host in ("https://example.org/", "https://cloud.umami.is/", "https://github.com/someone-else/x",
                     "https://wyattbrocato.site.evil.example/", "https://evil.example/https://wyattbrocato.site/"):
            for label, edit in (
                ("footer", lambda page, h=host: page.replace("</footer>", f'<a href="{h}" rel="noopener">x</a></footer>')),
                ("text", lambda page, h=host: page.replace("<main>", f'<main><a href="{h}">x</a>')),
                ("head", lambda page, h=host: page.replace("</head>", f'<link rel="canonical" href="{h}"></head>')),
            ):
                with self.subTest(host=host, place=label):
                    self.assertTrue(self.problems(self.off, "index.html", edit, UMAMI_PLACEHOLDER))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_approved_link_is_accepted_only_as_the_one_footer_link_in_its_exact_form(self):
        wrong = {
            "without the final slash": FOOTER_URL[:-1], "over http": FOOTER_URL.replace("https", "http"),
            "with a path": FOOTER_URL + "about", "with a query": FOOTER_URL + "?x=1", "on a subdomain": FOOTER_URL.replace("//", "//www."),
            "in capitals": FOOTER_URL.upper(), "with credentials": FOOTER_URL.replace("//", "//user@"),
        }
        for label, address in wrong.items():
            with self.subTest(label):
                edit = lambda page, a=address: page.replace(FOOTER_URL, a)
                self.assertTrue(self.problems(self.off, "index.html", edit, UMAMI_PLACEHOLDER))
        for label, edit in (
            ("a second copy", lambda page: page.replace("</footer>", f'<a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></footer>')),
            ("as an image", lambda page: page.replace("</footer>", f'<img src="{FOOTER_URL}x.png" alt="x"></footer>')),
            ("as a stylesheet", lambda page: page.replace("</head>", f'<link rel="stylesheet" href="{FOOTER_URL}x.css"></head>')),
            ("with no rel", lambda page: page.replace(' rel="noopener"', "")),
            ("with another rel", lambda page: page.replace('rel="noopener"', 'rel="noopener noreferrer me"')),
            ("with an extra attribute", lambda page: page.replace('rel="noopener"', 'rel="noopener" target="_blank"')),
            ("with other text", lambda page: page.replace(FOOTER_TEXT, "Visit now")),
            ("outside the footer", lambda page: page.replace("<footer>", f'<a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a><footer>')),
            ("moved out of the footer", lambda page: page.replace(f'<p><a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></p>', "")
             .replace("<footer>", f'<a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a><footer>')),
        ):
            with self.subTest(label):
                self.assertTrue(self.problems(self.off, "index.html", edit, UMAMI_PLACEHOLDER))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_approved_link_is_refused_on_the_not_found_page(self):
        edit = lambda page: page.replace("</main>", f'<p><a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></p></main>')
        self.assertTrue(self.problems(self.off, "404.html", edit, UMAMI_PLACEHOLDER))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_no_script_is_accepted_while_the_placeholder_is_set(self):
        tag = counter_tag(UMAMI_ID)
        for label, edit in (("the counter tag", lambda page: page.replace("</head>", tag + "</head>")),
                            ("an inline script", lambda page: page.replace("</head>", "<script>x()</script></head>"))):
            with self.subTest(label):
                self.assertTrue(self.problems(self.off, "index.html", edit, UMAMI_PLACEHOLDER))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_an_id_set_the_page_must_carry_no_script_but_the_one_exact_tag(self):
        tag = counter_tag(UMAMI_ID)
        other = "223e4567-e89b-42d3-a456-426614174000"
        bad = {
            "a second counter tag": lambda page: page.replace("</head>", tag + "</head>"),
            "a script from another host": lambda page: page.replace(UMAMI_SCRIPT, "https://cdn.example/script.js"),
            "a script from a lookalike host": lambda page: page.replace(UMAMI_SCRIPT, "https://cloud.umami.is.evil.example/script.js"),
            "another file on the counter host": lambda page: page.replace(UMAMI_SCRIPT, "https://cloud.umami.is/other.js"),
            "the script over http": lambda page: page.replace(UMAMI_SCRIPT, UMAMI_SCRIPT.replace("https", "http")),
            "a different website id": lambda page: page.replace(f'data-website-id="{UMAMI_ID}"', f'data-website-id="{other}"'),
            "the domain filter left out": lambda page: page.replace(f' data-domains="{UMAMI_DOMAINS}"', ""),
            "another domain in the filter": lambda page: page.replace(f'data-domains="{UMAMI_DOMAINS}"', 'data-domains="other.example"'),
            "two domains in the filter": lambda page: page.replace(f'data-domains="{UMAMI_DOMAINS}"', f'data-domains="{UMAMI_DOMAINS},other.example"'),
            "an extra attribute": lambda page: page.replace(" defer ", " defer data-host-url=\"https://evil.example\" "),
            "a script with a body": lambda page: page.replace("></script>", ">x()</script>"),
            "an inline handler": lambda page: page.replace("<main>", '<main><p onclick="x()">x</p>'),
            "an inline script as well": lambda page: page.replace("</head>", "<script>x()</script></head>"),
            "the script in the body": lambda page: page.replace(tag, "").replace("</body>", tag + "</body>"),
            "an external font": lambda page: page.replace("</head>", '<link rel="preload" as="font" href="https://fonts.example/x.woff2"></head>'),
            "an external stylesheet": lambda page: page.replace("</head>", '<link rel="stylesheet" href="https://cdn.example/x.css"></head>'),
            "an image from the counter host": lambda page: page.replace("<main>", '<main><img src="https://cloud.umami.is/x.png" alt="x">'),
        }
        for label, edit in bad.items():
            with self.subTest(label):
                self.assertTrue(self.problems(self.on, "index.html", edit, UMAMI_ID))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_privacy_line_must_match_the_counter_and_the_footer_and_the_script_must_not_be_missing(self):
        from sitekit import PRIVACY_OFF, PRIVACY_ON
        tag = counter_tag(UMAMI_ID)
        footer = f'<p><a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></p>'
        cases = (
            ("a page that counts but says it does not", self.on, UMAMI_ID, lambda page: page.replace(PRIVACY_ON, PRIVACY_OFF)),
            ("a page that does not count but says it does", self.off, UMAMI_PLACEHOLDER, lambda page: page.replace(PRIVACY_OFF, PRIVACY_ON)),
            ("no privacy line", self.off, UMAMI_PLACEHOLDER, lambda page: page.replace(PRIVACY_OFF, "")),
            ("no footer link", self.off, UMAMI_PLACEHOLDER, lambda page: page.replace(footer, "")),
            ("the counter script missing, the line still saying it counts", self.on, UMAMI_ID, lambda page: page.replace(tag, "")),
        )
        for label, files, umami, edit in cases:
            with self.subTest(label):
                self.assertTrue(self.problems(files, "index.html", edit, umami))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_counter_script_is_refused_on_the_not_found_page_and_when_the_id_is_not_the_one_set(self):
        tag = counter_tag(UMAMI_ID)
        self.assertTrue(self.problems(self.on, "404.html", lambda page: page.replace("</head>", tag + "</head>"), UMAMI_ID))
        self.generator.UMAMI_WEBSITE_ID = UMAMI_PLACEHOLDER
        self.assertTrue(self.generator.check_output(self.on), "a page with the script is wrong while the placeholder is set")
        self.generator.UMAMI_WEBSITE_ID = UMAMI_ID
        self.assertTrue(self.generator.check_output(self.off), "a page with no script is wrong once an id is set")


class AttributeText(unittest.TestCase):
    """Text from the README that lands inside a quoted attribute must come back from an HTML parser as the same text."""

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_quotes_and_ampersands_in_an_image_description_survive_the_page(self):
        from sitekit import read_page

        alt = 'The "diagram" & its \'flow\''
        text, _ = planted([f"![{alt}](assets/how-it-works.svg)"])
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch), readme=text)
            out = Path(scratch) / "out"
            done = run_build(tree, "--out", str(out))
            self.assertEqual(done.returncode, 0, done.stderr)
            page = read_page(out, "index.html")
        self.assertEqual(len(page.find("img", alt=alt)), 1, [a.get("alt") for name, a in page.tags if name == "img"])


if __name__ == "__main__":
    unittest.main()
