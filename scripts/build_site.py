#!/usr/bin/env python3
"""Build the one-page site, site/, from README.md and the brand files, or check that site/ is what a build writes.

    build_site.py [--check] [--out DIR]

    (no option)   write the published files into DIR (default: site/ next to the scripts folder)
    --check       write nothing; exit 1 and say what differs when DIR is not byte for byte a fresh build
    --out DIR     the folder to write or to compare with

Inputs, and nothing else: README.md, six files under assets/ (the mark, the two wordmarks, the preview image, the
diagram), the name constants in <skill>/scripts/_config.py, and the built-in patterns of scripts/release_scan.py. The
page's words are the README's: its sections are copied, its tagline and navigation are read from its header block,
and no sentence is added to a section. The 404 page, the stylesheet, robots.txt and sitemap.xml are templates in this
file. Standard library only, no network, no timestamp, LF newlines; two builds of one commit are identical.

It fails closed, and says why with a line number:
  * The README is read by a narrow parser. It knows paragraphs, "- " bullet lists, bold, inline code, links, one image
    on a line of its own, fenced code blocks of exactly three backticks and "## " headings, below the centred header
    block it expects at the top. Anything else (raw HTML, a table, a quote, a nested list, emphasis, an entity, a
    reference link, a link to a file or a site it does not know) stops the build at that line.
  * Links are rewritten in one place (rewrite_link): a file of the repository becomes a link to it on GitHub, an image
    the site publishes becomes /assets/..., an anchor must name a heading; every other address is refused.
  * Only the files in PUBLISHED are written, and the output folder must hold nothing else.
  * Before anything is written, check_output runs over every file: the release scanner's built-in patterns (home and
    temporary paths, an address with a letter or digit before the @), no script, style, frame, form or event handler in
    a page, and no address that is neither the repository's nor the site's own. The page's Content-Security-Policy (netlify.toml) forbids inline code, so
    the stylesheet is a file and no page carries a style.

The page names no other host, with two owner-approved exceptions, each checked to the letter: the footer link to the
owner's own site (one plain <a rel="noopener">), and the Umami visitor counter (one <script> from one host, emitted
only when UMAMI_WEBSITE_ID holds a real website id; with the placeholder the page makes no request to Umami).

Exit status: 0 done (or up to date), 1 refused or different, 2 a usage error.
"""
from __future__ import annotations

import argparse
import ast
import bisect
import html
import os
import re
import struct
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(Path(__file__).resolve().parent))  # isolated mode leaves this folder off the path
import release_scan  # noqa: E402

OWNER = "thewyattbrocato"
DOMAIN = "wyattbrocato.site"

# ---- the visitor counter: the ONE place its website id is set ----
# Umami Cloud counts visits with no cookies. The id is not a secret but is the owner's to create, so
# a placeholder ships: while it is here the page has no counter script and makes no request to Umami. To turn the
# counter on: add the website in the owner's Umami account, put its id (lower case, 8-4-4-4-12) on the next line, run
# `make site` and commit. Nothing else reads an id (not the environment, not a flag); `make check` fails until they match.
UMAMI_WEBSITE_ID = "503ba6aa-52bc-4e77-947f-7f7f07ce4ada"
UMAMI_PLACEHOLDER = "REPLACE-WITH-UMAMI-WEBSITE-ID"
UMAMI_SCRIPT = "https://cloud.umami.is/script.js"
UMAMI_ID_SHAPE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
PRIVACY_OFF = "This page uses no analytics."
PRIVACY_ON = ("This page counts visits with Umami Cloud, which sets no cookies. "
              "Your browser loads one script from cloud.umami.is and sends each page view to gateway.umami.is. "
              "A page view carries the page address and title, where you came from, your screen size and browser "
              "language, and your browser's identification, from which Umami reads your browser, operating system "
              "and device type. Umami also works out an approximate location (country, region and city) from your "
              "IP address. Your IP address is used to make an anonymous visitor identifier and is not stored with "
              "the visit.")

# ---- the one approved link out: the owner's own site, in the footer ----
FOOTER_URL = f"https://{DOMAIN}/"
FOOTER_TEXT = "Made by Wyatt Brocato"

# Published path -> where its bytes come from in the repository. Copied byte for byte.
ASSETS = {
    "assets/wordmark.svg": "assets/brand/wordmark.svg",
    "assets/wordmark-dark.svg": "assets/brand/wordmark-dark.svg",
    "assets/mark.svg": "assets/brand/mark.svg",
    "assets/mark.png": "assets/brand/mark.png",
    "assets/how-it-works.svg": "assets/how-it-works.svg",
    "assets/social-preview.png": "assets/brand/social-preview.png",
}
GENERATED = ("index.html", "404.html", "style.css", "robots.txt", "sitemap.xml")
# The allowlist: the whole site, and nothing else. A folder is never copied.
PUBLISHED = (*GENERATED, *ASSETS)
BY_SOURCE = {source: "/" + published for published, source in ASSETS.items()}


