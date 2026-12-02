#!/usr/bin/env python3
"""py-cplx-003: a function whose cognitive complexity is over 15.

    python3 check.py [--json] [--exclude GLOB] [--max N] [PATH ...]

Cognitive complexity is the measure described in the SonarSource white paper
of that name: it adds up the breaks in a function's linear flow and counts a
break more the deeper it sits. This script applies it to Python as follows.
Each of these adds 1, plus the nesting depth where it says "nested":
`if` (nested), `elif` and `else` (flat), a conditional expression (nested),
`for`, `async for` and `while` (nested), `except` (nested), `match` (nested),
and each run of the same boolean operator in an expression (flat, so `a and b
and c` is 1 and `a and b or c` is 2). The bodies of those, and the body of a
lambda or of a function defined inside the function, are one level deeper.
`try`, `finally`, `with`, `return`, `break`, `continue` and the `else` of a
loop add nothing. A comprehension's own `for` and `if` add nothing, though
boolean operators inside it count as anywhere else, and recursion is not
counted, so the score can fall below another implementation's. A nested
function counts toward the function that holds it, and is not scored alone.
Methods are reported as Class.method, on the line of their `def`, when the
score is over --max (default 15, the limit the SonarSource tools start with;
no study has measured a best limit).

PATH is a file or a directory (default: the current directory; write `--`
before a PATH that starts with a dash). A directory is searched for *.py
files; hidden directories, node_modules, venv, site-packages, __pycache__ and
symbolic links are skipped. --exclude (repeatable) skips paths that match an
fnmatch pattern written with `/`. Exit status: 0 clean (every file was
checked and nothing was found), 1 findings (nothing was left unchecked), 2
inconclusive (a path was left unchecked, so the run cannot call the tree clean;
the findings it did make are still printed) or bad usage. Before this, a tree
with unchecked paths exited 0 or 1, and 3 meant nothing could be read; 3 is now
2. With --json the script prints one JSON object (check, findings, unchecked,
status, reasons) and exits with the same status: status is clean, findings or
inconclusive, and reasons lists why a run is inconclusive. Listed as unchecked,
on stderr or in the JSON: a file that is not valid Python 3, is not a regular file, cannot be read, is larger than
2,000,000 bytes or nests too deeply to analyse, and a directory that cannot
be listed. Standard library only, no network, and it parses files and never
runs them.
"""
from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import os
import stat
import sys
import warnings

CHECK_ID = "py-cplx-003"
STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}
DEFAULT_MAX = 15
MAX_BYTES = 2_000_000
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "site-packages", "venv"})
TRY_NODES = tuple(getattr(ast, name) for name in ("Try", "TryStar") if hasattr(ast, name))
LOOPS = (ast.For, ast.AsyncFor, ast.While)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


class Scorer:
    def __init__(self):
        self.score = 0

    def body(self, statements, nesting):
        for node in statements:
            self.statement(node, nesting)

    def statement(self, node, nesting):
        if isinstance(node, ast.If):
            self.branches(node, nesting)
        elif isinstance(node, LOOPS):
            self.score += 1 + nesting
            self.expressions(node, nesting, skip=("body", "orelse"))
            self.body(node.body + node.orelse, nesting + 1)
        elif isinstance(node, TRY_NODES):
            self.body(node.body, nesting)
            for handler in node.handlers:
                self.score += 1 + nesting
                self.expressions(handler, nesting, skip=("body",))
                self.body(handler.body, nesting + 1)
            self.body(node.orelse + node.finalbody, nesting)
        elif hasattr(ast, "Match") and isinstance(node, ast.Match):
            self.score += 1 + nesting
            self.expr(node.subject, nesting)
            for case in node.cases:
                if case.guard is not None:
                    self.expr(case.guard, nesting + 1)
                self.body(case.body, nesting + 1)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            self.expressions(node, nesting, skip=("body",))
            self.body(node.body, nesting)
        elif isinstance(node, FUNCTIONS):
            self.body(node.body, nesting + 1)
        elif isinstance(node, ast.ClassDef):
            self.body(node.body, nesting)
        else:
            self.expressions(node, nesting)

    def branches(self, node, nesting):
        self.score += 1 + nesting
        self.expr(node.test, nesting)
        self.body(node.body, nesting + 1)
        while node.orelse:
            only = node.orelse[0]
            if len(node.orelse) == 1 and isinstance(only, ast.If) and only.col_offset == node.col_offset:  # elif
                self.score += 1
                self.expr(only.test, nesting)
                self.body(only.body, nesting + 1)
                node = only
            else:
                self.score += 1
                self.body(node.orelse, nesting + 1)
                break

    def expressions(self, node, nesting, skip=()):
        for name, value in ast.iter_fields(node):
            if name in skip:
                continue
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.AST):
                    self.expr(child, nesting)

    def expr(self, node, nesting, parent_operator=None):
        if isinstance(node, ast.BoolOp):
            self.score += 0 if type(node.op) is parent_operator else 1
            for value in node.values:
                self.expr(value, nesting, type(node.op))
        elif isinstance(node, ast.IfExp):
            self.score += 1 + nesting
            self.expr(node.test, nesting)
            self.expr(node.body, nesting + 1)
            self.expr(node.orelse, nesting + 1)
        elif isinstance(node, ast.Lambda):
            self.expr(node.body, nesting + 1)
        else:
            for child in ast.iter_child_nodes(node):
                self.expr(child, nesting)


