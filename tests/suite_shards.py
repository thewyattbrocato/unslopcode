"""Run the suite in parallel shards, one child process per test module, and give the result a serial run would give.

run_suite.py calls `run()` when `--shards N` (or SUITE_SHARDS=N) asks for more than one shard; with one shard, or none,
this file is never imported. The discovered modules are queued heaviest first (the CPU seconds in suite_costs.json next to
the tests when it names the module, else the test count times 0.7 s) and at most N children run at once; a module is
never split. Each child is a process of the same Python with its own fresh temporary folder (TMPDIR), removed when it ends,
and PYTHONDONTWRITEBYTECODE set, so a test that writes a fixed name in the temporary folder cannot meet another module's
file, and the environment variable that asked for shards is not inherited (a test that runs this runner itself runs it
serially). The children report to files; the parent merges them and prints what `unittest` prints for a serial run: the
failing tests with their tracebacks, then "Ran N tests in S.SSSs" and "OK (skipped=K)" or "FAILED (...)", so
scripts/record_testing.py reads both alike.

Each child must run as many tests as discovery found in its module; if one does not, `run()` refuses (exit 2 in
run_suite.py), because a count that does not match proves nothing. The one exception is a module whose own setUpClass or
setUpModule failed or skipped, whose tests a serial run does not count either. A child that ends without a report (a signal, an
`os._exit`, SUITE_SHARD_TIMEOUT seconds, default 3600, without finishing) is an error that shows how it ended and what it
printed. A failing test prints the serial command that reruns its module alone; nothing is rerun automatically, and a failure
is a failure until it is reproduced or explained.

The child entry point is this file run as a script: `python suite_shards.py --child RESULT_FILE START MODULE...`.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

COSTS_FILE = "suite_costs.json"
SECONDS_PER_TEST = 0.7  # the weight of a module the cost file does not name, per test

ENV_VAR = "SUITE_SHARDS"
TIMEOUT_ENV = "SUITE_SHARD_TIMEOUT"
DEFAULT_TIMEOUT = 3600.0
RULE_1, RULE_2 = "=" * 70, "-" * 70


class Refused(Exception):
    """The sharded run cannot be trusted; run_suite.py prints the message and exits 2."""


def tests_of(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from tests_of(item)
        else:
            yield item


def module_of(test) -> str:
    """The test module a test lives in; a module that failed to import is a one-test module under its own name."""
    if type(test).__name__ == "_FailedTest":
        return test._testMethodName
    return type(test).__module__


def weights(counts: Dict[str, int], start: Path) -> Dict[str, float]:
    """What a module is expected to cost: its CPU seconds in suite_costs.json when that names it, else tests times 0.7 s."""
    try:
        costs = json.loads((start / COSTS_FILE).read_text(encoding="utf-8"))
        costs = {name: float(value) for name, value in costs.items()} if isinstance(costs, dict) else {}
    except (OSError, ValueError, TypeError, AttributeError):
        costs = {}
    return {name: costs.get(name, count * SECONDS_PER_TEST) for name, count in counts.items()}


def queue_of(counts: Dict[str, int], start: Path) -> List[str]:
    """The modules in the order they start: heaviest first, ties by name."""
    weight = weights(counts, start)
    return sorted(counts, key=lambda name: (-weight[name], name))


def timeout_seconds() -> float:
    try:
        value = float(os.environ.get(TIMEOUT_ENV, ""))
    except ValueError:
        return DEFAULT_TIMEOUT
    return value if value > 0 else DEFAULT_TIMEOUT


# ---- the child ------------------------------------------------------------------------------------------

def child(argv: List[str]) -> int:
    result_file, start, *names = argv
    if start not in sys.path:
        sys.path.insert(0, start)
    suite = unittest.TestLoader().loadTestsFromNames(names)
    started, cpu = time.time(), sum(os.times()[:4])
    with open(os.devnull, "w") as quiet:
        result = unittest.TextTestRunner(stream=quiet, verbosity=1).run(suite)

    def row(test, text):
        return [result.getDescription(test), text]

    def class_level(test):
        return type(test).__name__ == "_ErrorHolder" and str(test).startswith(("setUpClass", "setUpModule"))

    report = {"ran": result.testsRun, "seconds": time.time() - started, "cpu": sum(os.times()[:4]) - cpu,
              "failures": [row(test, text) for test, text in result.failures],
              "errors": [row(test, text) for test, text in result.errors],
              "skipped": [[result.getDescription(test), reason] for test, reason in result.skipped],
              "setup": any(class_level(test) for test, _ in result.errors + result.skipped),
              "expected": len(result.expectedFailures),
              "unexpected": [row(test, "") for test in result.unexpectedSuccesses]}
    Path(result_file).write_text(json.dumps(report), encoding="utf-8")
    return 0


# ---- the parent -----------------------------------------------------------------------------------------

class Merged:
    """What a TextTestResult holds, merged from the children; `skipped` is the pairs run_suite.py reads."""

    def __init__(self):
        self.ran = 0
        self.failures: list = []
        self.errors: list = []
        self.skipped: list = []
        self.expected = 0
        self.unexpected: list = []
        self.unfinished: list = []  # modules of a child that sent no report

    def wasSuccessful(self) -> bool:
        return not (self.failures or self.errors or self.unexpected)


def how_it_ended(code: int) -> str:
    if code < 0:
        try:
            return f"killed by signal {-code} ({signal.Signals(-code).name})"
        except ValueError:
            return f"killed by signal {-code}"
    return f"exited with exit code {code}"


def rerun_command(module: str, start_arg: Optional[str]) -> str:
    name = module.rsplit(".", 1)[-1] + ".py"
    return "python3 tests/run_suite.py -p " + shlex.quote(name) + (" " + shlex.quote(start_arg) if start_arg else "")


class Job:
    """One module running in one child with its own temporary folder."""

    def __init__(self, module: str, folder: Path, start: Path):
        self.module, self.folder, self.began = module, folder, time.time()
        self.tmp = Path(tempfile.mkdtemp(prefix="t", dir=folder))
        self.report = folder / f"{self.tmp.name}.json"
        self.log = folder / f"{self.tmp.name}.log"
        env = {key: value for key, value in os.environ.items() if key != ENV_VAR}
        env.update(TMPDIR=str(self.tmp), PYTHONDONTWRITEBYTECODE="1")
        command = [sys.executable, str(Path(__file__).resolve()), "--child", str(self.report), str(start), module]
        with self.log.open("w", encoding="utf-8") as out:
            self.proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env,
                                         start_new_session=True)

    def stop(self) -> None:
        """End the child and anything it started."""
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
        self.proc.wait()

    def finish(self, timed_out: float = 0.0) -> dict:
        """Read the finished child: its report, or the error that stands for the report it never sent. Removes its folder."""
        log = self.log.read_text(encoding="utf-8", errors="replace").rstrip("\n")
        ended = f"ran for {timed_out:.0f} seconds without finishing and was ended ({TIMEOUT_ENV})" if timed_out else \
            how_it_ended(self.proc.returncode)
        try:
            if timed_out or self.proc.returncode != 0:
                raise ValueError(ended)
            data = json.loads(self.report.read_text(encoding="utf-8"))
            outcome = {"crash": False, "module": self.module, "log": log, "report": data, "ended": ""}
        except (OSError, ValueError):
            title = f"{self.module}: its child process did not finish"
            body = (f"The child process for {self.module} {ended} and sent no report, so its tests were not counted.\n"
                    f"Rerun the module serially to see what ends the process.\n")
            outcome = {"crash": True, "module": self.module, "log": log, "ended": ended,
                       "report": {"failures": [], "errors": [[title, body]], "skipped": [], "expected": 0,
                                  "unexpected": [], "ran": 0, "setup": False}}
        shutil.rmtree(self.tmp, ignore_errors=True)
        return outcome


def run(suite, shards: int, start: Path, start_arg: Optional[str], stream=None) -> Optional[Merged]:
    """Run the discovered `suite` with up to `shards` children at once and print the serial-style report.

    Returns the merged result, or None when there are fewer than two modules to run side by side (the caller runs it in process).
    Raises Refused when the children's total is not the discovery count.
    """
    stream = stream or sys.stderr
    discovered = list(tests_of(suite))
    counts = Counter(module_of(test) for test in discovered)
    queue = queue_of(counts, start)
    workers = min(shards, len(queue))
    if workers < 2:
        return None
    order: Dict[str, int] = {}
    for at, test in enumerate(discovered):
        order.setdefault(module_of(test), at)
    limit = timeout_seconds()
    outer = Path(tempfile.mkdtemp(prefix="s"))
    stream.write(f"sharded run: {len(queue)} modules in up to {workers} parallel shards, one child per module, each with its "
                 f"own temporary folder\n")
    started = time.time()
    running: List[Job] = []
    outcomes: Dict[str, dict] = {}
    try:
        while queue or running:
            while queue and len(running) < workers:
                running.append(Job(queue.pop(0), outer, start))
            time.sleep(0.05)
            for job in list(running):
                alive = job.proc.poll() is None
                late = alive and time.time() - job.began > limit
                if alive and not late:
                    continue
                if late:
                    job.stop()
                running.remove(job)
                outcomes[job.module] = outcome = job.finish(limit if late else 0.0)
                note = outcome["report"]
                text = (f"did not finish ({outcome['ended']})" if outcome["crash"] else
                        f"ran {note['ran']} test{'' if note['ran'] == 1 else 's'} in {note['seconds']:.1f}s")
                stream.write(f"[{len(outcomes)}/{len(counts)}] {job.module}: {text}\n")
    finally:
        for job in running:
            job.stop()
        shutil.rmtree(outer, ignore_errors=True)
    merged = Merged()
    for module in sorted(outcomes):
        merge(merged, outcomes[module], order)
    seconds = time.time() - started
    if any(miscounted(outcome, counts[module]) for module, outcome in outcomes.items()):
        raise Refused(f"run_suite: the shards ran {merged.ran} tests but discovery found {len(discovered)}, so the "
                     f"sharded run proves nothing; run it serially, without --shards")
    for module in sorted(outcomes):
        outcome = outcomes[module]
        report_ = outcome["report"]
        if outcome["log"] and (outcome["crash"] or report_["failures"] or report_["errors"] or report_["unexpected"]):
            stream.write(f"{RULE_2}\noutput of {module}:\n{outcome['log']}\n")
    report(merged, seconds, stream, start_arg)
    return merged


def miscounted(outcome: dict, expected: int) -> bool:
    """A module whose child ran other than the discovered number of tests; a child that sent no report is not counted here,
    and only a failing or skipping setUpClass or setUpModule of the module's own explains fewer tests, as it does serially."""
    ran = outcome["report"]["ran"]
    return not outcome["crash"] and ran != expected and not (ran < expected and outcome["report"]["setup"])


