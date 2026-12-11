"""Run the unit tests the way `make test` does, and say which checks a missing tool kept from running.

    python3 tests/run_suite.py [--require-tools] [--shards N] [-p PATTERN] [START_DIR]

START_DIR defaults to the folder this file is in; discovery is `unittest discover -s START_DIR -p PATTERN`
(default pattern test*.py). A test that skips through toolskip.py (`toolskip.reason`, which `toolskip.skip_unless_on_path`
uses) is a check that never ran: the catalog's fixtures are the main case. No other skip is counted, whatever it says.
The run then ends with an INCOMPLETE line that counts those tests and names the tools. With --require-tools, or REQUIRE_TOOLS set to anything but "" or "0" in the environment, that
line is an error and the exit status is 3. Exit status 1 is a failed test, and beats 3. A start directory
that holds no test is an error, so a mistyped path cannot pass.

--shards N (or SUITE_SHARDS=N in the environment; the flag wins) runs the same tests in up to N parallel child processes, split
by test module, each with its own temporary folder, and prints the same summary lines; see suite_shards.py. One shard, or none,
is the run described above, in this process. A merged total that differs from what discovery found is an error (exit status 2).
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

import toolskip

NO_TOOLS = 3
SHARDS_ENV = "SUITE_SHARDS"


def missing_tools(skipped) -> dict:
    """Tool name -> number of tests skipped for lack of it."""
    found: dict = {}
    for _, reason in skipped:
        for name in dict.fromkeys(toolskip.tools_in(reason)):
            found[name] = found.get(name, 0) + 1
    return found


def shards_wanted(args: list):
    """The shard count from --shards N / --shards=N (removed from `args`) or SUITE_SHARDS; 1 when neither is set.

    Returns an error message instead of a number when the value is not a whole number of 1 or more.
    """
    given, where = os.environ.get(SHARDS_ENV, ""), SHARDS_ENV
    for at, arg in enumerate(args):
        if arg == "--shards" or arg.startswith("--shards="):
            if arg == "--shards":
                if at + 1 >= len(args):
                    return "run_suite: --shards needs a number of shards"
                given = args[at + 1]
                del args[at : at + 2]
            else:
                given = arg.partition("=")[2]
                del args[at]
            where = "--shards"
            break
    if given == "" and where == SHARDS_ENV:
        return 1
    if not given.isascii() or not given.isdigit() or int(given) < 1:
        return f"run_suite: the number of shards must be a whole number of 1 or more; {where} was {given!r}"
    return int(given)


def main(argv: list) -> int:
    args = list(argv)
    shards = shards_wanted(args)
    if isinstance(shards, str):
        print(shards, file=sys.stderr)
        return 2
    required = os.environ.get("REQUIRE_TOOLS", "") not in ("", "0")
    if "--require-tools" in args:
        args.remove("--require-tools")
        required = True
    pattern = "test*.py"
    if "-p" in args:
        at = args.index("-p")
        if at + 1 >= len(args):
            print(__doc__, file=sys.stderr)
            return 2
        pattern = args[at + 1]
        del args[at : at + 2]
    if len(args) > 1 or (args and args[0].startswith("-")):
        print(__doc__, file=sys.stderr)
        return 2
    start_arg = args[0] if args else None
    start = Path(start_arg or Path(__file__).resolve().parent).resolve()
    if not start.is_dir():
        print(f"{start}: not a directory", file=sys.stderr)
        return 2
    suite = unittest.TestLoader().discover(str(start), pattern=pattern, top_level_dir=str(start))
    if suite.countTestCases() == 0:
        print(f"no tests found under {start}", file=sys.stderr)
        return 2
    result = None
    if shards > 1:
        import suite_shards  # only a sharded run needs it

        try:
            result = suite_shards.run(suite, shards, start, start_arg)
        except suite_shards.Refused as refusal:
            print(refusal, file=sys.stderr)
            return 2
    if result is None:  # one shard, or fewer than two modules to split: run in this process
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful():
        return 1
    tools = missing_tools(result.skipped)
    if tools:
        count = sum(1 for _, reason in result.skipped if toolskip.tools_in(reason))
        names = ", ".join(sorted(tools))
        print(
            f"INCOMPLETE: {count} test{'' if count == 1 else 's'} {'was' if count == 1 else 'were'} skipped because "
            f"{names} {'is' if len(tools) == 1 else 'are'} not installed, so those checks never ran."
            + (" REQUIRE_TOOLS is set, so this run fails." if required else
               " Put the tools on PATH; REQUIRE_TOOLS=1 makes this run fail instead."),
            file=sys.stderr,
        )
        if required:
            return NO_TOOLS
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
