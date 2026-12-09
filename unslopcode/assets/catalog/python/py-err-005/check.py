#!/usr/bin/env python3
"""py-err-005: an except handler that an earlier handler of the same try already catches.

    python3 check.py [--json] [--exclude GLOB] [PATH ...]

A try statement tries its except clauses in order and runs the first one that
matches, and a clause matches the exception's class or any base of it. So a
handler for a subclass that comes after a handler for one of its bases never
runs. This check reports each such handler, on the line of its `except`.

It decides only what it can prove from this one file. A handler type is known
when it is a builtin exception class, or a class defined once at the top level
of the file whose bases it can follow by name. A name the file imports, assigns,
binds as a parameter, with `except ... as` or defines anywhere else, a dotted
name such as `json.JSONDecodeError` and any other expression are unknown, and
a handler with an unknown type is never reported. A file with a star import
(`from module import *`) may rebind any builtin name, so its builtin names are
all unknown there; classes defined in the file stay known. A handler that
repeats an earlier class exactly is left to ruff B025. `except*` groups are not
compared.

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
import builtins
import collections
import fnmatch
import json
import os
import stat
import sys
import warnings

CHECK_ID = "py-err-005"
STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}
MAX_BYTES = 2_000_000
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "site-packages", "venv"})


def builtin_exception(name):
    found = getattr(builtins, name, None)
    return found if isinstance(found, type) and issubclass(found, BaseException) else None


class Names:
    """What the names a file uses for exception classes stand for, as far as this file shows."""

    def __init__(self, tree):
        self.classes = collections.Counter()
        self.other = set()
        self.star = False
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                self.classes[node.name] += 1
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.other.add(node.name)
            elif isinstance(node, ast.arg):
                self.other.add(node.arg)
            elif isinstance(node, ast.alias):
                self.star = self.star or node.name == "*"
                self.other.add((node.asname or node.name).split(".")[0])
            elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                self.other.add(node.id)
            elif isinstance(node, ast.ExceptHandler) and node.name:
                self.other.add(node.name)
        self.defined = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}

    def key(self, name):
        """The class a bare name stands for: a builtin class, ("file", name), or None when unknown.

        A `from module import *` may rebind any builtin name, so then no builtin name is known."""
        if name in self.other:
            return None
        if name in self.classes:
            return ("file", name) if self.classes[name] == 1 and name in self.defined else None
        return None if self.star else builtin_exception(name)

    def ancestors(self, key, seen=None):
        """Every class key that `key` is known to derive from, itself included."""
        if not isinstance(key, tuple):
            return set(key.__mro__)
        seen = seen if seen is not None else set()
        if key in seen:
            return set()
        seen.add(key)
        found = {key}
        for base in self.defined[key[1]].bases:
            if isinstance(base, ast.Name) and self.key(base.id) is not None:
                found |= self.ancestors(self.key(base.id), seen)
        return found


def handler_keys(names, handler):
    """The class keys a handler lists, or None when any of them is unknown (or it has no type)."""
    kind = handler.type
    parts = kind.elts if isinstance(kind, ast.Tuple) else [kind]
    keys = [names.key(part.id) if isinstance(part, ast.Name) else None for part in parts]
    return None if kind is None or not keys or None in keys else keys


def add_options(parser):
    """This check has no options of its own."""


def label(key):
    return key[1] if isinstance(key, tuple) else key.__name__


def find(tree, options):
    names, found = Names(tree), []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        covered = {}
        for handler in node.handlers:
            keys = handler_keys(names, handler)
            if keys is None:
                continue
            reasons = [{key: covered[key] for key in names.ancestors(one) if key in covered} for one in keys]
            if all(reasons) and any(one not in covered for one in keys):
                by = sorted({label(key) for reason in reasons for key in reason})
                found.append((handler.lineno, f"except {ast.unparse(handler.type)} can never run: "
                              f"an earlier handler already catches {', '.join(by)}"))
            for one in keys:
                covered.setdefault(one, handler.lineno)
    return sorted(found)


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
            source = handle.read()
        tree = ast.parse(source, filename=path)
        # A finding needs a handler that an earlier handler of the same `try` covers, so two `except` keywords.
        return [] if source.count(b"except") < 2 else find(tree, options)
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