class BuildError(Exception):
    """Something the build refuses; the message says what and where, and never repeats a forbidden string."""


def counter_id() -> Optional[str]:
    """The website id the page counts with, or None while the placeholder is in place; anything else is refused."""
    if UMAMI_WEBSITE_ID == UMAMI_PLACEHOLDER:
        return None
    if not UMAMI_ID_SHAPE.fullmatch(UMAMI_WEBSITE_ID):
        raise BuildError("UMAMI_WEBSITE_ID is neither the placeholder nor a website id (lower case, 8-4-4-4-12 hex digits)")
    return UMAMI_WEBSITE_ID


class Settings(NamedTuple):
    name: str
    repo: str
    origin: str


_SETTINGS: Dict[str, Settings] = {}


def settings() -> Settings:
    """The product name, read (not run) from the skill's _config.py, and the two addresses."""
    if "found" not in _SETTINGS:
        found = sorted(ROOT.glob("*/scripts/_config.py"))
        if len(found) != 1:
            raise BuildError(f"expected exactly one <skill>/scripts/_config.py, found {len(found)}")
        values = {}
        for node in ast.parse(found[0].read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id == "NAME":
                    values[node.targets[0].id] = ast.literal_eval(node.value)
        if not isinstance(values.get("NAME"), str):
            raise BuildError("_config.py has no NAME constant")
        name = values["NAME"]
        _SETTINGS["found"] = Settings(name, f"https://github.com/{OWNER}/{name}",
                                      f"https://{name}.{DOMAIN}")
    return _SETTINGS["found"]


# ---- reading the README ----

class Source:
    """A piece of text made of README lines, so an offset in it can be reported as a README line."""

    def __init__(self, lines: List[Tuple[int, str]]):
        self.text = "\n".join(text for _, text in lines)
        self.numbers = [number for number, _ in lines]
        self.starts = [0]
        for _, text in lines[:-1]:
            self.starts.append(self.starts[-1] + len(text) + 1)

    def fail(self, offset: int, message: str) -> BuildError:
        line = self.numbers[bisect.bisect_right(self.starts, max(offset, 0)) - 1]
        return BuildError(f"README.md:{line}: {message}")


HEADING = re.compile(r"^## (\S.*)$")
FENCE = re.compile(r"^```([A-Za-z0-9 _.-]*)$")
IMAGE = re.compile(r"^!\[([^\[\]]*)\]\(([^()\s]+)\)$")
TOKEN = re.compile(
    r"`([^`\n]+)`"                              # 1: inline code
    r"|\*\*(?=\S)([\s\S]+?)(?<=\S)\*\*"         # 2: bold
    r"|(!?)\[([^\[\]]+)\]\(([^()\s]*)\)"        # 3: an image mark, 4: link text, 5: target
)
FORBIDDEN_IN_TEXT = (
    (re.compile(r"[*\[\]<>\\`\t]"), "markup or a character this page does not render (emphasis, raw HTML, an escape, a stray mark)"),
    (re.compile(r"~~"), "strikethrough"),
    (re.compile(r"&#?\w+;"), "an HTML entity"),
    (re.compile(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])"), "emphasis with underscores"),
    (re.compile(r"://"), "a bare address (write it as a link or in a code span)"),
)
LINE_STARTS = (
    (re.compile(r"^\s"), "indented text"),
    (re.compile(r"^#"), "a heading other than a second-level one"),
    (re.compile(r"^>"), "a block quote"),
    (re.compile(r"^\|"), "a table"),
    (re.compile(r"^<"), "raw HTML"),
    (re.compile(r"^\d+[.)](\s|$)"), "a numbered list"),
    (re.compile(r"^[*+](\s|$)"), "a bullet that is not '- '"),
    (re.compile(r"^-"), "a rule or a list that does not follow a blank line"),
    (re.compile(r"^=+\s*$"), "an underlined heading"),
    (re.compile(r"^(```|~~~)"), "a code fence that does not follow a blank line"),
    (re.compile(r"^\[[^\]]+\]:\s"), "a reference definition"),
)


class Block(NamedTuple):
    kind: str          # "p", "ul", "code" or "img"
    data: object       # p: Source; ul: list of Source; code: str; img: (alt, source path)
    line: int


class Section(NamedTuple):
    title: str
    slug: str
    line: int
    blocks: List[Block]


class Page(NamedTuple):
    name: str
    tagline: str
    nav: List[Tuple[str, str, int]]    # (label, target, line)
    sections: List[Section]


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9 -]", "", title.lower()).replace(" ", "-")


def line_problem(text: str) -> Optional[str]:
    """What is wrong with one line of paragraph or list text, if it starts something this page does not render."""
    if text != text.rstrip():
        return "trailing spaces (a hard line break)"
    for pattern, what in LINE_STARTS:
        if pattern.match(text):
            return what
    return None


