"""The one way a test says "I did not run because an analysis tool is missing", and the one way run_suite.py reads it.

A skip reason is a string, and unittest keeps nothing else about a skip. So the reason has one fixed form, written
by `reason()` and read by `tools_in()`; run_suite.py counts exactly the skips that have it, and no prose is guessed at.
A test that depends on ruff, ast-grep, eslint or knip skips through this module and no other way.
"""
from __future__ import annotations

import shutil
import unittest
from typing import List

PREFIX = "tool not on PATH: "


def reason(*tools: str) -> str:
    """The skip reason that says these tools were missing."""
    return PREFIX + ", ".join(tools)


def tools_in(skip_reason: str) -> List[str]:
    """The tools a skip reason says were missing; [] when it is not a missing-tool reason."""
    if not skip_reason.startswith(PREFIX):
        return []
    return [name for name in skip_reason[len(PREFIX):].split(", ") if name]


def skip_unless_on_path(*tools: str):
    """Decorator: skip the test (or class) when one of `tools` is not on PATH."""
    missing = [name for name in tools if shutil.which(name) is None]
    return unittest.skipIf(bool(missing), reason(*missing))
