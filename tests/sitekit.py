"""Shared setup for the site tests: a scratch tree that holds only what the generator may read, a runner for the
generator as a command, and small independent readers of HTML, CSS and TOML, so a test never asks the generator about
itself.

Not a test module: test_site.py, test_site_hostile.py, test_site_config.py and test_site_mutants.py use it.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import atexit
import html.parser
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from helpers import ROOT, SKILL

BUILD = ROOT / "scripts" / "build_site.py"
SITE = ROOT / "site"
README = ROOT / "README.md"
NETLIFY = ROOT / "netlify.toml"

# The plan's table of published files: published path -> where the bytes come from (None: generated).
PLAN: Dict[str, Optional[str]] = {
    "index.html": None,
    "404.html": None,
    "style.css": None,
    "assets/wordmark.svg": "assets/brand/wordmark.svg",
    "assets/wordmark-dark.svg": "assets/brand/wordmark-dark.svg",
    "assets/mark.svg": "assets/brand/mark.svg",
    "assets/mark.png": "assets/brand/mark.png",
    "assets/how-it-works.svg": "assets/how-it-works.svg",
    "assets/social-preview.png": "assets/brand/social-preview.png",
    "robots.txt": None,
    "sitemap.xml": None,
}
PUBLISHED = frozenset(PLAN)
COPIED = {published: source for published, source in PLAN.items() if source}
# What the generator may read: the README, the six brand files, the name constants and the scanner module it reuses.
INPUTS = ("README.md", *COPIED.values(), "scripts/build_site.py", "scripts/release_scan.py",
          f"{SKILL.name}/scripts/_config.py")


def make_tree(parent: Path, readme: Optional[str] = None) -> Path:
    """A scratch repository holding only the generator's inputs (and the committed site, for --check)."""
    root = parent / "tree"
    for relative in INPUTS:
        if (ROOT / relative).is_file():  # build_site.py is missing until it is written; the run then fails honestly
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, root / relative)
    if readme is not None:
        (root / "README.md").write_bytes(readme.encode("utf-8"))  # the bytes as given: no line-ending translation (write_text has no newline= before 3.10)
    return root


def run_build(root: Path, *args: str) -> "subprocess.CompletedProcess[str]":
    """The generator as a command, in isolated mode, from a folder that is not the repository."""
    return subprocess.run([sys.executable, "-B", "-I", str(root / "scripts" / "build_site.py"), *args],
                          capture_output=True, text=True, cwd=str(root.parent))


# The visitor counter: the generator reads the website id from one constant. These are the contract the tests hold it to.
UMAMI_PLACEHOLDER = "REPLACE-WITH-UMAMI-WEBSITE-ID"
UMAMI_ID = "123e4567-e89b-42d3-a456-426614174000"  # a made-up id of the shape Umami issues
UMAMI_SCRIPT = "https://cloud.umami.is/script.js"
UMAMI_DOMAINS = SKILL.name + ".wyattbrocato.site"  # the one address the counter may count: Umami's own data-domains filter


def counter_tag(website: str) -> str:
    """The counter's one script tag, written out in full as the page must carry it."""
    return f'<script defer src="{UMAMI_SCRIPT}" data-website-id="{website}" data-domains="{UMAMI_DOMAINS}"></script>'


FOOTER_URL = "https://wyattbrocato.site/"
FOOTER_TEXT = " ".join(("Made", "by", "Wyatt", "Brocato"))
PRIVACY_OFF = "This page uses no analytics."
PRIVACY_ON = ("This page counts visits with Umami Cloud, which sets no cookies. "
              "Your browser loads one script from cloud.umami.is and sends each page view to gateway.umami.is. "
              "A page view carries the page address and title, where you came from, your screen size and browser "
              "language, and your browser's identification, from which Umami reads your browser, operating system "
              "and device type. Umami also works out an approximate location (country, region and city) from your "
              "IP address. Your IP address is used to make an anonymous visitor identifier and is not stored with "
              "the visit.")
_ID_LINE = re.compile(r'^UMAMI_WEBSITE_ID = "[^"\n]*"$', re.MULTILINE)


