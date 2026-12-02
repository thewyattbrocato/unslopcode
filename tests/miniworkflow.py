"""A minimal, indentation-based reader for the small YAML subset the staged workflows use. No PyYAML.

Supported: `#` comments, block mappings, block sequences indented deeper than their key, `- key: value` items, plain,
"double-quoted" and 'single-quoted' scalars, flow lists such as ["3.9", "3.x"], empty values (None) and `|` block
scalars (the text, dedented, with its final newline). Anything else raises ValueError with a line number, so a workflow
that drifts out of the subset fails the test instead of being half-read.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
from __future__ import annotations

import re
from typing import Any, List, Optional

KEY = re.compile(r"^([A-Za-z0-9_.\-]+):(?:\s+(.*))?$")


def strip_comment(text: str) -> str:
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or text[i - 1] in " \t"):
            return text[:i].rstrip()
    return text.rstrip()


def scalar(text: str, number: int) -> Any:
    text = text.strip()
    if not text:
        return None
    if text[0] in "\"'":
        if len(text) < 2 or text[-1] != text[0]:
            raise ValueError(f"line {number}: unterminated quoted scalar")
        return text[1:-1]
    if text.startswith("["):
        if not text.endswith("]"):
            raise ValueError(f"line {number}: unterminated flow list")
        inner = text[1:-1].strip()
        return [scalar(part, number) for part in re.findall(r'"[^"]*"|\'[^\']*\'|[^,\s][^,]*', inner)] if inner else []
    if text[0] in "{&*!>%@`":
        raise ValueError(f"line {number}: {text[0]!r} is outside the supported subset")
    return text


class Reader:
    def __init__(self, text: str):
        self.raw = text.split("\n")
        self.i = 0

    def indent(self, line: str) -> int:
        return len(line) - len(line.lstrip(" "))

    def skip(self) -> Optional[int]:
        while self.i < len(self.raw):
            line = self.raw[self.i]
            if re.match(r"^ *\t", line):
                raise ValueError(f"line {self.i + 1}: a tab indents")
            if line.strip() and not line.lstrip().startswith("#"):
                return self.i
            self.i += 1
        return None

    def node(self, minimum: int) -> Any:
        at = self.skip()
        if at is None or self.indent(self.raw[at]) < minimum:
            return None
        indent = self.indent(self.raw[at])
        return self.sequence(indent) if self.raw[at].lstrip().startswith("- ") or self.raw[at].strip() == "-" \
            else self.mapping(indent)

    def block_scalar(self, parent: int) -> str:
        lines: List[str] = []
        while self.i < len(self.raw):
            line = self.raw[self.i]
            if line.strip() and self.indent(line) <= parent:
                break
            lines.append(line)
            self.i += 1
        while lines and not lines[-1].strip():
            lines.pop()
        width = min((self.indent(line) for line in lines if line.strip()), default=0)
        return "\n".join(line[width:] for line in lines) + "\n"

    def mapping(self, indent: int) -> dict:
        found: dict = {}
        while True:
            at = self.skip()
            if at is None or self.indent(self.raw[at]) != indent or self.raw[at].lstrip().startswith("- "):
                if at is not None and self.indent(self.raw[at]) > indent:
                    raise ValueError(f"line {at + 1}: unexpected indentation")
                return found
            match = KEY.match(strip_comment(self.raw[at].strip()))
            if not match:
                raise ValueError(f"line {at + 1}: not a `key: value` line")
            key, rest = match.group(1), (match.group(2) or "")
            if key in found:
                raise ValueError(f"line {at + 1}: duplicate key {key}")
            self.i = at + 1
            if rest in ("|", "|-"):
                found[key] = self.block_scalar(indent)
            elif rest == "":
                found[key] = self.node(indent + 1)
            else:
                found[key] = scalar(rest, at + 1)

    def sequence(self, indent: int) -> list:
        found: list = []
        while True:
            at = self.skip()
            if at is None or self.indent(self.raw[at]) != indent or not self.raw[at].lstrip().startswith("-"):
                return found
            line = self.raw[at]
            body = strip_comment(line.lstrip()[1:].strip())
            if not body:
                self.i = at + 1
                found.append(self.node(indent + 1))
            elif KEY.match(body):
                self.raw[at] = " " * (indent + 2) + line.lstrip()[1:].strip()
                found.append(self.mapping(indent + 2))
            else:
                self.i = at + 1
                found.append(scalar(body, at + 1))


def loads(text: str) -> Any:
    reader = Reader(text)
    value = reader.node(0)
    if reader.skip() is not None:
        raise ValueError(f"line {reader.i + 1}: text after the document")
    return value
