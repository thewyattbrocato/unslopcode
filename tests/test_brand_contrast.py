"""Brand contrast: the palette in docs/BRAND.md and the fills in the SVG files meet WCAG AA for text.

The contrast ratio is computed here from the WCAG 2 definition (relative luminance of the sRGB colour, then
(lighter + 0.05) / (darker + 0.05)); nothing in the repository computes it, so the numbers printed in the brand page are
checked against this implementation and not against themselves. The SVG side is read through the XML parser: each
`<text>` is matched with the topmost shape that contains it, in both the light and the dark colour scheme.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

from helpers import ROOT, needs_docs

SVG_NS = "{http://www.w3.org/2000/svg}"
AA_TEXT = 4.5
HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")
SVG_FILES = sorted((ROOT / "assets").rglob("*.svg"))


def luminance(colour: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def ratio(foreground: str, background: str) -> float:
    a, b = luminance(foreground), luminance(background)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def brand_page() -> str:
    return (ROOT / "docs" / "BRAND.md").read_text(encoding="utf-8")


PALETTE_FILE = ROOT / "assets" / "brand" / "palette.json"


def palette() -> dict:
    """Name -> upper-case hex, from assets/brand/palette.json."""
    return json.loads(PALETTE_FILE.read_text(encoding="utf-8"))["palette"]


def documented_pairs() -> list:
    """(use, foreground name, foreground hex, background name, background hex, ratio) from assets/brand/palette.json."""
    return [tuple(pair) for pair in json.loads(PALETTE_FILE.read_text(encoding="utf-8"))["contrast"]]


def page_palette() -> dict:
    """Name -> upper-case hex, from the palette table of docs/BRAND.md."""
    section = brand_page().split("## Palette", 1)[1].split("###", 1)[0]
    found = {}
    for line in section.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 3 and HEX.fullmatch(cells[1]):
            found[cells[0].lower()] = cells[1].upper()
    return found


def page_pairs() -> list:
    """(use, foreground name, foreground hex, background name, background hex, ratio) from the contrast table of docs/BRAND.md."""
    section = brand_page().split("### Contrast", 1)[1].split("\n## ", 1)[0]
    pair = re.compile(r"^\|\s*(.+?)\s*\|\s*([A-Za-z ]+?)\s+(#[0-9A-Fa-f]{6})\s*\|\s*([A-Za-z ]+?)\s+(#[0-9A-Fa-f]{6})\s*\|\s*(\d+\.\d):1\s*\|$")
    return [(m[1], m[2].lower(), m[3].upper(), m[4].lower(), m[5].upper(), float(m[6]))
            for m in map(pair.match, section.splitlines()) if m]


# ---- reading an SVG -------------------------------------------------------------------------------------------

def parse_css(text: str) -> list:
    """[(class name, {property: value}, in a dark-scheme media block)] for the `.class { ... }` rules of a style sheet."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    rules = []

    def add(body: str, dark: bool):
        for selector, declarations in re.findall(r"([^{}]+)\{([^{}]*)\}", body):
            properties = dict(
                (name.strip(), value.strip()) for name, _, value in (d.partition(":") for d in declarations.split(";")) if value)
            for part in selector.split(","):
                part = part.strip()
                if part.startswith("."):
                    rules.append((part[1:], properties, dark))

    position = 0
    for media in re.finditer(r"@media\s*\(([^)]*)\)\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", text):
        add(text[position:media.start()], False)  # source order matters: a later rule wins
        add(media.group(2), "dark" in media.group(1))
        position = media.end()
    add(text[position:], False)
    return rules


def colour_of(element, prop: str, rules: list, dark: bool):
    """The colour a property resolves to for one element: a presentation attribute, then class rules in order."""
    value = element.get(prop)
    for name in element.get("class", "").split():
        for rule_name, properties, in_dark in rules:
            if rule_name == name and prop in properties and (dark or not in_dark):
                value = properties[prop]
    return value


def transform(element, point):
    """Apply one translate(...) and scale(...) of the element's own transform attribute to a point."""
    x, y = point
    spec = element.get("transform", "")
    for name, args in reversed(re.findall(r"(translate|scale)\(([^)]*)\)", spec)):  # the last one applies first
        numbers = [float(n) for n in re.split(r"[\s,]+", args.strip())]
        if name == "translate":
            x, y = x + numbers[0], y + (numbers[1] if len(numbers) > 1 else 0)
        else:
            sx = numbers[0]
            sy = numbers[1] if len(numbers) > 1 else sx
            x, y = x * sx, y * sy
    return x, y


def text_pairs(path, dark: bool) -> list:
    """[(foreground, background, text)] for every run of text in an SVG, in one colour scheme."""
    root = ET.parse(path).getroot()
    rules = []
    for style in root.iter(SVG_NS + "style"):
        rules += parse_css(style.text or "")
    shapes, pairs = [], []

    def walk(element, parents):
        chain = parents + [element]
        tag = element.tag.replace(SVG_NS, "")
        if tag in ("rect", "circle"):
            fill = colour_of(element, "fill", rules, dark)
            if fill and fill != "none":
                if tag == "rect":
                    x, y = float(element.get("x", 0)), float(element.get("y", 0))
                    corners = [(x, y), (x + float(element.get("width")), y + float(element.get("height")))]
                else:
                    cx, cy, r = (float(element.get(k)) for k in ("cx", "cy", "r"))
                    corners = [(cx - r, cy - r), (cx + r, cy + r)]
                for ancestor in reversed(chain[:-1]):
                    corners = [transform(ancestor, corner) for corner in corners]
                shapes.append((corners[0], corners[1], fill))
        if tag in ("text", "tspan") and (element.text or "").strip():
            owner = next(e for e in reversed(chain) if e.tag == SVG_NS + "text")
            point = (float(owner.get("x")), float(owner.get("y")) - 4)
            for ancestor in reversed(chain[:chain.index(owner)]):
                point = transform(ancestor, point)
            fill = next(c for c in (colour_of(e, "fill", rules, dark) for e in reversed(chain)) if c)
            behind = [fill_ for (x0, y0), (x1, y1), fill_ in shapes if x0 <= point[0] <= x1 and y0 <= point[1] <= y1]
            if not behind:
                raise AssertionError(f"{path.name}: text {element.text.strip()!r} sits on no filled shape")
            pairs.append((fill, behind[-1], element.text.strip()))
        for child in element:
            walk(child, chain)

    walk(root, [])
    return pairs