def set_umami_id(root: Path, value: str) -> None:
    """Put a website id (or the placeholder) into the scratch copy of the generator, in the one place it is read."""
    path = root / "scripts" / "build_site.py"
    text = path.read_text(encoding="utf-8")
    changed, count = _ID_LINE.subn(lambda _: f'UMAMI_WEBSITE_ID = "{value}"', text)
    assert count == 1, "the generator must hold exactly one line: UMAMI_WEBSITE_ID = \"...\""
    path.write_text(changed, encoding="utf-8")


_FRESH: Dict[str, Path] = {}


def fresh_site(umami: Optional[str] = None) -> Path:
    """The generator's output, built once per process from a scratch tree of its inputs; a failed build fails the test.

    umami None builds with the generator as committed; a string builds with that website id (or the placeholder).
    """
    key = "out" if umami is None else "out:" + umami
    if key not in _FRESH:
        scratch = Path(tempfile.mkdtemp(prefix="site-test-"))
        atexit.register(shutil.rmtree, scratch, True)
        tree = make_tree(scratch)
        if umami is not None:
            set_umami_id(tree, umami)
        done = run_build(tree, "--out", str(scratch / "out"))
        if done.returncode != 0:
            raise AssertionError(f"the generator failed ({done.returncode}): {done.stderr.strip()}")
        _FRESH[key] = scratch / "out"
    return _FRESH[key]


def tree_bytes(directory: Path) -> Dict[str, bytes]:
    """Every file under a directory: relative path -> bytes."""
    return {path.relative_to(directory).as_posix(): path.read_bytes()
            for path in sorted(directory.rglob("*")) if path.is_file()}


def readme_lines() -> List[str]:
    return README.read_text(encoding="utf-8").splitlines()


def readme_repo_url() -> str:
    """The repository address, read from the README's own install command."""
    found = re.search(r"git clone --depth 1 (https://github\.com/\S+) ", README.read_text(encoding="utf-8"))
    assert found, "the README install command names no repository"
    return found.group(1)


class Doc(html.parser.HTMLParser):
    """Everything a test asks of a page, read with Python's own HTML parser."""

    def __init__(self, source: str):
        super().__init__(convert_charrefs=True)
        self.tags: List[Tuple[str, Dict[str, Optional[str]]]] = []
        self.ids: List[str] = []
        self.meta: Dict[Tuple[str, str], str] = {}
        self.urls: List[Tuple[str, str, str]] = []  # (tag, attribute, value) for href, src and each srcset candidate
        self.anchors: List[Tuple[str, str, str]] = []  # (href, text, "main" | "nav" | "footer" | "other")
        self.anchor_rels: List[Optional[str]] = []  # the rel of each anchor, in the same order
        self.main_chunks: List[str] = []
        self.title_chunks: List[str] = []
        self.h1_alts: List[str] = []
        self.h1_text: List[str] = []
        self.doctype = ""
        self.scripts: List[Tuple[Dict[str, Optional[str]], bool]] = []  # (attributes, inside <head>)
        self.footer_chunks: List[str] = []
        self.privacy_chunks: List[str] = []
        self._in_main = self._in_title = self._in_h1 = self._in_nav = self._in_footer = self._in_head = False
        self._in_privacy = False
        self._anchor: Optional[List] = None
        self.feed(source)
        self.close()

    def handle_decl(self, decl):
        self.doctype = decl

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
        if attrs.get("id"):
            self.ids.append(attrs["id"])
        for name in ("href", "src"):
            if attrs.get(name) is not None:
                self.urls.append((tag, name, attrs[name]))
        if attrs.get("srcset"):
            self.urls.extend((tag, "srcset", item.split()[0]) for item in attrs["srcset"].split(",") if item.strip())
        if tag == "meta" and attrs.get("content") is not None:
            for key in ("name", "property"):
                if attrs.get(key):
                    self.meta[(key, attrs[key])] = attrs["content"]
        if tag == "main":
            self._in_main = True
        elif tag == "title":
            self._in_title = True
        elif tag == "h1":
            self._in_h1 = True
        elif tag == "nav":
            self._in_nav = True
        elif tag == "footer":
            self._in_footer = True
        elif tag == "head":
            self._in_head = True
        elif tag == "script":
            self.scripts.append((attrs, self._in_head))
        elif tag == "p" and attrs.get("class") == "privacy":
            self._in_privacy = True
        elif tag == "a":
            region = "main" if self._in_main else "nav" if self._in_nav else "footer" if self._in_footer else "other"
            self._anchor = [attrs.get("href") or "", "", region, attrs.get("rel")]
        elif tag == "img" and self._in_h1:
            self.h1_alts.append(attrs.get("alt") or "")

    def handle_endtag(self, tag):
        if tag == "main":
            self._in_main = False
        elif tag == "title":
            self._in_title = False
        elif tag == "h1":
            self._in_h1 = False
        elif tag == "nav":
            self._in_nav = False
        elif tag == "footer":
            self._in_footer = False
        elif tag == "head":
            self._in_head = False
        elif tag == "p":
            self._in_privacy = False
        elif tag == "a" and self._anchor is not None:
            self.anchors.append((self._anchor[0], self._anchor[1], self._anchor[2]))
            self.anchor_rels.append(self._anchor[3])
            self._anchor = None

    def handle_data(self, data):
        if self._anchor is not None:
            self._anchor[1] += data
        if self._in_main:
            self.main_chunks.append(data)
        if self._in_footer:
            self.footer_chunks.append(data)
        if self._in_privacy:
            self.privacy_chunks.append(data)
        if self._in_title:
            self.title_chunks.append(data)
        if self._in_h1:
            self.h1_text.append(data)

    def count(self, tag: str) -> int:
        return sum(1 for name, _ in self.tags if name == tag)

    def find(self, tag: str, **wanted: str) -> List[Dict[str, Optional[str]]]:
        return [attrs for name, attrs in self.tags
                if name == tag and all(attrs.get(key.rstrip("_")) == value for key, value in wanted.items())]

    @property
    def title(self) -> str:
        return "".join(self.title_chunks)

    @property
    def privacy(self) -> str:
        return " ".join("".join(self.privacy_chunks).split())

    @property
    def footer_words(self) -> List[str]:
        return "".join(self.footer_chunks).split()

    @property
    def main_words(self) -> List[str]:
        return "".join(self.main_chunks).split()