def parse_readme(text: str) -> Page:
    text = text.replace("\r\n", "\n")
    if "\r" in text:
        raise BuildError(f"README.md:{text.count(chr(10), 0, text.index(chr(13))) + 1}: a carriage return that is not part of a line ending")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    first = next((i for i, line in enumerate(lines) if line.startswith("## ")), None)
    if first is None:
        raise BuildError("README.md:1: no '## ' heading")
    name, tagline, nav = parse_header(lines[:first])
    sections = parse_body(lines, first)
    anchors = {section.slug for section in sections}
    if len(anchors) != len(sections):
        seen = set()
        for section in sections:
            if section.slug in seen:
                raise BuildError(f"README.md:{section.line}: a second heading with the same anchor")
            seen.add(section.slug)
    page = Page(name, tagline, nav, sections)
    check_install_address(text)
    return page


def parse_header(lines: List[str]) -> Tuple[str, str, List[Tuple[str, str, int]]]:
    """The centred block above the first section: a mark, the name, the tagline and a line of links."""
    blocks, current, start = [], [], 1
    for number, line in enumerate(lines, 1):
        if line == "":
            if current:
                blocks.append((start, "\n".join(current)))
                current = []
        else:
            if not current:
                start = number
            current.append(line)
    if current:
        blocks.append((start, "\n".join(current)))
    expected = (
        r'<p align="center">\s*<img src="assets/brand/mark\.svg" alt="[^"<>&]*" width="\d+" height="\d+">\s*</p>',
        r'<h1 align="center">([^<>&]+)</h1>',
        r'<p align="center"><strong>([^<>&]+)</strong></p>',
        r'<p align="center">\s*((?:<a href="[^"<>]+">[^<>&]+</a>(?:\s*&middot;)?\s*)+)</p>',
    )
    if len(blocks) != len(expected) or not all(re.fullmatch(p, b[1]) for p, b in zip(expected, blocks)):
        where = next((b[0] for p, b in zip(expected, blocks) if not re.fullmatch(p, b[1])), 1)
        raise BuildError(f"README.md:{where}: the header block above the first section is not the one this generator reads "
                         "(a centred mark, name, tagline and a line of links)")
    name = re.fullmatch(expected[1], blocks[1][1]).group(1)
    tagline = re.fullmatch(expected[2], blocks[2][1]).group(1)
    if name != settings().name:
        raise BuildError(f"README.md:{blocks[1][0]}: the name in the header is not the name in _config.py")
    for chunk, line in ((name, blocks[1][0]), (tagline, blocks[2][0])):
        for pattern, what in FORBIDDEN_IN_TEXT[1:]:
            if pattern.search(chunk):
                raise BuildError(f"README.md:{line}: {what} in the header")
    nav = [(label, target, blocks[3][0]) for target, label in re.findall(r'<a href="([^"]+)">([^<]+)</a>', blocks[3][1])]
    return name, tagline, nav


def check_install_address(text: str) -> None:
    repo = settings().repo
    if not re.search(r"git clone\b[^\n]*?" + re.escape(repo) + r"(?=[\s\"'])", text):
        raise BuildError("README.md: its install command does not clone the repository address this generator links to "
                         f"({repo}); change the README or OWNER in build_site.py together")


def parse_body(lines: List[str], first: int) -> List[Section]:
    sections: List[Section] = []
    i, count = first, len(lines)
    while i < count:
        number, line = i + 1, lines[i]
        if line == "":
            i += 1
            continue
        heading = HEADING.match(line)
        if heading:
            title = heading.group(1)
            for pattern, what in FORBIDDEN_IN_TEXT:
                if pattern.search(title):
                    raise BuildError(f"README.md:{number}: {what} in a heading")
            if title != title.rstrip():
                raise BuildError(f"README.md:{number}: trailing spaces in a heading")
            sections.append(Section(title, slugify(title), number, []))
            i += 1
        elif line.startswith("```") or line.startswith("~~~"):
            fence = FENCE.match(line)
            if not fence:
                raise BuildError(f"README.md:{number}: a code fence other than three backticks and a short label")
            body, i = [], i + 1
            while i < count and lines[i] != "```":
                body.append(lines[i])
                i += 1
            if i == count:
                raise BuildError(f"README.md:{number}: a code fence that never closes")
            sections[-1].blocks.append(Block("code", "\n".join(body), number))
            i += 1
        elif line.startswith("- "):
            items = []
            while i < count and lines[i].startswith("- "):
                item = [(i + 1, lines[i][2:])]
                i += 1
                while i < count and lines[i] != "" and not lines[i].startswith("- "):
                    rest = lines[i]
                    if not rest.startswith("  ") or rest.startswith("   "):
                        raise BuildError(f"README.md:{i + 1}: text under a list item must be indented by exactly two spaces")
                    if re.match(r"([-*+]|\d+[.)])\s", rest[2:]):
                        raise BuildError(f"README.md:{i + 1}: a nested list")
                    item.append((i + 1, rest[2:]))
                    i += 1
                for at, text in item:
                    problem = line_problem(text) if text else "an empty list item"
                    if problem:
                        raise BuildError(f"README.md:{at}: {problem}")
                items.append(Source(item))
            sections[-1].blocks.append(Block("ul", items, number))
        else:
            paragraph = []
            while i < count and lines[i] != "":
                problem = line_problem(lines[i])
                if problem:
                    raise BuildError(f"README.md:{i + 1}: {problem}")
                paragraph.append((i + 1, lines[i]))
                i += 1
            image = IMAGE.match(paragraph[0][1]) if len(paragraph) == 1 else None
            if image:
                alt, target = image.groups()
                if not alt.strip():
                    raise BuildError(f"README.md:{number}: an image with no alt text")
                for pattern, what in FORBIDDEN_IN_TEXT:
                    if pattern.search(alt):
                        raise BuildError(f"README.md:{number}: {what} in alt text")
                if target not in BY_SOURCE:
                    raise BuildError(f"README.md:{number}: an image the site does not publish")
                sections[-1].blocks.append(Block("img", (alt, target), number))
            else:
                sections[-1].blocks.append(Block("p", Source(paragraph), number))
    return sections