def merge(merged: Merged, outcome: dict, order: dict) -> None:
    data = outcome["report"]
    merged.ran += data["ran"]
    merged.failures += [[description, text, outcome["module"]] for description, text in data["failures"]]
    merged.errors += [[description, text, outcome["module"]] for description, text in data["errors"]]
    merged.skipped += [(description, reason) for description, reason in data["skipped"]]
    merged.expected += data["expected"]
    merged.unexpected += [[description, text, outcome["module"]] for description, text in data["unexpected"]]
    if outcome["crash"]:
        merged.unfinished.append(outcome["module"])
    for kind in ("failures", "errors", "unexpected"):
        getattr(merged, kind).sort(key=lambda row: order.get(row[2], len(order)))


def report(merged: Merged, seconds: float, stream, start_arg: Optional[str]) -> None:
    """Print what unittest's TextTestRunner prints at the end of a serial run."""
    for flavour, rows in (("ERROR", merged.errors), ("FAIL", merged.failures)):
        for description, text, _ in rows:
            stream.write(f"{RULE_1}\n{flavour}: {description}\n{RULE_2}\n{text}\n")
    for description, _, _ in merged.unexpected:
        stream.write(f"{RULE_1}\nUNEXPECTED SUCCESS: {description}\n{RULE_2}\n")
    modules = list(dict.fromkeys([row[2] for row in merged.errors + merged.failures if row[2]] + merged.unfinished))
    if modules:
        stream.write("To run a failing module alone, serially:\n")
        stream.writelines(f"  {rerun_command(module, start_arg)}\n" for module in modules)
        stream.write("\n")
    stream.write(f"{RULE_2}\nRan {merged.ran} test{'' if merged.ran == 1 else 's'} in {seconds:.3f}s\n\n")
    infos = []
    if merged.wasSuccessful():
        stream.write("OK")
    else:
        stream.write("FAILED")
        if merged.failures:
            infos.append(f"failures={len(merged.failures)}")
        if merged.errors:
            infos.append(f"errors={len(merged.errors)}")
    if merged.skipped:
        infos.append(f"skipped={len(merged.skipped)}")
    if merged.expected:
        infos.append(f"expected failures={merged.expected}")
    if merged.unexpected:
        infos.append(f"unexpected successes={len(merged.unexpected)}")
    stream.write((" (%s)" % ", ".join(infos) if infos else "") + "\n")
    stream.flush()


if __name__ == "__main__":
    if len(sys.argv) < 5 or sys.argv[1] != "--child":
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    sys.exit(child(sys.argv[2:]))
