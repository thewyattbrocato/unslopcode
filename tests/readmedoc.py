"""Shared reading helpers for the landing-page tests: fenced blocks by marker, and the images a page references."""
from __future__ import annotations

import re
from pathlib import Path

from helpers import ROOT

README = ROOT / "README.md"
PAGES = ("README.md", "docs/REFERENCE.md", "docs/BRAND.md", "docs/IDEAS.md", "docs/TESTING.md")
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")


def fenced_blocks(text: str) -> list:
    """Every fenced code block as (info string, body), in order. A fence closes on the same character, at least as long."""
    blocks, opened = [], None
    for line in text.splitlines():
        found = FENCE.match(line)
        if opened is None:
            if found and not (found.group(1)[0] == "`" and "`" in found.group(2)):
                opened = (found.group(1)[0], len(found.group(1)), found.group(2).strip(), [])
        elif found and found.group(1)[0] == opened[0] and len(found.group(1)) >= opened[1] and not found.group(2).strip():
            blocks.append((opened[2], "\n".join(opened[3]) + "\n" if opened[3] else ""))
            opened = None
        else:
            opened[3].append(line)
    return blocks


def block(text: str, marker: str) -> str:
    """The body of the one fenced block whose info string is exactly `marker`, such as `sh install`."""
    found = [body for info, body in fenced_blocks(text) if info == marker]
    if len(found) != 1:
        raise AssertionError(f"expected exactly one fenced block marked {marker!r}, found {len(found)}")
    return found[0]


def outside_fences(text: str) -> str:
    """The text with every fenced block removed."""
    kept, opened = [], None
    for line in text.splitlines():
        found = FENCE.match(line)
        if opened is None:
            if found and not (found.group(1)[0] == "`" and "`" in found.group(2)):
                opened = (found.group(1)[0], len(found.group(1)))
            else:
                kept.append(line)
        elif found and found.group(1)[0] == opened[0] and len(found.group(1)) >= opened[1] and not found.group(2).strip():
            opened = None
    return "\n".join(kept)


MARKDOWN_IMAGE = re.compile(r"!\[([^\[\]]*)\]\(\s*<?([^)\s>]+)>?[^)]*\)")
HTML_IMG = re.compile(r"<img\b([^>]*)>", re.IGNORECASE)
HTML_SOURCE = re.compile(r"<source\b([^>]*)>", re.IGNORECASE)
ATTRIBUTE = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def attributes(tag_body: str) -> dict:
    return {name.lower(): (double if double is not None else single) for name, double, single in ATTRIBUTE.findall(tag_body)}


def images_in(page: Path) -> list:
    """Every image a page references, as (alt text or None, target), from Markdown images, <img> and <source>."""
    text = outside_fences(page.read_text(encoding="utf-8"))
    found = [(alt, target) for alt, target in MARKDOWN_IMAGE.findall(text)]
    for body in HTML_IMG.findall(text):
        attrs = attributes(body)
        found.append((attrs.get("alt"), attrs.get("src", "")))
    for body in HTML_SOURCE.findall(text):
        attrs = attributes(body)
        for candidate in attrs.get("srcset", "").split(","):
            if candidate.strip():
                found.append((None, candidate.split()[0]))
    return found