# ---- turning inline text into HTML ----

LINK_FILE = re.compile(r"(?:docs/[A-Za-z0-9][A-Za-z0-9._-]*\.md|[A-Z][A-Za-z0-9_-]*\.md|LICENSE|%s/SKILL\.md)(?:#[A-Za-z0-9._-]+)?")


def rewrite_link(target: str, anchors: set) -> Optional[str]:
    """The one place a README link becomes a site link; None means the address is not one this site may carry."""
    if target.startswith("#"):
        return target if target[1:] in anchors else None
    if target in BY_SOURCE:
        return BY_SOURCE[target]
    if re.fullmatch(LINK_FILE.pattern % re.escape(settings().name), target):
        return f"{settings().repo}/blob/main/{target}"
    return None


def escape(text: str) -> str:
    return html.escape(text, quote=False)


def attr(text: str) -> str:
    return html.escape(text, quote=True)


def render_inline(src: Source, start: int, end: int, anchors: set, bold: bool = True, link: bool = True) -> str:
    out, at = [], start
    for found in TOKEN.finditer(src.text, start, end):
        out.append(plain(src, at, found.start()))
        at = found.end()
        if found.group(1) is not None:
            out.append(f"<code>{escape(found.group(1))}</code>")
        elif found.group(2) is not None:
            if not bold:
                raise src.fail(found.start(), "bold inside bold or inside a link")
            out.append(f"<strong>{render_inline(src, found.start(2), found.end(2), anchors, bold=False)}</strong>")
        else:
            if found.group(3):
                raise src.fail(found.start(), "an image inside a sentence (put it on a line of its own)")
            if not link:
                raise src.fail(found.start(), "a link inside a link")
            address = rewrite_link(found.group(5), anchors)
            if address is None:
                raise src.fail(found.start(5), "a link to an address this site does not carry "
                               "(only headings, repository files and published images)")
            inner = render_inline(src, found.start(4), found.end(4), anchors, bold=False, link=False)
            out.append(f'<a href="{attr(address)}">{inner}</a>')
    out.append(plain(src, at, end))
    return "".join(out)


def plain(src: Source, start: int, end: int) -> str:
    piece = src.text[start:end]
    for pattern, what in FORBIDDEN_IN_TEXT:
        found = pattern.search(piece)
        if found:
            raise src.fail(start + found.start(), what)
    return escape(piece)


def render_main(page: Page) -> str:
    anchors = {section.slug for section in page.sections}
    parts = []
    for section in page.sections:
        parts.append(f'<section aria-labelledby="{section.slug}">')
        parts.append(f'<h2 id="{section.slug}">{escape(section.title)}</h2>')
        for block in section.blocks:
            if block.kind == "p":
                src = block.data
                parts.append(f"<p>{render_inline(src, 0, len(src.text), anchors)}</p>")
            elif block.kind == "ul":
                parts.append("<ul>")
                parts += [f"<li>{render_inline(item, 0, len(item.text), anchors)}</li>" for item in block.data]
                parts.append("</ul>")
            elif block.kind == "code":
                parts.append(f'<pre tabindex="0"><code>{escape(block.data)}</code></pre>')
            else:
                alt, target = block.data
                width, height = asset_size(BY_SOURCE[target][1:])
                parts.append(f'<figure><img src="{BY_SOURCE[target]}" alt="{attr(alt)}" width="{width}" height="{height}"></figure>')
        parts.append("</section>")
    return "\n".join(parts)


def render_nav(page: Page) -> str:
    anchors = {section.slug for section in page.sections}
    items = []
    for label, target, line in page.nav:
        address = rewrite_link(target, anchors)
        if address is None:
            raise BuildError(f"README.md:{line}: a link in the header that this site does not carry")
        items.append(f'<li><a href="{attr(address)}">{escape(label)}</a></li>')
    return "\n".join(items)


# ---- the files ----