def functions(node, prefix=""):
    """(qualified name, def node) for each function not inside another function."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, FUNCTIONS):
            yield prefix + child.name, child
        else:
            yield from functions(child, prefix + child.name + "." if isinstance(child, ast.ClassDef) else prefix)


def find(tree, options):
    found = []
    for name, node in functions(tree):
        scorer = Scorer()
        scorer.body(node.body, 0)
        if scorer.score > options.max:
            found.append((node.lineno, f"{name} has cognitive complexity {scorer.score}, over the limit of {options.max}"))
    return sorted(found)


def add_options(parser):
    parser.add_argument("--max", type=int, default=DEFAULT_MAX, metavar="N",
                        help=f"report functions with a score over N (default {DEFAULT_MAX})")


# --- command line, the same in every check script ---------------------------------------------


def python_files(paths, excludes, unreadable):
    """The *.py files to check; a directory that cannot be listed is added to `unreadable`."""
    for given in paths:
        if os.path.isfile(given):
            candidates = [os.path.normpath(given)]
        else:
            candidates = []
            for base, dirs, files in os.walk(given, onerror=lambda error: unreadable.append(os.path.normpath(error.filename))):
                dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
                candidates += [os.path.normpath(os.path.join(base, name)) for name in sorted(files)
                               if name.endswith(".py") and not os.path.islink(os.path.join(base, name))]
        for path in candidates:
            if not any(fnmatch.fnmatch(path.replace(os.sep, "/"), pattern) for pattern in excludes):
                yield path


def check_file(path, options):
    """The findings in one file, or None when it is not a regular file of at most MAX_BYTES, cannot be
    read, is not valid Python 3 or nests too deeply to analyse."""
    try:
        info = os.stat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return None
        with open(path, "rb") as handle:
            return find(ast.parse(handle.read(), filename=path), options)
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def main(argv):
    parser = argparse.ArgumentParser(prog=os.path.basename(__file__), description=__doc__.split("\n")[0])
    parser.add_argument("paths", nargs="*", default=["."], metavar="PATH")
    parser.add_argument("--json", action="store_true", help="print one JSON object and exit with the status")
    parser.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="skip paths matching this fnmatch pattern")
    add_options(parser)
    args = parser.parse_args(argv)
    missing = [path for path in args.paths if not os.path.exists(path)]
    if missing:
        parser.error(f"no such path: {missing[0]}")
    warnings.simplefilter("ignore")
    found, unchecked, unreadable, checked = [], [], [], 0
    for path in python_files(args.paths, args.exclude, unreadable):
        result = check_file(path, args)
        if result is None:
            unchecked.append(path)
        else:
            checked += 1
            found += [(path, line, message) for line, message in result]
    unchecked += unreadable
    status = "inconclusive" if unchecked else "findings" if found else "clean"
    if args.json:
        items = [{"file": path, "line": line, "message": message} for path, line, message in found]
        reasons = ([{"kind": "unchecked", "count": len(unchecked),
                     "message": f"{len(unchecked)} {'path' if len(unchecked) == 1 else 'paths'} could not be checked "
                                "(unreadable, too large or not valid Python 3)"}] if unchecked else [])
        print(json.dumps({"check": CHECK_ID, "findings": items, "unchecked": unchecked, "status": status, "reasons": reasons}))
        return STATUS_EXIT[status]
    for path in unchecked:
        print(f"{path}: not checked (unreadable, too large or not valid Python 3)", file=sys.stderr)
    for path, line, message in found:
        print(f"{path}:{line}: {CHECK_ID}: {message}")
    if unchecked:
        print(f"{CHECK_ID}: inconclusive: {len(unchecked)} not checked, so this is not a clean result", file=sys.stderr)
    return STATUS_EXIT[status]


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except Exception as error:  # a crash must not exit 1, which means findings
        print(f"{CHECK_ID}: could not finish: {type(error).__name__}: {error}", file=sys.stderr)
        code = STATUS_EXIT["inconclusive"]
    sys.exit(code)
