"""scripts/build_site.py builds the one-page site, and the committed site/ folder is exactly what it builds.

Every test runs the generator as a command (in isolated mode, from a folder that is not the repository, on a scratch
tree that holds only the files the generator may read) and judges the result with oracles written here: Python's own
HTML parser, the README read line by line, the brand files read from disk, and the plan's list of eleven files.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import ast
import http.server
import re
import shutil
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from helpers import ROOT, SKILL
from readmedoc import fenced_blocks
from sitekit import (BUILD, COPIED, FOOTER_TEXT, FOOTER_URL, PRIVACY_OFF, PRIVACY_ON, PUBLISHED, README, SITE, UMAMI_ID,
                     UMAMI_DOMAINS, UMAMI_PLACEHOLDER, UMAMI_SCRIPT, Doc, counter_tag, fresh_site, make_tree, read_page, readme_lines,
                     readme_repo_url, run_build, set_umami_id, tree_bytes)


def slug(heading: str) -> str:
    """The anchor a repository host gives a heading: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^a-z0-9 -]", "", heading.lower()).replace(" ", "-")


def readme_parts():
    """(name, tagline, nav as (target, label), headings, body lines) read straight from the README."""
    lines = readme_lines()
    first = next(i for i, line in enumerate(lines) if line.startswith("## "))
    head = "\n".join(lines[:first])
    name = re.search(r"<h1 align=\"center\">([^<]+)</h1>", head).group(1)
    tagline = re.search(r"<strong>([^<]+)</strong>", head).group(1)
    nav = re.findall(r'<a href="([^"]+)">([^<]+)</a>', head)
    headings = [line[3:] for line in lines[first:] if line.startswith("## ")]
    return name, tagline, nav, headings, lines[first:]


def readme_words() -> list:
    """The words a reader sees in the README below its header block: Markdown marks removed, images not counted."""
    out, fenced = [], False
    for line in readme_parts()[4]:
        if line.startswith("```"):
            fenced = not fenced
        elif fenced:
            out.append(line)
        elif not re.fullmatch(r"!\[[^\]]*\]\([^)]*\)", line):
            line = re.sub(r"^(## |- )", "", line)
            line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
            out.append(line.replace("**", "").replace("`", ""))
    return " ".join(out).split()


def expected_href(target: str) -> str:
    if target.startswith("#"):
        return target
    if target in {source: published for published, source in COPIED.items()}:
        return "/" + {source: published for published, source in COPIED.items()}[target]
    return f"{readme_repo_url()}/blob/main/{target}"


def png_size(path: Path) -> tuple:
    return struct.unpack(">II", path.read_bytes()[16:24])