def read_asset(published: str) -> bytes:
    try:
        return (ROOT / ASSETS[published]).read_bytes()
    except OSError:
        raise BuildError(f"cannot read {ASSETS[published]}")


_SIZES: Dict[str, Tuple[int, int]] = {}


def asset_size(published: str) -> Tuple[int, int]:
    """The width and height an image declares: from its svg root element, or the header of its png."""
    data = read_asset(published)
    if published.endswith(".png"):
        if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
            raise BuildError(f"{ASSETS[published]} is not a png")
        return struct.unpack(">II", data[16:24])
    try:
        root = ET.fromstring(data)
        return int(root.get("width")), int(root.get("height"))
    except (ET.ParseError, TypeError, ValueError):
        raise BuildError(f"{ASSETS[published]} declares no width and height")


def picture(alt: str) -> str:
    return ('<picture><source media="(prefers-color-scheme: dark)" srcset="/assets/wordmark-dark.svg">'
            f'<img src="/assets/wordmark.svg" alt="{attr(alt)}" width="{asset_size("assets/wordmark.svg")[0]}" '
            f'height="{asset_size("assets/wordmark.svg")[1]}"></picture>')


def head(title: str, extra: List[str]) -> List[str]:
    return ["<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            '<meta name="color-scheme" content="light dark">',
            f"<title>{escape(title)}</title>", *extra,
            '<link rel="icon" href="/assets/mark.svg" type="image/svg+xml">',
            '<link rel="icon" href="/assets/mark.png" type="image/png" sizes="512x512">',
            '<link rel="stylesheet" href="/style.css">', "</head>"]


def render_index(page: Page) -> str:
    cfg = settings()
    title = f"{page.name}: {page.tagline}"
    canonical = cfg.origin + "/"
    image = cfg.origin + "/assets/social-preview.png"
    width, height = asset_size("assets/social-preview.png")
    card = [
        f'<meta name="description" content="{attr(page.tagline)}">',
        f'<link rel="canonical" href="{canonical}">',
        '<meta property="og:type" content="website">',
        f'<meta property="og:site_name" content="{attr(page.name)}">',
        f'<meta property="og:title" content="{attr(title)}">',
        f'<meta property="og:description" content="{attr(page.tagline)}">',
        f'<meta property="og:url" content="{canonical}">',
        f'<meta property="og:image" content="{image}">',
        f'<meta property="og:image:width" content="{width}">',
        f'<meta property="og:image:height" content="{height}">',
        '<meta name="twitter:card" content="summary_large_image">',
        f'<meta name="twitter:title" content="{attr(title)}">',
        f'<meta name="twitter:description" content="{attr(page.tagline)}">',
        f'<meta name="twitter:image" content="{image}">',
    ]
    website = counter_id()
    top = head(title, card)
    if website:
        top.insert(-1, f'<script defer src="{UMAMI_SCRIPT}" data-website-id="{website}" '
                       f'data-domains="{settings().name}.{DOMAIN}"></script>')
    footer = ["<footer>", f'<p class="privacy">{PRIVACY_ON if website else PRIVACY_OFF}</p>',
              f'<p><a href="{FOOTER_URL}" rel="noopener">{FOOTER_TEXT}</a></p>', "</footer>"]
    body = ["<body>", "<header>", f'<h1 class="wordmark">{picture(page.name)}</h1>',
            f'<p class="tagline">{escape(page.tagline)}</p>', '<nav aria-label="Page sections">', "<ul>",
            render_nav(page), "</ul>", "</nav>", "</header>", "<main>", render_main(page), "</main>", *footer,
            "</body>", "</html>"]
    return "\n".join([*top, *body]) + "\n"


def render_404(page: Page) -> str:
    cfg = settings()
    lines = [*head(f"{page.name}: page not found", ['<meta name="robots" content="noindex">']),
             "<body>", "<header>", f'<p class="brand"><a href="/">{picture(page.name)}</a></p>', "</header>",
             "<main>", "<h1>That page does not exist.</h1>", '<p><a href="/">Go to the home page</a></p>',
             f'<p><a href="{cfg.repo}">Go to the source repository</a></p>', "</main>", "</body>", "</html>"]
    return "\n".join(lines) + "\n"