def hexes_in(path) -> set:
    return {found.upper() for found in HEX.findall(path.read_text(encoding="utf-8"))}


class ThePaletteOfTheBrandPage(unittest.TestCase):
    def test_the_palette_names_its_colours_and_each_is_a_six_digit_hex(self):
        colours = palette()
        self.assertGreaterEqual(len(colours), 8)
        self.assertEqual(len(set(colours.values())), len(colours), "no two names share a colour")

    def test_every_documented_pair_uses_a_palette_colour_under_its_own_name(self):
        colours = palette()
        pairs = documented_pairs()
        self.assertGreaterEqual(len(pairs), 10)
        for use, fg_name, fg, bg_name, bg, _ in pairs:
            with self.subTest(use):
                self.assertEqual(colours.get(fg_name), fg)
                self.assertEqual(colours.get(bg_name), bg)

    def test_every_documented_text_pair_reaches_aa_and_prints_the_ratio_it_has(self):
        for use, _, fg, _, bg, printed in documented_pairs():
            with self.subTest(use):
                computed = ratio(fg, bg)
                self.assertGreaterEqual(computed, AA_TEXT, f"{fg} on {bg} is {computed:.2f}:1")
                self.assertLessEqual(abs(computed - printed), 0.051, f"the page says {printed}:1, it is {computed:.2f}:1")

    def test_the_ratio_function_matches_two_known_values(self):
        self.assertAlmostEqual(ratio("#000000", "#FFFFFF"), 21.0, places=6)
        self.assertAlmostEqual(ratio("#767676", "#FFFFFF"), 4.54, places=2)  # the usual AA grey on white
        self.assertLess(ratio("#777777", "#FFFFFF"), ratio("#767676", "#FFFFFF"))


@needs_docs("docs/BRAND.md")
class TheBrandPagePrintsThePaletteFile(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_palette_table_is_the_palette_file(self):
        self.assertEqual(page_palette(), palette())

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_contrast_table_is_the_palette_file(self):
        self.assertEqual(page_pairs(), documented_pairs())


class TheFillsOfTheSvgFiles(unittest.TestCase):
    def test_every_colour_in_an_svg_is_a_palette_colour_written_as_hex(self):
        allowed = set(palette().values())
        for path in SVG_FILES:
            with self.subTest(path.name):
                root = ET.parse(path).getroot()
                values = [element.get(prop) for element in root.iter() for prop in ("fill", "stroke") if element.get(prop)]
                for style in root.iter(SVG_NS + "style"):
                    values += [value for _, properties, _ in parse_css(style.text or "")
                               for prop, value in properties.items() if prop in ("fill", "stroke")]
                self.assertTrue(values)
                for value in values:
                    self.assertTrue(value == "none" or value.upper() in allowed, f"{value} is not a palette colour")
                self.assertLessEqual(hexes_in(path), allowed)

    def test_all_text_in_every_svg_reaches_aa_in_both_colour_schemes(self):
        for path in SVG_FILES:
            for dark in (False, True):
                pairs = text_pairs(path, dark)
                with self.subTest(file=path.name, dark=dark):
                    for foreground, background, words in pairs:
                        computed = ratio(foreground.upper(), background.upper())
                        self.assertGreaterEqual(computed, AA_TEXT, f"{words!r}: {foreground} on {background} is {computed:.2f}:1")

    def test_every_pair_the_images_use_is_a_pair_the_brand_page_documents(self):
        documented = {(fg, bg) for _, _, fg, _, bg, _ in documented_pairs()}
        for path in SVG_FILES:
            for dark in (False, True):
                with self.subTest(file=path.name, dark=dark):
                    used = {(fg.upper(), bg.upper()) for fg, bg, _ in text_pairs(path, dark)}
                    self.assertLessEqual(used, documented)

    def test_the_diagram_changes_its_colours_in_the_dark_scheme_and_the_text_checks_see_both(self):
        path = ROOT / "assets" / "how-it-works.svg"
        light, dark = text_pairs(path, False), text_pairs(path, True)
        self.assertEqual(len(light), len(dark))
        self.assertGreater(len(light), 20)
        self.assertNotEqual({bg for _, bg, _ in light}, {bg for _, bg, _ in dark})

    def test_the_text_reader_finds_a_low_contrast_fill_when_one_is_planted(self):
        with tempfile.TemporaryDirectory() as scratch:
            planted = ROOT / "assets" / "how-it-works.svg"
            copy = Path(scratch) / "planted.svg"
            copy.write_text(planted.read_text(encoding="utf-8").replace(".sub { fill: #52606D;", ".sub { fill: #A9B8C4;", 1), encoding="utf-8")
            weakest = min(ratio(fg.upper(), bg.upper()) for fg, bg, _ in text_pairs(copy, False))
            self.assertLess(weakest, AA_TEXT)


if __name__ == "__main__":
    unittest.main()
