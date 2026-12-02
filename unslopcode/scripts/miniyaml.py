"""A strict YAML subset: the storage format for the rules ledger and catalog data.

Why not full YAML or JSON: the standard library has no YAML parser, and the
design wants a file people read and review in git. JSON is valid YAML but is
hard to review and edit. Instead this module reads and writes the block-style
subset below, and rejects everything else with a line number, so a file it
accepts means the same thing to any real YAML tool.

Grammar:
  document   a block mapping or a block sequence, indented two spaces per level
  mapping    `key: value` lines; keys match [A-Za-z][A-Za-z0-9_-]*
  sequence   `- value` lines, or `- key: value` starting a mapping item
  scalar     a double-quoted string (JSON escapes), an integer, true, false,
             null, or a plain string [A-Za-z][A-Za-z0-9_./@-]* that is not a
             YAML 1.1 boolean word
  empty      `[]` and `{}` are the only flow collections
Not supported, and rejected: comments (a rewrite would lose them), flow
collections with content, anchors, tags, multi-line scalars, floats, tabs,
nested sequences, duplicate keys.

dumps() emits the canonical form: keys sorted (LEAD_KEYS first, so a rule starts
with its id), two-space indent, strings quoted unless plain is unambiguous, one
trailing newline. loads(dumps(x)) == x and
dumps(loads(dumps(x))) == dumps(x).
"""
from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
KEY_VALUE = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?$")
PLAIN = re.compile(r"[A-Za-z][A-Za-z0-9_./@-]*")
INTEGER = re.compile(r"-?(?:0|[1-9][0-9]*)")
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
LEAD_KEYS = ("format", "id", "title", "status")
AMBIGUOUS = frozenset({"true", "false", "null", "yes", "no", "on", "off", "y", "n"})


class YamlError(ValueError):
    pass


class Line(NamedTuple):
    number: int
    indent: int
    text: str


def _fail(line: Line, message: str):
    raise YamlError(f"line {line.number}: {message}")


def _scalar(text: str, line: Line) -> Any:
    if text == "[]":
        return []
    if text == "{}":
        return {}
    if text.startswith('"'):
        match = QUOTED.match(text)
        if match is None or match.end() != len(text):
            _fail(line, "text after a quoted string, or an unterminated string")
        try:
            return json.loads(text)
        except ValueError:
            _fail(line, f"invalid escape or control character in string {text}")
    if text in ("true", "false"):
        return text == "true"
    if text == "null":
        return None
    if INTEGER.fullmatch(text):
        return int(text)
    if PLAIN.fullmatch(text):
        if text.lower() in AMBIGUOUS:
            _fail(line, f"{text!r} is ambiguous in YAML; quote it")
        return text
    _fail(line, f"unsupported value {text!r}; quote strings, no floats or flow collections")


def _lines(text: str) -> list:
    lines = []
    for number, raw in enumerate(text.split("\n"), start=1):
        stripped = raw.lstrip(" ")
        if not stripped:
            continue
        line = Line(number, len(raw) - len(stripped), stripped)
        if stripped.startswith("\t") or stripped != stripped.rstrip():
            _fail(line, "tabs and trailing whitespace are not allowed")
        if stripped.startswith("#"):
            _fail(line, "comments are not supported (a rewrite would lose them)")
        lines.append(line)
    return lines


def _block(lines: list, pos: int, indent: int):
    if lines[pos].text.startswith("-"):
        return _sequence(lines, pos, indent)
    return _mapping(lines, pos, indent)


def _mapping(lines: list, pos: int, indent: int):
    result: dict = {}
    while pos < len(lines) and lines[pos].indent == indent:
        line = lines[pos]
        match = KEY_VALUE.match(line.text)
        if match is None:
            _fail(line, f"expected `key: value`, got {line.text!r}")
        key, rest = match.group(1), match.group(2)
        if key in result:
            _fail(line, f"duplicate key {key!r}")
        pos += 1
        if rest is not None:
            result[key] = _scalar(rest, line)
        elif pos < len(lines) and lines[pos].indent == indent + 2:
            result[key], pos = _block(lines, pos, indent + 2)
        else:
            _fail(line, f"key {key!r} has no value (indent nested items two spaces; write null for empty)")
    return result, pos


def _sequence(lines: list, pos: int, indent: int):
    result: list = []
    while pos < len(lines) and lines[pos].indent == indent:
        line = lines[pos]
        if not line.text.startswith("- "):
            _fail(line, f"expected `- item`, got {line.text!r}")
        rest = line.text[2:]
        if KEY_VALUE.match(rest):
            lines[pos] = Line(line.number, indent + 2, rest)
            item, pos = _mapping(lines, pos, indent + 2)
        else:
            item, pos = _scalar(rest, line), pos + 1
        result.append(item)
    return result, pos


def loads(text: str) -> Any:
    lines = _lines(text)
    if not lines:
        raise YamlError("empty document")
    try:
        value, pos = _block(lines, 0, lines[0].indent)
    except YamlError:
        raise
    except ValueError:  # a whole number with too many digits for int()
        raise YamlError("a number in it has too many digits to read") from None
    except RecursionError:
        raise YamlError("nested too deeply to read") from None
    if pos != len(lines):
        _fail(lines[pos], "unexpected indentation")
    return value


def scalar_text(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if PLAIN.fullmatch(value) and value.lower() not in AMBIGUOUS:
            return value
        return json.dumps(value, ensure_ascii=False)
    if value == [] or value == {}:
        return "[]" if isinstance(value, list) else "{}"
    raise TypeError(f"cannot store {type(value).__name__} in the YAML subset")


def _emit(value: Any, indent: int):
    pad = " " * indent
    if isinstance(value, dict):
        for key in sorted(value, key=lambda k: (LEAD_KEYS.index(k) if k in LEAD_KEYS else len(LEAD_KEYS), k)):
            if not isinstance(key, str) or not KEY.fullmatch(key):
                raise TypeError(f"unsupported mapping key {key!r}")
            child = value[key]
            if isinstance(child, (dict, list)) and child:
                yield f"{pad}{key}:"
                yield from _emit(child, indent + 2)
            else:
                yield f"{pad}{key}: {scalar_text(child)}"
    else:
        for item in value:
            if isinstance(item, dict) and item:
                lines = list(_emit(item, indent + 2))
                yield f"{pad}- {lines[0][indent + 2:]}"
                yield from lines[1:]
            elif isinstance(item, list) and item:
                raise TypeError("nested sequences are not supported")
            else:
                yield f"{pad}- {scalar_text(item)}"


def dumps(value: Any) -> str:
    if not isinstance(value, (dict, list)) or not value:
        raise TypeError("a document must be a non-empty mapping or sequence")
    return "\n".join(_emit(value, 0)) + "\n"