STYLE = """\
:root {
  color-scheme: light dark;
  --bg: #FAFAF7;
  --fg: #14212B;
  --accent: #0F766E;
  --surface: #FFFFFF;
  --line: #D3DAE0;
}

@media (prefers-color-scheme: dark) {
  :root {
    --bg: #14212B;
    --fg: #FAFAF7;
    --accent: #5EEAD4;
    --surface: #1C2B36;
    --line: #3A4C59;
  }
}

* { box-sizing: border-box; }

body {
  margin: 0;
  background: var(--bg);
  color: var(--fg);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  font-weight: 400;
  font-size: 1.0625rem;
  line-height: 1.6;
}

header,
main,
footer {
  max-width: 48rem;
  margin: 0 auto;
  padding-right: 16px;
  padding-left: 16px;
}

header { padding-top: 32px; }

main { padding-bottom: 48px; }

footer {
  padding-bottom: 48px;
  color: var(--fg);
  font-size: 0.875rem;
}

footer p { margin: 0 0 8px; }

h1 {
  margin: 0 0 16px;
  font-size: 2rem;
  font-weight: 700;
  line-height: 1.25;
}

h1.wordmark { margin-bottom: 24px; line-height: 0; }

h1 img,
.brand img,
figure img {
  display: block;
  max-width: 100%;
  height: auto;
}

.brand { margin: 0; line-height: 0; }

.tagline {
  margin: 0 0 24px;
  font-size: 1.375rem;
  line-height: 1.4;
}

nav ul {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 24px;
  margin: 0;
  padding: 0;
  list-style: none;
}

section { margin-top: 48px; }

h2 {
  margin: 0 0 16px;
  font-size: 1.5rem;
  font-weight: 700;
  line-height: 1.25;
}

p, ul { margin: 0 0 16px; }

main ul { padding-left: 24px; }

li { margin-bottom: 8px; }

a {
  color: var(--accent);
  text-underline-offset: 2px;
}

a:focus-visible,
pre:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}

strong { font-weight: 700; }

code { font-family: monospace; font-size: 0.9em; }

pre {
  margin: 0 0 16px;
  padding: 16px;
  overflow-x: auto;
  background: var(--surface);
  color: var(--fg);
  border: 1px solid var(--line);
  border-radius: 12px;
  font-size: 0.875rem;
  line-height: 1.5;
}

pre code { font-size: inherit; }

figure { margin: 0 0 16px; }
"""


def render_robots() -> str:
    return f"User-agent: *\nAllow: /\nSitemap: {settings().origin}/sitemap.xml\n"


def render_sitemap() -> str:
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"  <url>\n    <loc>{settings().origin}/</loc>\n  </url>\n</urlset>\n")


def build_files() -> Dict[str, bytes]:
    """Every published file, built in memory from the README and the brand files."""
    try:
        text = (ROOT / "README.md").read_bytes().decode("utf-8")  # bytes: a text-mode read would hide a lone carriage return
    except (OSError, UnicodeDecodeError):
        raise BuildError("cannot read README.md as UTF-8 text")
    page = parse_readme(text)
    built = {"index.html": render_index(page), "404.html": render_404(page), "style.css": STYLE,
             "robots.txt": render_robots(), "sitemap.xml": render_sitemap()}
    files = {name: built[name].encode("utf-8") for name in GENERATED}
    files.update({published: read_asset(published) for published in ASSETS})
    return files


# ---- the output check ----

EMAIL = re.compile(next(text for _, name, text in release_scan.BUILTIN if name == "email").encode("ascii"), re.IGNORECASE)
FORBIDDEN_TAGS = frozenset({"style", "iframe", "frame", "frameset", "object", "embed", "applet", "form", "base",
                            "noscript", "template"})
URL_ATTRIBUTES = frozenset({"href", "src", "data", "action", "formaction", "poster", "ping", "background", "cite",
                            "longdesc", "manifest", "xlink:href"})
LINK_RELS = frozenset({"icon", "canonical", "stylesheet"})


def site_path(value: str, names: set) -> Optional[str]:
    """None when a site path names a published file; otherwise what is wrong with it."""
    target = value.split("#", 1)[0].split("?", 1)[0].lstrip("/") or "index.html"
    return None if target in names else "points at a file that is not published"


def address_problem(value: str, names: set) -> Optional[str]:
    cfg = settings()
    value = value.strip()
    if value.startswith("#"):
        return None
    if value.startswith("/") and not value.startswith("//"):
        return site_path(value, names)
    if value == cfg.origin or value.startswith(cfg.origin + "/"):
        return site_path(value[len(cfg.origin):], names)
    if value == cfg.repo or value.startswith(cfg.repo + "/"):
        return None
    return "an address that is neither a file of the site nor the repository's"


