#!/usr/bin/env python3
"""py-init-001: a subclass __init__ that never calls the __init__ it inherits from a class in the same file.

    python3 check.py [--json] [--exclude GLOB] [PATH ...]

A subclass that defines __init__ replaces the parent's. If it never calls the
parent's, whatever the parent's __init__ sets up is missing from the instance.
This check reports each such __init__, on the line of its `def`.

It decides only what it can prove from this one file. The parent is a class
defined once at the top level of the file that a base name of the subclass
points to; the nearest __init__ is searched base by base, depth first, which
matches the method resolution order for single inheritance and approximates it
for several bases. A parent whose __init__ has only a docstring, `pass`, `...`
or a `raise` (an abstract constructor) sets nothing up and is not reported. The parent's __init__ counts as run when
the subclass's __init__ names an attribute called __init__ anywhere in its body
(`super().__init__(...)`, `Parent.__init__(self, ...)`, or a bound method saved
in a variable first), so a call under a condition passes. A constructor with
`@overload` stubs is read by its last def, the implementation. Bases that are
imported, dotted or computed are not followed, and a class name defined twice
in the file is not analysed.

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
import collections
import fnmatch
import json
import os
import stat
import sys
import warnings

CHECK_ID = "py-init-001"
STATUS_EXIT = {"clean": 0, "findings": 1, "inconclusive": 2}
MAX_BYTES = 2_000_000
SKIP_DIRS = frozenset({"node_modules", "__pycache__", "site-packages", "venv"})


def is_overload(node):
    """True for a `@overload` or `@typing.overload` stub, which has no body to read."""
    return any(isinstance(item, ast.Name) and item.id == "overload" or isinstance(item, ast.Attribute) and item.attr == "overload"
               for item in node.decorator_list)


def own_init(cls):
    """The class's own __init__: the last def that is not an overload stub, since the last def is the one that stays."""
    inits = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "__init__" and not is_overload(node)]
    return inits[-1] if inits else None


def sets_nothing(init):
    return all(isinstance(node, (ast.Pass, ast.Raise)) or (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant))
               for node in init.body)


def reaches_an_init(init):
    """True when the body names some __init__ attribute: super().__init__(...), Parent.__init__(self), or a
    bound method kept in a variable first (`start = super().__init__`)."""
    return any(isinstance(node, ast.Attribute) and node.attr == "__init__" for node in ast.walk(init))


def inherited_init(cls, classes, answers=None, above=()):
    """(class, its __init__) of the nearest parent that sets something up, or None.

    `answers` holds the result for every class already searched in this walk, so a class that many paths
    lead to is searched once and the work grows with the number of classes, not the number of paths.
    `above` names the classes the walk came through; a parent among them is skipped, which ends a cycle
    of bases."""
    answers = {} if answers is None else answers
    if cls.name in answers:
        return answers[cls.name]
    found = None
    for base in cls.bases:
        parent = classes.get(base.id) if isinstance(base, ast.Name) else None
        if parent is None or parent.name in above:
            continue
        init = own_init(parent)
        if init is not None:
            found = None if sets_nothing(init) else (parent, init)
            break
        found = inherited_init(parent, classes, answers, above + (cls.name,))
        if found is not None:
            break
    answers[cls.name] = found
    return found


def find(tree, options):
    counted = collections.Counter(node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef))
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef) and counted[node.name] == 1}
    found = []
    for cls in classes.values():
        init = own_init(cls)
        parent = inherited_init(cls, classes) if init is not None and not reaches_an_init(init) else None
        if parent is not None:
            found.append((init.lineno, f"{cls.name}.__init__ never calls {parent[0].name}.__init__, "
                          "so what that sets up is missing"))
    return sorted(found)


def add_options(parser):
    """This check has no options of its own."""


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
        # A finding needs an `__init__` method. Non-ASCII source is not skipped: an identifier is normalised (NFKC).
        return [] if source.isascii() and b"__init__" not in source else find(tree, options)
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
