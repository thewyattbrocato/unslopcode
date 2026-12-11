"""Properties that must hold for every input of a kind, checked on seeded generated inputs.

Each test draws many inputs from a fixed seed range (the stdlib `random.Random`, so a failure prints the seed and
replays) and compares the code with an oracle that is not the code: the input itself for a round trip, the history
for counts, the plain statement of the rule for the shard option. Small domains are enumerated in full, which for
that domain is a proof and not a sample.
"""
from __future__ import annotations

import argparse
import copy
import itertools
import os
import random
import unittest
from unittest import mock

import helpers
import _config
import fixapply
import fixplan
import inventory
import ledger
import miniyaml
import run_suite
import samples

SEEDS = 600


def same(left, right) -> bool:
    """Equal with types, so True is not 1 and the dict key order does not matter."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same(left[key], right[key]) for key in left)
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
    return type(left) is type(right) and left == right


ALPHABET = "abcXYZ09 -_./@:#\"'\\\n\t[]{}!&*?|>%,`~\u00e9\u2028\u0085\u00a0\U0001f600"


def scalar(rng: random.Random):
    pick = rng.random()
    if pick < 0.15:
        return None
    if pick < 0.25:
        return rng.choice([True, False])
    if pick < 0.45:
        return rng.randint(-10 ** rng.randint(0, 20), 10 ** rng.randint(0, 20))
    if pick < 0.5:
        return rng.choice([[], {}])
    return "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 8)))


def key(rng: random.Random) -> str:
    return rng.choice("abcxyzABC") + "".join(rng.choice("abc09_-") for _ in range(rng.randint(0, 4)))


def value(rng: random.Random, depth: int):
    if depth >= 4 or rng.random() < 0.4:
        return scalar(rng)
    if rng.random() < 0.5:
        return {key(rng): value(rng, depth + 1) for _ in range(rng.randint(1, 3))}
    items = []
    for _ in range(rng.randint(1, 3)):
        item = value(rng, depth + 1)
        items.append(scalar(rng) if isinstance(item, list) and item else item)  # the subset has no nested sequences
    return items


def document(rng: random.Random):
    while True:
        found = value(rng, 0)
        if isinstance(found, (dict, list)) and found:
            return found


class MiniYamlRoundTrip(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_loads_of_dumps_is_the_document_and_dumps_is_canonical(self):
        for seed in range(SEEDS * 3):
            doc = document(random.Random(seed))
            text = miniyaml.dumps(doc)
            back = miniyaml.loads(text)
            self.assertTrue(same(back, doc), f"seed {seed}: {doc!r} came back as {back!r}")
            self.assertEqual(miniyaml.dumps(back), text, f"seed {seed}: a second dump differs")
            self.assertTrue(text.endswith("\n") and not text.endswith("\n\n"), f"seed {seed}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_small_document_round_trips(self):
        scalars = [None, True, False, 0, 7, -3, "", "a", "true", "No", "null", "-x", "a b", "a\"b", "\u00e9", "1", "[]", "{}", [], {}]
        keys = ["a", "b-c"]
        documents = [list(items) for size in (1, 2) for items in itertools.product(scalars, repeat=size)]
        documents += [{name: item} for name in keys for item in scalars]
        documents += [{"a": first, "b-c": second} for first in scalars for second in scalars]
        documents += [[{"a": first}, second] for first in scalars for second in scalars]
        documents += [{"a": [first, second]} for first in scalars for second in scalars]
        documents += [{"a": {"b-c": item}} for item in scalars]
        checked = 0
        for doc in documents:
            if not doc:
                continue
            text = miniyaml.dumps(doc)
            self.assertTrue(same(miniyaml.loads(text), doc), f"{doc!r} dumped as {text!r}")
            checked += 1
        self.assertGreater(checked, 1500)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_damaged_text_is_refused_with_a_yaml_error_and_nothing_else(self):
        sources = [miniyaml.dumps(samples.ledger(samples.rule(), samples.skipped_contested())),
                   (helpers.SKILL / "assets" / "catalog" / "python.yaml").read_text(encoding="utf-8")[:3000]]
        junk = ["\t", " ", "#", '"', "\\", "-", ":", "\n", "  ", "- ", "[]", "{}", "\x00", "\u2028", "\u00e9", "9" * 30]
        for seed in range(SEEDS * 3):
            rng = random.Random(seed)
            text = rng.choice(sources)
            for _ in range(rng.randint(1, 4)):
                at = rng.randint(0, len(text))
                text = text[:at] + rng.choice(junk) + text[at:] if rng.random() < 0.5 else text[:at] + text[at + rng.randint(1, 5):]
            try:
                miniyaml.loads(text)
            except miniyaml.YamlError:
                pass


def decisions(rng: random.Random, data: dict, base: dict, steps: int):
    """Yield (the ledger after each of `steps` random decisions, the ledger the step was given, a copy taken before it)."""
    for step in range(steps):
        status = rng.choice(["accepted", "skipped", "deferred", "retired", "proposed"])
        extra = {}
        if status == "skipped" and rng.random() < 0.5:
            extra["deviation"] = "the repository keeps its own convention"
        if status == "deferred":
            extra["revisit_after"] = "2027-01-05"
        passed, given = data, copy.deepcopy(data)
        data = ledger.record(passed, "py-err-001", status, f"2026-12-{min(step + 1, 28):02d}", note=rng.choice([None, "noted"]),
                             rule=base if not data["rules"] else None, **extra)
        yield data, passed, given


class LedgerDecisions(unittest.TestCase):
    base = None

    def setUp(self):
        self.base = samples.rule(status="proposed")
        for name in ("decision", "history", "counts"):
            self.base.pop(name)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_any_run_of_decisions_leaves_a_valid_ledger_whose_counts_are_its_history(self):
        for seed in range(SEEDS):
            rng = random.Random(seed)
            before = samples.ledger()
            for data, _, _ in decisions(rng, before, self.base, rng.randint(1, 10)):
                self.assertEqual(ledger.validate(data), [], f"seed {seed}")
                rule = data["rules"][0]
                self.assertEqual(rule["counts"], ledger.history_counts(rule["history"]), f"seed {seed}")
                self.assertEqual(ledger.parse(ledger.dumps(data)), data, f"seed {seed}: saving and reading changed it")
                before = data

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_record_never_changes_the_ledger_it_was_given(self):
        for seed in range(SEEDS):
            rng = random.Random(seed)
            for _, passed, given in decisions(rng, samples.ledger(), self.base, rng.randint(1, 6)):
                self.assertTrue(same(passed, given), f"seed {seed}: record changed the ledger it was given")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_current_format_migrates_to_itself_with_nothing_to_say(self):
        for seed in range(SEEDS // 3):
            rng = random.Random(seed)
            data = samples.ledger()
            for data, _, _ in decisions(rng, data, self.base, rng.randint(1, 6)):
                pass
            moved, notes = ledger.migrate(copy.deepcopy(data))
            self.assertEqual((moved, notes), (data, []), f"seed {seed}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_damaged_ledger_gets_a_list_of_problems_and_never_a_crash(self):
        rules = samples.ledger(samples.rule(), samples.skipped_contested(), *samples.deferred_and_retired())
        replacements = [None, True, False, 0, -1, 10 ** 30, "", "x", "a\nb", "2026-02-30", [], {}, [1], {"a": 1}, "unverified", ["x"], 1.5]

        def places(found, at=()):
            yield at
            for name, child in (found.items() if isinstance(found, dict) else enumerate(found) if isinstance(found, list) else ()):
                yield from places(child, at + (name,))

        for seed in range(SEEDS):
            rng = random.Random(seed)
            data = copy.deepcopy(rules)
            for _ in range(rng.randint(1, 3)):
                where = rng.choice([at for at in places(data) if at])
                parent = data
                for name in where[:-1]:
                    parent = parent[name]
                if rng.random() < 0.2:
                    del parent[where[-1]]
                else:
                    parent[where[-1]] = rng.choice(replacements)
            self.assertIsInstance(ledger.validate(data), list, f"seed {seed}")


class ShardOption(unittest.TestCase):
    def wanted(self, args, env=None):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(run_suite.SHARDS_ENV, None)
            os.environ.update(env or {})
            return run_suite.shards_wanted(list(args))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_whole_number_of_one_or_more_is_taken_and_anything_else_is_refused(self):
        for text in ["1", "2", "08", "12", "007", "100000"]:
            self.assertEqual(self.wanted(["--shards", text]), int(text))
            self.assertEqual(self.wanted([f"--shards={text}"]), int(text))
            self.assertEqual(self.wanted([], {run_suite.SHARDS_ENV: text}), int(text))
        for text in ["0", "00", "-1", "+1", "1.5", "x", "1_0", " 3", "3\n", "\u0663", "1e2", "0x10", "--shards"]:
            for got in (self.wanted(["--shards", text]), self.wanted([f"--shards={text}"]), self.wanted([], {run_suite.SHARDS_ENV: text})):
                self.assertIsInstance(got, str, f"{text!r} was taken as {got!r}")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_empty_flag_value_is_refused_but_an_empty_variable_means_one_shard(self):
        self.assertIsInstance(self.wanted(["--shards", ""]), str)
        self.assertIsInstance(self.wanted(["--shards="]), str)
        self.assertEqual(self.wanted([], {run_suite.SHARDS_ENV: ""}), 1)
        self.assertEqual(self.wanted([]), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_flag_wins_over_the_variable_and_is_taken_out_of_the_arguments(self):
        for flag, variable in itertools.product(["1", "3", "9"], ["2", "5", ""]):
            args = ["-p", "x", "--shards", flag, "dir"]
            with mock.patch.dict(os.environ, {run_suite.SHARDS_ENV: variable}):
                self.assertEqual(run_suite.shards_wanted(args), int(flag))
            self.assertEqual(args, ["-p", "x", "dir"])


class NumberOptions(unittest.TestCase):
    PARSERS = {"inventory --max-files": inventory.positive_int, "ledger --baseline": ledger.hit_count,
               "fixapply --test-timeout": fixapply.bounded(1, 86400), "fixplan --max-sites": fixplan.cap}

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_count_is_written_with_ascii_digits_and_nothing_else(self):
        for name, parse in self.PARSERS.items():
            for text in ["1", "7", "42", "007", "864"]:
                self.assertEqual(parse(text), int(text), name)
            for text in ["1_0", "+3", " 3", "3 ", "3\n", "\u0663", "\uff13", "1e2", "0x10", "3.0", "", "one"]:
                with self.assertRaises(argparse.ArgumentTypeError, msg=f"{name} took {text!r}"):
                    parse(text)


class FormatName(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_ledger_format_names_the_version_the_code_migrates_to(self):
        self.assertEqual(ledger.CURRENT_VERSION, max(ledger.MIGRATIONS) + 1)
        self.assertEqual(_config.SCHEMA_FORMAT, f"{ledger.FORMAT_PREFIX}@{ledger.CURRENT_VERSION}")
        self.assertEqual(set(ledger.MIGRATIONS), set(range(ledger.CURRENT_VERSION)))


if __name__ == "__main__":
    unittest.main()