class PagePolicy(HTMLParser):
    """The rules for one page, checked as it is read. The footer link and the counter script are the only exceptions
    and are matched to the letter: any difference is refused like any other address."""

    def __init__(self, name: str, names: set, problems: List[str]):
        super().__init__(convert_charrefs=True)
        self.name, self.names, self.problems = name, names, problems
        self.website = self.expected_website()
        self.scripts = self.links = 0
        self.in_head = self.in_footer = self.in_script = self.in_privacy = False
        self.approved_text: Optional[List[str]] = None
        self.privacy: List[str] = []

    @staticmethod
    def expected_website() -> Optional[str]:
        try:
            return counter_id()
        except BuildError:
            return None

    def refuse(self, what: str) -> None:
        line = self.getpos()[0]
        self.problems.append(f"{self.name}:{line}: {what}")

    def check_script(self, attrs, values) -> None:
        what = "a <script> element, which the page's policy forbids"
        if self.name != "index.html" or self.website is None:
            return self.refuse(what)
        self.scripts += 1
        if self.scripts > 1:
            return self.refuse("a second <script> element: the page may carry the counter's one tag and nothing else")
        shape = {"defer": "", "src": UMAMI_SCRIPT, "data-website-id": self.website, "data-domains": f"{settings().name}.{DOMAIN}"}
        if sorted(key for key, _ in attrs) != sorted(shape) or values != shape or not self.in_head:
            self.refuse("a <script> element that is not the counter's one tag in the head (its host, file, attributes "
                        "and website id are fixed)")

    def check_footer_link(self, values) -> bool:
        """True when this <a> is the approved footer link, in its exact form; a refusal is recorded otherwise."""
        if values.get("href") != FOOTER_URL:
            return False
        self.links += 1
        if (self.name != "index.html" or not self.in_footer or self.links > 1 or sorted(values) != ["href", "rel"]
                or values["rel"] != "noopener"):
            self.refuse("the owner's link is allowed once, in the footer of the home page, as a plain <a rel=\"noopener\">")
        self.approved_text = []
        return True

    def handle_starttag(self, tag, attrs):
        values = {key: value or "" for key, value in attrs}
        if tag == "head":
            self.in_head = True
        elif tag == "footer":
            self.in_footer = True
        elif tag == "p" and values.get("class") == "privacy":
            self.in_privacy = True
        if tag == "script":
            self.in_script = True
            return self.check_script(attrs, values)
        if tag in FORBIDDEN_TAGS:
            self.refuse(f"a <{tag}> element, which the page's policy forbids")
        for key in values:
            if key == "style" or key.startswith("on"):
                self.refuse(f"a {key} attribute, which the page's policy forbids")
        if tag == "meta":
            if "http-equiv" in values:
                self.refuse("a meta http-equiv")
            content = values.get("content", "").strip()
            names_a_url = values.get("property") in ("og:image", "og:url") or values.get("name") == "twitter:image"
            if names_a_url or re.match(r"(?:https?:|javascript:|data:|//)", content, re.IGNORECASE):
                self.check_address("content", content)
        if tag == "link":
            rel = values.get("rel", "").split()
            if not rel or not set(rel) <= LINK_RELS:
                self.refuse("a link with a rel other than icon, canonical or stylesheet")
            if "stylesheet" in rel and values.get("href") != "/style.css":
                self.refuse("a stylesheet other than /style.css")
        approved = tag == "a" and self.check_footer_link(values)
        for key, value in values.items():
            if key in URL_ATTRIBUTES and not (approved and key == "href"):
                self.check_address(key, value)
            elif key == "srcset":
                for candidate in value.split(","):
                    if candidate.strip():
                        self.check_address(key, candidate.split()[0])

    def handle_endtag(self, tag):
        if tag == "head":
            self.in_head = False
        elif tag == "footer":
            self.in_footer = False
        elif tag == "script":
            self.in_script = False
        elif tag == "p":
            self.in_privacy = False
        elif tag == "a" and self.approved_text is not None:
            if "".join(self.approved_text) != FOOTER_TEXT:
                self.refuse("the owner's link carries words other than the approved ones")
            self.approved_text = None

    def handle_data(self, data):
        if self.in_script and data.strip():
            self.refuse("a <script> element with a body")
        if self.approved_text is not None:
            self.approved_text.append(data)
        if self.in_privacy:
            self.privacy.append(data)

    def check_address(self, key: str, value: str) -> None:
        problem = address_problem(value, self.names)
        if problem:
            self.refuse(f"{key} has {problem}")

    def finish(self) -> None:
        """What the home page must hold once it has been read: the counter only with an id, the footer, the matching line."""
        if self.name != "index.html":
            return
        if self.website is not None and self.scripts == 0:
            self.problems.append(f"{self.name}: a website id is set but the page has no counter script")
        if self.links == 0:
            self.problems.append(f"{self.name}: the footer link is missing")
        wanted = PRIVACY_ON if self.website is not None else PRIVACY_OFF
        if " ".join("".join(self.privacy).split()) != wanted:
            self.problems.append(f"{self.name}: the privacy line is missing or does not match the counter's state")


def check_html(name: str, text: str, names: set) -> List[str]:
    problems: List[str] = []
    parser = PagePolicy(name, names, problems)
    parser.feed(text)
    parser.close()
    parser.finish()
    return problems


def check_svg(name: str, text: str) -> List[str]:
    rules = (
        (r"<script", "a script"), (r"<foreignObject", "a foreignObject"), (r"\son[a-z]+\s*=", "an event handler"),
        (r"""href\s*=\s*["'](?!#)""", "a link out"), (r"url\(\s*[\"']?(?!#)", "a url() that is not a fragment"),
        (r"@import", "an @import"), (r"<iframe", "a frame"),
    )
    return [f"{name}: {what}" for pattern, what in rules if re.search(pattern, text, re.IGNORECASE)]