def read_page(directory: Path, name: str) -> Doc:
    return Doc((directory / name).read_text(encoding="utf-8"))


# ---- CSS: just enough to read this project's one small stylesheet ----

def css_blocks(text: str, media: Optional[str] = None) -> List[Tuple[Optional[str], str, Dict[str, str]]]:
    """(enclosing @media condition or None, selector, declarations) for every rule, with comments removed."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    found, at = [], 0
    while True:
        opening = text.find("{", at)
        if opening < 0:
            return found
        depth, closing = 1, opening + 1
        while depth:
            depth += {"{": 1, "}": -1}.get(text[closing], 0)
            closing += 1
        head, body = text[at:opening].strip(), text[opening + 1:closing - 1]
        if head.startswith("@media"):
            found += css_blocks(body, head)
        else:
            declarations = {}
            for part in body.split(";"):
                if ":" in part:
                    name, value = part.split(":", 1)
                    declarations[name.strip().lower()] = value.strip()
            found.append((media, head, declarations))
        at = closing


# ---- TOML: only what netlify.toml uses; anything else is an error ----

def read_toml(text: str) -> dict:
    """Comments, `"key" = "string"` pairs (only the escapes `\\"` and `\\\\`), `[table]`, `[table.sub]` under an array item, and `[[array]]` tables."""
    root: dict = {}
    current = root
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        array = re.fullmatch(r"\[\[([A-Za-z_]+)\]\]", line)
        table = re.fullmatch(r"\[([A-Za-z_]+)(?:\.([A-Za-z_]+))?\]", line)
        pair = re.fullmatch(r'("?)([A-Za-z_$][\w$-]*)\1\s*=\s*"((?:[^"\\]|\\["\\])*)"', line)
        if array:
            current = {}
            root.setdefault(array.group(1), []).append(current)
        elif table and table.group(2):
            current = root[table.group(1)][-1].setdefault(table.group(2), {})
        elif table:
            current = root.setdefault(table.group(1), {})
        elif pair:
            current[pair.group(2)] = re.sub(r'\\(["\\])', r'\1', pair.group(3))
        else:
            raise ValueError(f"netlify.toml:{number}: not a construct this reader knows")
    return root