def svg_size(path: Path) -> tuple:
    root = ET.fromstring(path.read_bytes())
    return int(root.get("width")), int(root.get("height"))


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = fresh_site()
        cls.index = read_page(cls.out, "index.html")
        cls.not_found = read_page(cls.out, "404.html")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_committed_site_is_byte_for_byte_a_fresh_build(self):
        self.assertTrue(SITE.is_dir(), "site/ is not committed")
        self.assertEqual(tree_bytes(self.out), tree_bytes(SITE))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_two_builds_give_the_same_bytes_and_a_rebuild_over_the_output_changes_nothing(self):
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            first, second = Path(scratch) / "a", Path(scratch) / "b"
            self.assertEqual(run_build(tree, "--out", str(first)).returncode, 0)
            self.assertEqual(run_build(tree, "--out", str(second)).returncode, 0)
            self.assertEqual(tree_bytes(first), tree_bytes(second))
            self.assertEqual(run_build(tree, "--out", str(first)).returncode, 0)
            self.assertEqual(tree_bytes(first), tree_bytes(second))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_publishes_exactly_the_eleven_files_of_the_plan_and_nothing_else(self):
        self.assertEqual(set(tree_bytes(self.out)), PUBLISHED)
        self.assertEqual(set(tree_bytes(SITE)), PUBLISHED)
        self.assertEqual(len(PUBLISHED), 11)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_brand_files_are_copied_byte_for_byte_from_their_sources(self):
        built = tree_bytes(self.out)
        for published, source in COPIED.items():
            with self.subTest(published):
                self.assertEqual(built[published], (ROOT / source).read_bytes())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_it_lists_what_it_wrote_in_sorted_order(self):
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            done = run_build(tree, "--out", str(Path(scratch) / "out"))
        lines = done.stdout.splitlines()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([line.strip() for line in lines[1:]], sorted(PUBLISHED))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_readme_with_windows_line_endings_gives_the_same_site(self):
        text = README.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch), readme=text.replace("\n", "\r\n"))
            done = run_build(tree, "--out", str(Path(scratch) / "out"))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(tree_bytes(Path(scratch) / "out"), tree_bytes(self.out))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_generator_reads_only_the_readme_the_brand_files_and_the_name_constants(self):
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            present = sorted(path.relative_to(tree).as_posix() for path in tree.rglob("*") if path.is_file())
            self.assertFalse([name for name in present if name.startswith(("docs/", "tests/", "release/"))], present)
            self.assertEqual(run_build(tree, "--out", str(Path(scratch) / "out")).returncode, 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_unknown_option_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as scratch:
            done = run_build(make_tree(Path(scratch)), "--publish")
        self.assertEqual(done.returncode, 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_script_parses_with_the_grammar_of_python_3_10(self):
        ast.parse(BUILD.read_text(encoding="utf-8"), feature_version=(3, 10))


class CheckMode(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tree = make_tree(Path(scratch.name))
        self.site = self.tree / "site"
        self.assertEqual(run_build(self.tree).returncode, 0)

    def check(self):
        return run_build(self.tree, "--check")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_fresh_build_passes_the_check_and_the_default_folder_is_site(self):
        self.assertEqual(set(tree_bytes(self.site)), PUBLISHED)
        done = self.check()
        self.assertEqual((done.returncode, done.stderr), (0, ""))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_changed_file_is_reported_and_left_as_it_was(self):
        page = self.site / "index.html"
        page.write_bytes(page.read_bytes() + b"<!-- edited by hand -->\n")
        before = tree_bytes(self.site)
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("changed: index.html", done.stdout + done.stderr)
        self.assertEqual(tree_bytes(self.site), before)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_file_is_reported(self):
        (self.site / "style.css").unlink()
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertIn("missing: style.css", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_file_that_is_not_on_the_list_is_reported_wherever_it_is(self):
        (self.site / "assets" / "extra.svg").write_text("<svg/>", encoding="utf-8")
        (self.site / "notes.txt").write_text("x", encoding="utf-8")
        (self.site / "deeper").mkdir()
        (self.site / "deeper" / "more.txt").write_text("x", encoding="utf-8")
        done = self.check()
        self.assertEqual(done.returncode, 1)
        report = done.stdout + done.stderr
        for name in ("assets/extra.svg", "notes.txt", "deeper/more.txt"):
            self.assertIn(f"unlisted: {name}", report)
        listed = [line.split("unlisted: ")[1] for line in report.splitlines() if "unlisted: " in line]
        self.assertEqual(listed, sorted(listed))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_missing_site_folder_fails_the_check_and_is_not_created(self):
        shutil.rmtree(self.site)
        done = self.check()
        self.assertEqual(done.returncode, 1)
        self.assertFalse(self.site.exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_build_into_a_folder_with_an_unlisted_file_refuses_and_writes_nothing(self):
        (self.site / "style.css").write_text("stale", encoding="utf-8")
        (self.site / "notes.txt").write_text("x", encoding="utf-8")
        before = tree_bytes(self.site)
        done = run_build(self.tree)
        self.assertEqual(done.returncode, 1)
        self.assertIn("unlisted: notes.txt", done.stdout + done.stderr)
        self.assertEqual(tree_bytes(self.site), before)


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = fresh_site()
        cls.index = read_page(cls.out, "index.html")
        cls.not_found = read_page(cls.out, "404.html")
        cls.name, cls.tagline, cls.nav, cls.headings, _ = readme_parts()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_home_page_has_the_structure_a_page_needs(self):
        page = self.index
        self.assertEqual(page.doctype.lower(), "doctype html")
        self.assertEqual(page.find("html")[0].get("lang"), "en")
        self.assertEqual(page.count("title"), 1)
        self.assertEqual(page.title, f"{self.name}: {self.tagline}")
        self.assertEqual(page.count("h1"), 1)
        self.assertEqual(page.h1_alts, [self.name])
        self.assertEqual(page.meta[("name", "description")], self.tagline)
        self.assertEqual(page.meta[("name", "viewport")], "width=device-width, initial-scale=1")
        self.assertEqual(page.meta[("name", "color-scheme")], "light dark")
        self.assertTrue(page.find("meta", charset="utf-8"))
        self.assertEqual(page.count("main"), 1)
        self.assertEqual(page.count("nav"), 1)
        self.assertEqual([tag for tag, _ in page.tags if tag in {"h3", "h4", "h5", "h6"}], [])
        self.assertEqual(len(page.ids), len(set(page.ids)))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_image_has_alt_text_and_the_size_of_its_file(self):
        images = [attrs for tag, attrs in self.index.tags if tag == "img"]
        self.assertEqual(len(images), 2)  # the wordmark and the diagram
        sizes = {"/assets/wordmark.svg": svg_size(ROOT / "assets/brand/wordmark.svg"),
                 "/assets/how-it-works.svg": svg_size(ROOT / "assets/how-it-works.svg")}
        for attrs in images:
            with self.subTest(attrs["src"]):
                self.assertTrue((attrs.get("alt") or "").strip(), "an image with no alt text")
                self.assertEqual((int(attrs["width"]), int(attrs["height"])), sizes[attrs["src"]])
        self.assertTrue(self.index.find("source", media="(prefers-color-scheme: dark)", srcset="/assets/wordmark-dark.svg"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_headings_are_the_readmes_with_the_anchors_the_readme_links_to(self):
        h2 = [attrs for tag, attrs in self.index.tags if tag == "h2"]
        self.assertEqual([attrs["id"] for attrs in h2], [slug(heading) for heading in self.headings])
        text = "".join(self.index.main_chunks)
        for heading in self.headings:
            self.assertIn(heading, text)
        for target, _ in self.nav:
            if target.startswith("#"):
                self.assertIn(target[1:], self.index.ids)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_page_says_what_the_readme_says_and_nothing_else(self):
        self.assertEqual(self.index.main_words, readme_words())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_tagline_and_the_navigation_come_from_the_readme(self):
        tagline = [attrs for tag, attrs in self.index.tags if tag == "p" and attrs.get("class") == "tagline"]
        self.assertEqual(len(tagline), 1)
        self.assertIn(self.tagline, re.sub(r"\s+", " ", Path(self.out / "index.html").read_text(encoding="utf-8")))
        links = [(href, text.strip()) for href, text, region in self.index.anchors if region == "nav"]
        self.assertEqual(links, [(expected_href(target), label) for target, label in self.nav])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_links_in_the_text_are_the_readmes_with_files_pointing_at_the_repository(self):
        body = "\n".join(readme_parts()[4])
        text = re.sub(r"```.*?```", "", body, flags=re.DOTALL)
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        wanted = [expected_href(target) for _, target in re.findall(r"\[((?:[^\]]|\n)+)\]\(([^)]+)\)", text)]
        found = [href for href, _, region in self.index.anchors if region == "main"]
        self.assertEqual(found, wanted)
        self.assertTrue(any(href.startswith(readme_repo_url() + "/blob/main/") for href in found))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_diagram_is_the_readmes_image_with_its_alt_text(self):
        readme_alt, readme_src = re.search(r"^!\[([^\]]+)\]\(([^)]+)\)$", "\n".join(readme_parts()[4]), re.MULTILINE).groups()
        figure = [attrs for tag, attrs in self.index.tags if tag == "img" and attrs["src"] == expected_href(readme_src)]
        self.assertEqual([attrs["alt"] for attrs in figure], [readme_alt])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_code_block_is_the_readmes_verbatim(self):
        wanted = [body.rstrip("\n") for _, body in fenced_blocks(README.read_text(encoding="utf-8"))]
        text = (self.out / "index.html").read_text(encoding="utf-8")
        import html
        found = [html.unescape(match) for match in re.findall(r"<pre[^>]*><code>(.*?)</code></pre>", text, re.DOTALL)]
        self.assertEqual(found, wanted)
        self.assertEqual(len(found), 4)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_internal_link_and_asset_reference_resolves_to_a_published_file(self):
        repo = readme_repo_url()
        # Both counter states are built with a temporary id in a scratch copy, so the test is right whatever id the
        # committed generator holds: with the placeholder nothing leaves the site; with an id set exactly one script may.
        states = {"placeholder": (fresh_site(UMAMI_PLACEHOLDER), None), "counting": (fresh_site(UMAMI_ID), UMAMI_ID)}
        for state, (out, website) in states.items():
            pages = (("index.html", read_page(out, "index.html")), ("404.html", read_page(out, "404.html")))
            origin = pages[0][1].find("link", rel="canonical")[0]["href"].rstrip("/")
            expected = [] if website is None else [({"defer": None, "src": UMAMI_SCRIPT, "data-website-id": website, "data-domains": UMAMI_DOMAINS}, True)]
            self.assertEqual(pages[0][1].scripts, expected, state)
            self.assertEqual(pages[1][1].scripts, [], state)
            for name, page in pages:
                self.assertTrue(page.urls, name)
                for tag, attribute, value in page.urls:
                    with self.subTest(state=state, page=name, tag=tag, value=value):
                        if value.startswith("#"):
                            self.assertIn(value[1:], page.ids)
                        elif value.startswith("/") and not value.startswith("//"):
                            self.assertIn(value.lstrip("/") or "index.html", PUBLISHED)
                        elif value.startswith(origin + "/"):
                            self.assertIn(value[len(origin) + 1:] or "index.html", PUBLISHED)
                        elif value == FOOTER_URL and name == "index.html":
                            pass  # the one approved link out; test_the_footer_is_the_approved_line_and_link holds it to one
                        elif (tag, attribute, value, name, website is not None) == ("script", "src", UMAMI_SCRIPT, "index.html", True):
                            pass  # the counter, allowed only when an id is set; the scripts assertion above holds it to exactly one
                        else:
                            self.assertTrue(value == repo or value.startswith(repo + "/"), f"{value} leaves the site")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_nothing_on_either_page_can_run_code_or_load_from_elsewhere(self):
        for name, page in (("index.html", self.index), ("404.html", self.not_found)):
            tags = {tag for tag, _ in page.tags}
            self.assertFalse(tags & {"style", "iframe", "frame", "object", "embed", "form", "base"}, name)
            self.assertLessEqual(page.count("script"), 1 if name == "index.html" else 0, name)
            for tag, attrs in page.tags:
                self.assertFalse([key for key in attrs if key == "style" or key.startswith("on")], (name, tag))
            sheets = [attrs["href"] for attrs in page.find("link", rel="stylesheet")]
            self.assertEqual(sheets, ["/style.css"], name)
            self.assertNotIn("http-equiv", {key for tag, attrs in page.tags if tag == "meta" for key in attrs})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_link_card_tags_point_at_the_preview_image_and_the_canonical_address(self):
        page = self.index
        canonical = page.find("link", rel="canonical")[0]["href"]
        self.assertRegex(canonical, r"^https://[a-z0-9-]+(\.[a-z0-9-]+)+/$")
        self.assertEqual(canonical.split("//")[1].split(".")[0], SKILL.name)
        image = canonical + "assets/social-preview.png"
        width, height = png_size(ROOT / "assets/brand/social-preview.png")
        expected = {("property", "og:url"): canonical, ("property", "og:image"): image,
                    ("property", "og:image:width"): str(width), ("property", "og:image:height"): str(height),
                    ("property", "og:type"): "website", ("property", "og:description"): self.tagline,
                    ("name", "twitter:card"): "summary_large_image", ("name", "twitter:image"): image,
                    ("name", "twitter:description"): self.tagline}
        for key, value in expected.items():
            with self.subTest(key):
                self.assertEqual(page.meta.get(key), value)
        self.assertEqual((width, height), (1280, 640))
        self.assertTrue(page.find("link", rel="icon", href="/assets/mark.svg"))
        self.assertTrue(page.find("link", rel="icon", href="/assets/mark.png"))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_not_found_page_is_small_and_tells_search_engines_to_skip_it(self):
        page = self.not_found
        self.assertEqual(page.find("html")[0].get("lang"), "en")
        self.assertEqual(page.count("h1"), 1)
        self.assertEqual(page.meta[("name", "robots")], "noindex")
        self.assertEqual(page.count("title"), 1)
        self.assertIn("/", [href for href, _, _ in page.anchors])
        self.assertIn(readme_repo_url(), [href for href, _, _ in page.anchors])
        self.assertIn("That page does not exist.", re.sub(r"<[^>]+>", "", (self.out / "404.html").read_text(encoding="utf-8")))
        for attrs in (a for t, a in page.tags if t == "img"):
            self.assertTrue((attrs.get("alt") or "").strip())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_robots_and_sitemap_name_the_one_address_the_pages_name(self):
        canonical = self.index.find("link", rel="canonical")[0]["href"]
        robots = (self.out / "robots.txt").read_text(encoding="utf-8")
        self.assertEqual(robots, f"User-agent: *\nAllow: /\nSitemap: {canonical}sitemap.xml\n")
        root = ET.fromstring((self.out / "sitemap.xml").read_bytes())
        space = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
        self.assertEqual(root.tag, space + "urlset")
        self.assertEqual([[child.tag for child in url] for url in root], [[space + "loc"]])
        self.assertEqual([url.find(space + "loc").text for url in root], [canonical])
        self.assertEqual(self.index.meta[("property", "og:url")], canonical)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_generated_files_end_with_one_newline_use_lf_and_carry_no_date(self):
        for name in ("index.html", "404.html", "style.css", "robots.txt", "sitemap.xml"):
            data = (self.out / name).read_bytes()
            with self.subTest(name):
                self.assertTrue(data.endswith(b"\n") and not data.endswith(b"\n\n"))
                self.assertNotIn(b"\r", data)
        dates = rb"20[0-9]{2}-[0-9]{2}-[0-9]{2}"
        for name in ("404.html", "style.css", "robots.txt", "sitemap.xml"):
            self.assertNotRegex((self.out / name).read_bytes(), dates, name)
        # the home page holds the dates the README's own sample output holds, and no other
        self.assertEqual(re.findall(dates, (self.out / "index.html").read_bytes()), re.findall(dates, README.read_bytes()))


class Footer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.states = {"placeholder": read_page(fresh_site(UMAMI_PLACEHOLDER), "index.html"),
                      "counting": read_page(fresh_site(UMAMI_ID), "index.html")}
        cls.not_found = read_page(fresh_site(UMAMI_ID), "404.html")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_footer_is_the_approved_line_and_link_in_both_states(self):
        for state, page in self.states.items():
            with self.subTest(state):
                self.assertEqual(page.count("footer"), 1)
                links = [(href, text, rel) for (href, text, region), rel in zip(page.anchors, page.anchor_rels) if region == "footer"]
                self.assertEqual(links, [(FOOTER_URL, FOOTER_TEXT, "noopener")])
                self.assertIn(FOOTER_TEXT.split(), [page.footer_words[i:i + 4] for i in range(len(page.footer_words))])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_approved_link_is_the_only_address_on_the_page_that_is_not_the_sites_or_the_repositorys(self):
        repo, origin = readme_repo_url(), "https://" + SKILL.name + ".wyattbrocato.site"
        for state, page in self.states.items():
            outside = [value for tag, _, value in page.urls
                       if tag != "script" and not value.startswith(("/", "#")) and not value.startswith(origin) and value != repo
                       and not value.startswith(repo + "/")]
            with self.subTest(state):
                self.assertEqual(outside, [FOOTER_URL])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_not_found_page_carries_no_footer_link_and_no_script(self):
        self.assertEqual(self.not_found.count("footer"), 0)
        self.assertEqual(self.not_found.count("script"), 0)
        self.assertNotIn(FOOTER_URL, [value for _, _, value in self.not_found.urls])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_footer_sits_after_the_main_text_and_does_not_change_it(self):
        text = (fresh_site(UMAMI_ID) / "index.html").read_text(encoding="utf-8")
        self.assertLess(text.index("</main>"), text.index("<footer"))
        for page in self.states.values():
            self.assertEqual(page.main_words, readme_words())


class Counter(unittest.TestCase):
    """The visitor counter is off until a real website id is put in the one place the generator reads it."""

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_the_placeholder_the_page_makes_no_counter_request_and_says_it_uses_no_analytics(self):
        out = fresh_site(UMAMI_PLACEHOLDER)
        page = read_page(out, "index.html")
        self.assertEqual(page.count("script"), 0)
        self.assertEqual(page.privacy, PRIVACY_OFF)
        for name, data in tree_bytes(out).items():
            if name.endswith((".html", ".css", ".txt", ".xml")):
                with self.subTest(name):
                    self.assertNotIn(b"umami", data.lower())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_with_a_website_id_the_page_loads_exactly_one_script_from_the_one_host_and_says_so(self):
        out = fresh_site(UMAMI_ID)
        page = read_page(out, "index.html")
        self.assertEqual(page.scripts, [({"defer": None, "src": UMAMI_SCRIPT, "data-website-id": UMAMI_ID, "data-domains": UMAMI_DOMAINS}, True)])
        self.assertEqual(page.privacy, PRIVACY_ON)
        text = (out / "index.html").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"<script\b", text)), 1)
        self.assertEqual(re.findall(r"https://[^\s\"'<>]*umami[^\s\"'<>]*", text), [UMAMI_SCRIPT])
        self.assertIn(counter_tag(UMAMI_ID), text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_id_changes_the_page_and_nothing_else(self):
        off, on = tree_bytes(fresh_site(UMAMI_PLACEHOLDER)), tree_bytes(fresh_site(UMAMI_ID))
        self.assertEqual({name for name in off if off[name] != on[name]}, {"index.html"})

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_value_that_is_neither_the_placeholder_nor_a_website_id_is_refused_and_nothing_is_written(self):
        for bad in ("", "123", UMAMI_ID.upper(), UMAMI_ID + "x", "https://cloud.umami.is/x", "a b", "<script>"):
            with self.subTest(bad):
                with tempfile.TemporaryDirectory() as scratch:
                    tree = make_tree(Path(scratch))
                    set_umami_id(tree, bad)
                    done = run_build(tree, "--out", str(Path(scratch) / "out"))
                    self.assertEqual(done.returncode, 1, done.stdout)
                    self.assertIn("UMAMI_WEBSITE_ID", done.stderr)
                    self.assertNotIn("Traceback", done.stderr)
                    self.assertFalse((Path(scratch) / "out").exists())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_environment_cannot_set_the_id(self):
        import os
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            set_umami_id(tree, UMAMI_PLACEHOLDER)
            import subprocess, sys
            env = {**os.environ, "UMAMI_WEBSITE_ID": UMAMI_ID, "UMAMI_ID": UMAMI_ID}
            done = subprocess.run([sys.executable, "-B", "-I", str(tree / "scripts" / "build_site.py"), "--out", str(Path(scratch) / "out")],
                                  capture_output=True, text=True, env=env, cwd=scratch)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(read_page(Path(scratch) / "out", "index.html").count("script"), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_committed_site_is_in_one_consistent_state(self):
        page = read_page(SITE, "index.html")
        if page.scripts:
            self.assertEqual(len(page.scripts), 1)
            attrs, in_head = page.scripts[0]
            self.assertTrue(in_head)
            self.assertEqual((attrs["src"], set(attrs)), (UMAMI_SCRIPT, {"defer", "src", "data-website-id", "data-domains"}))
            self.assertEqual(attrs["data-domains"], UMAMI_DOMAINS)
            self.assertRegex(attrs["data-website-id"], r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
            self.assertEqual(page.privacy, PRIVACY_ON)
        else:
            self.assertEqual(page.privacy, PRIVACY_OFF)


class Freshness(unittest.TestCase):
    """--check covers both counter states: a site built in one state is stale for the generator set to the other."""

    def check_after(self, built_with, now_with):
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            set_umami_id(tree, built_with)
            self.assertEqual(run_build(tree).returncode, 0)
            self.assertEqual(run_build(tree, "--check").returncode, 0, "a fresh build must pass its own check")
            set_umami_id(tree, now_with)
            return run_build(tree, "--check")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_built_with_an_id_is_stale_once_the_placeholder_is_back(self):
        done = self.check_after(UMAMI_ID, UMAMI_PLACEHOLDER)
        self.assertEqual(done.returncode, 1)
        self.assertIn("changed: index.html", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_site_built_with_the_placeholder_is_stale_once_an_id_is_set(self):
        done = self.check_after(UMAMI_PLACEHOLDER, UMAMI_ID)
        self.assertEqual(done.returncode, 1)
        self.assertIn("changed: index.html", done.stdout + done.stderr)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_edited_readme_makes_the_committed_site_stale(self):
        with tempfile.TemporaryDirectory() as scratch:
            tree = make_tree(Path(scratch))
            self.assertEqual(run_build(tree).returncode, 0)
            readme = tree / "README.md"
            readme.write_text(readme.read_text(encoding="utf-8").replace("## More", "## More\n\nAn added sentence.", 1), encoding="utf-8")
            done = run_build(tree, "--check")
            self.assertEqual(done.returncode, 1)
            self.assertIn("changed: index.html", done.stdout + done.stderr)
            self.assertIn("is not what a build writes", done.stderr)


class Served(unittest.TestCase):
    """site/ served by the standard library's static server on the loopback address, the way a host serves it."""

    @classmethod
    def setUpClass(cls):
        cls.root = fresh_site(UMAMI_ID)
        root = cls.root

        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, directory=str(root), **kwargs)

            def log_message(self, *args):
                pass

            def send_error(self, code, message=None, explain=None):
                if code != 404:
                    return super().send_error(code, message, explain)
                body = (root / "404.html").read_bytes()
                self.send_response(404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def fetch(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as answer:
                return answer.status, answer.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_internal_link_and_asset_of_both_pages_is_served_with_status_200(self):
        origin = "https://" + SKILL.name + ".wyattbrocato.site"
        seen = set()
        for name in ("index.html", "404.html"):
            for _, _, value in read_page(self.root, name).urls:
                if value.startswith("#") or not (value.startswith("/") or value.startswith(origin)):
                    continue
                seen.add(value[len(origin):] if value.startswith(origin) else value)
        self.assertGreaterEqual(len(seen), 7)
        for path in sorted(seen | {"/robots.txt", "/sitemap.xml", "/assets/social-preview.png"}):
            with self.subTest(path):
                status, body = self.fetch(path.split("#")[0])
                self.assertEqual(status, 200)
                self.assertTrue(body)
        self.assertEqual(self.fetch("/")[1], (self.root / "index.html").read_bytes())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_that_is_not_published_gets_status_404_and_the_404_page(self):
        for path in ("/made-up-path", "/assets/secret.svg", "/docs/BRAND.md", "/scripts/build_site.py", "/netlify.toml"):
            with self.subTest(path):
                status, body = self.fetch(path)
                self.assertEqual(status, 404)
                self.assertEqual(body, (self.root / "404.html").read_bytes())


if __name__ == "__main__":
    unittest.main()
