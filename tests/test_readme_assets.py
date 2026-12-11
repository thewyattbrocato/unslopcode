"""The images of the landing page: every one a page references exists, every SVG is well-formed and self-contained.

The oracle is the XML parser of the standard library and the file system, not the page text: a path is followed
to a file, an SVG is parsed, and a PNG is read byte by byte for its size.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import re
import struct
import unittest
import xml.etree.ElementTree as ET

from helpers import ROOT, needs_docs, present
from readmedoc import PAGES, images_in

SVG_NS = "{http://www.w3.org/2000/svg}"
SVG_FILES = sorted((ROOT / "assets").rglob("*.svg"))
PNG_FILES = sorted((ROOT / "assets").rglob("*.png"))
EXTERNAL = re.compile(r"(https?:)?//|@import|@font-face|url\(\s*['\"]?(https?:|//)", re.IGNORECASE)


def png_size(path):
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise AssertionError(f"{path.name} is not a PNG")
    return struct.unpack(">II", data[16:24])


class ReferencedImages(unittest.TestCase):
    def test_every_image_a_page_references_is_a_file_that_exists(self):
        seen = 0
        for name in PAGES:
            page = ROOT / name
            for alt, target in images_in(page):
                with self.subTest(page=name, image=target):
                    self.assertNotRegex(target, r"^[a-z][a-z0-9+.-]*:|^//", "an image must be a committed file, not a host")
                    path = (page.parent / target.split("#")[0]).resolve()
                    self.assertTrue(path.is_file(), f"{name} references {target}, which is not a file")
                    self.assertGreater(path.stat().st_size, 0)
                    seen += 1
        floor = 4 if (ROOT / "docs" / "BRAND.md").exists() else 2
        self.assertGreaterEqual(seen, floor, "the README, the brand page (when present) and the diagram reference images")

    def test_the_readme_shows_the_mark_and_the_diagram(self):
        targets = [target for _, target in images_in(ROOT / "README.md")]
        self.assertIn("assets/brand/mark.svg", targets)
        self.assertIn("assets/how-it-works.svg", targets)

    def test_every_image_with_an_alt_attribute_or_markdown_text_has_a_description(self):
        for name in present("README.md", "docs/BRAND.md"):
            for alt, target in images_in(ROOT / name):
                if alt is None:  # a <source> in a <picture> has no alt of its own
                    continue
                with self.subTest(page=name, image=target):
                    self.assertGreaterEqual(len(alt.split()), 2, "alt text of at least two words")

    @needs_docs("docs/BRAND.md")
    def test_every_asset_is_referenced_by_a_page(self):
        referenced = set()
        for name in PAGES:
            page = ROOT / name
            for _, target in images_in(page):
                referenced.add((page.parent / target.split("#")[0]).resolve())
            for target in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf-8")):
                referenced.add((page.parent / target.split("#")[0]).resolve())
        for path in SVG_FILES + PNG_FILES:
            with self.subTest(path.name):
                self.assertIn(path.resolve(), referenced, f"{path.relative_to(ROOT)} is on no page")


class Svgs(unittest.TestCase):
    def test_there_are_svg_files_to_check(self):
        names = {path.name for path in SVG_FILES}
        self.assertLessEqual({"mark.svg", "wordmark.svg", "wordmark-dark.svg", "social-preview.svg", "how-it-works.svg"}, names)

    def test_every_svg_parses_as_xml_with_a_viewbox_and_a_title(self):
        for path in SVG_FILES:
            with self.subTest(path.name):
                root = ET.parse(path).getroot()
                self.assertEqual(root.tag, SVG_NS + "svg")
                numbers = root.get("viewBox", "").split()
                self.assertEqual(len(numbers), 4, "viewBox needs four numbers")
                self.assertTrue(all(float(n) >= 0 for n in numbers))
                self.assertGreater(float(numbers[2]), 0)
                self.assertGreater(float(numbers[3]), 0)
                titles = [child for child in root if child.tag == SVG_NS + "title"]
                self.assertEqual(len(titles), 1, "one title element as a direct child")
                self.assertTrue((titles[0].text or "").strip())

    def test_every_svg_is_self_contained(self):
        for path in SVG_FILES:
            with self.subTest(path.name):
                text = path.read_text(encoding="utf-8")
                root = ET.fromstring(text)
                # the namespace declaration is the one address an SVG may contain
                self.assertNotRegex(text.replace('xmlns="http://www.w3.org/2000/svg"', ""), EXTERNAL)
                tags = {element.tag.replace(SVG_NS, "") for element in root.iter()}
                self.assertFalse(tags & {"script", "image", "foreignObject", "use", "a"}, tags)
                for element in root.iter():
                    for name in element.attrib:
                        self.assertFalse(name.endswith("href") and not element.get(name, "").startswith("#"), name)
                        self.assertFalse(name.lower().startswith("on"), "no event handler")

    def test_text_uses_only_system_font_stacks(self):
        generic = {"system-ui", "-apple-system", "segoe ui", "roboto", "helvetica neue", "arial", "sans-serif"}
        for path in SVG_FILES:
            text = path.read_text(encoding="utf-8")
            stacks = re.findall(r'font-family="([^"]*)"', text) + re.findall(r"font-family:\s*([^;}]*)", text)
            self.assertTrue(stacks or "<text" not in text, "text needs a font stack")
            for stack in stacks:
                with self.subTest(path.name, stack=stack):
                    families = {family.strip().strip("'\"").lower() for family in stack.split(",")}
                    self.assertLessEqual(families, generic)

    def test_the_social_preview_is_1280_by_640(self):
        root = ET.parse(ROOT / "assets" / "brand" / "social-preview.svg").getroot()
        self.assertEqual(root.get("viewBox").split(), ["0", "0", "1280", "640"])
        self.assertEqual((root.get("width"), root.get("height")), ("1280", "640"))

    def test_the_mark_is_square(self):
        root = ET.parse(ROOT / "assets" / "brand" / "mark.svg").getroot()
        _, _, width, height = root.get("viewBox").split()
        self.assertEqual(width, height)


class PngCopies(unittest.TestCase):
    def test_the_png_copies_have_the_sizes_their_svg_asks_for(self):
        self.assertEqual(png_size(ROOT / "assets" / "brand" / "social-preview.png"), (1280, 640))
        self.assertEqual(png_size(ROOT / "assets" / "brand" / "mark.png"), (512, 512))

    def test_each_png_has_an_svg_of_the_same_name_and_proportions(self):
        for png in PNG_FILES:
            with self.subTest(png.name):
                svg = png.with_suffix(".svg")
                self.assertTrue(svg.is_file(), "the SVG is the source of the PNG")
                _, _, width, height = (float(n) for n in ET.parse(svg).getroot().get("viewBox").split())
                pixels = png_size(png)
                self.assertAlmostEqual(pixels[0] / pixels[1], width / height, places=6)


if __name__ == "__main__":
    unittest.main()