def check_css(name: str, text: str) -> List[str]:
    rules = ((r"@import", "an @import"), (r"@font-face", "a font to load"), (r"url\(", "a url()"),
             (r"expression\(", "an expression()"))
    return [f"{name}: {what}" for pattern, what in rules if re.search(pattern, text, re.IGNORECASE)]


def check_text_addresses(name: str, text: str) -> List[str]:
    text = text.replace("http://www.sitemaps.org/schemas/sitemap/0.9", "")
    return [f"{name}: an address that is not the site's" for found in re.findall(r"https?://[^\s\"'<>)]+", text)
            if found != settings().origin and not found.startswith(settings().origin + "/")]


def check_output(files: Dict[str, bytes]) -> List[str]:
    """Every problem with the files about to be written; an empty list means they may be published.

    A problem names the file and the kind, a line or offset when there is one, and a short id for a hit of the scanner;
    it never repeats the text it found.
    """
    names = set(files)
    problems = [f"{name}: not on the list of published files" for name in sorted(names - set(PUBLISHED))]
    problems += [f"{name}: on the list of published files but not built" for name in sorted(set(PUBLISHED) - names)]
    patterns = [p for p in release_scan.builtin_patterns() if p.name != "email"]
    matcher = release_scan.Matcher(patterns, release_scan.Allow([]))
    for name in sorted(files):
        data = files[name]
        try:
            text: Optional[str] = data.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        hits = matcher.in_text(text) if text is not None else matcher.in_bytes(data)
        for pattern, ident, where in hits:
            problems.append(f"{name}: {pattern.category} found (id {ident}, {'line' if text is not None else 'offset'} {where})")
        for found in EMAIL.finditer(data):
            local, domain = found.group(0).decode("ascii", "replace").rsplit("@", 1)
            if re.search(r"[A-Za-z0-9]", local) and not release_scan.RESERVED_DOMAIN.fullmatch(domain):
                problems.append(f"{name}: email found (offset {found.start()})")
        if text is None:
            continue
        if name.endswith(".html"):
            problems += check_html(name, text, names)
        elif name.endswith(".svg"):
            problems += check_svg(name, text)
        elif name.endswith(".css"):
            problems += check_css(name, text)
        elif name.endswith((".txt", ".xml")):
            problems += check_text_addresses(name, text)
        if re.search(r"javascript:", text, re.IGNORECASE):
            problems.append(f"{name}: a javascript: address")
    return problems


# ---- writing and checking the folder ----

def folder_files(directory: Path) -> List[str]:
    """Every file under a folder, as a sorted relative path; a link counts as a file and is never followed."""
    found: List[str] = []

    def walk(current: Path, prefix: str) -> None:
        for entry in sorted(os.scandir(current), key=lambda e: e.name):
            relative = prefix + entry.name
            if entry.is_dir(follow_symlinks=False):
                walk(Path(entry.path), relative + "/")
            else:
                found.append(relative)

    if directory.is_dir():
        walk(directory, "")
    return found


def write_site(directory: Path, files: Dict[str, bytes]) -> int:
    unlisted = [name for name in folder_files(directory) if name not in files]
    if unlisted:
        print(f"build_site: {directory} holds files that are not on the list of published files; nothing was written",
              file=sys.stderr)
        for name in unlisted:
            print(f"  unlisted: {name}", file=sys.stderr)
        return 1
    for name in sorted(files):
        target = directory / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files[name])
    print(f"site: wrote {len(files)} files to {directory}")
    for name in sorted(files):
        print(f"  {name}")
    return 0


def check_site(directory: Path, files: Dict[str, bytes]) -> int:
    present = folder_files(directory)
    differences = []
    for name in sorted(files):
        path = directory / name
        if name not in present:
            differences.append(f"  missing: {name}")
        elif path.read_bytes() != files[name]:
            differences.append(f"  changed: {name}")
    differences += [f"  unlisted: {name}" for name in present if name not in files]
    if differences:
        print(f"build_site: {directory} is not what a build writes; run `python3 scripts/build_site.py` and commit the result",
              file=sys.stderr)
        print("\n".join(differences), file=sys.stderr)
        return 1
    print(f"site: up to date ({len(files)} files)")
    return 0


def main(argv: List[str]) -> int:
    parser = argparse.ArgumentParser(prog="build_site.py", description="Build site/ from README.md and the brand files.")
    parser.add_argument("--check", action="store_true", help="write nothing; fail if the folder differs from a fresh build")
    parser.add_argument("--out", metavar="DIR", help="the folder to write or compare with (default: site/)")
    args = parser.parse_args(argv)
    directory = Path(args.out) if args.out else ROOT / "site"
    try:
        files = build_files()
        problems = check_output(files)
    except BuildError as error:
        print(f"build_site: {error}", file=sys.stderr)
        return 1
    if problems:
        print("build_site: refusing to publish; the output check found:", file=sys.stderr)
        print("\n".join(f"  {problem}" for problem in problems), file=sys.stderr)
        return 1
    return check_site(directory, files) if args.check else write_site(directory, files)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
