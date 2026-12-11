"""Rules the code states in a comment or a message, checked on every input of a small finite domain.

Where the domain is every string of up to a few characters from an alphabet picked to hold the awkward ones
(signs, underscores, spaces, a newline, digits of other scripts, quotes and escapes), no input of that domain
is left out, so a pass is a proof for that domain and for nothing past it. The oracle of each test is a plain
statement of the rule, written here, not a call of the code under test.
"""
import itertools
import os
import random
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers
import _text
import inventory
import ledger
import miniyaml
import run_suite
import suite_shards

COUNT_ALPHABET = "019+-_ .x\n\u0663\uff13"
STRING_ALPHABET = ['a', 'Z', '0', '-', ' ', ':', '#', '"', '\\', '\n', "'", '\u00e9']


def strings(alphabet, longest):
    for length in range(longest + 1):
        for chars in itertools.product(alphabet, repeat=length):
            yield "".join(chars)


class CountOptions(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_whole_number_takes_exactly_the_ascii_digit_strings_with_an_optional_minus(self):
        checked = 0
        for text in strings(COUNT_ALPHABET, 4):
            wanted = int(text) if re.fullmatch(r"-?[0-9]+", text) else None
            self.assertEqual(_text.whole_number(text), wanted, repr(text))
            checked += 1
        self.assertGreater(checked, 20000)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shard_count_is_taken_exactly_when_it_is_ascii_digits_of_one_or_more(self):
        for text in strings(COUNT_ALPHABET, 3):
            with mock.patch.dict(os.environ, {}):
                os.environ.pop(run_suite.SHARDS_ENV, None)
                got = run_suite.shards_wanted(["--shards", text])
            if re.fullmatch(r"[0-9]+", text) and int(text) >= 1:
                self.assertEqual(got, int(text), repr(text))
            else:
                self.assertIsInstance(got, str, repr(text))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_file_cap_is_taken_exactly_when_it_is_ascii_digits_of_one_or_more(self):
        import argparse
        for text in strings(COUNT_ALPHABET, 3):
            if re.fullmatch(r"[0-9]+", text) and int(text) >= 1:
                self.assertEqual(inventory.positive_int(text), int(text), repr(text))
            else:
                with self.assertRaises(argparse.ArgumentTypeError, msg=repr(text)):
                    inventory.positive_int(text)


class StringsInTheStore(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_short_string_is_a_value_that_comes_back_the_same(self):
        checked = 0
        for text in strings(STRING_ALPHABET, 4):
            for document in ([text], {"a": text}, [{"a": text, "b": 1}]):
                back = miniyaml.loads(miniyaml.dumps(document))
                self.assertEqual(back, document, repr(text))
                self.assertIs(type(back), type(document))
            checked += 1
        self.assertGreater(checked, 20000)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_short_string_is_written_on_one_line(self):
        for text in strings(STRING_ALPHABET, 4):
            written = miniyaml.dumps({"a": text})
            self.assertEqual(written.count("\n"), 1, repr(text))


class Decisions(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_only_a_skipped_decision_with_a_reason_is_a_deviation(self):
        statuses = ["proposed", "accepted", "skipped", "deferred", "retired", "demoted"]
        decisions = [None, {}, {"date": "2026-01-01"}, {"deviation": {"reason": "r"}}, "x", []]
        for status, decision in itertools.product(statuses, decisions):
            wanted = status + (" (deviation)" if status == "skipped" and isinstance(decision, dict) and "deviation" in decision else "")
            self.assertEqual(ledger.outcome(status, decision), wanted, (status, decision))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_history_read_back_counts_each_move_into_a_status_once(self):
        statuses = ["accepted", "skipped", "deferred"]
        tags = ["", " (deviation)"]
        for length in range(0, 5):
            for path in itertools.product(statuses, repeat=length):
                for chosen in itertools.product(tags, repeat=length):
                    summaries, previous, wanted, counted = [], None, {"accepted": 0, "skipped": 0, "deferred": 0, "deviations": 0}, False
                    for status, tag in zip(path, chosen):
                        tag = tag if status == "skipped" else ""
                        summaries.append(f"added as {status}{tag}" if previous is None else f"status {previous[0]}{previous[1]} -> {status}{tag}")
                        if previous is None or previous[0] != status:
                            wanted[status] += 1
                            counted = bool(tag)
                            wanted["deviations"] += 1 if tag else 0
                        elif tag and not counted:
                            wanted["deviations"] += 1
                            counted = True
                        previous = (status, tag)
                    history = [{"date": "2026-01-01", "summary": text} for text in summaries]
                    self.assertEqual(ledger.history_counts(history), wanted, summaries)


class ShardQueue(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_queue_holds_every_module_once_heaviest_first_whatever_the_costs_file_says(self):
        costs_texts = [None, "", "[]", "{}", "{\"a\": 5, \"b\": \"x\"}", "{\"a\": 5, \"zz\": 9}", "null", "{\"a\": NaN}"]
        for seed in range(200):
            rng = random.Random(seed)
            counts = {f"m{number}": rng.randint(1, 30) for number in range(rng.randint(0, 12))}
            counts["a"] = rng.randint(1, 30)
            with tempfile.TemporaryDirectory() as folder:
                text = rng.choice(costs_texts)
                if text is not None:
                    (Path(folder) / suite_shards.COSTS_FILE).write_text(text)
                queue = suite_shards.queue_of(counts, Path(folder))
                weight = suite_shards.weights(counts, Path(folder))
            self.assertEqual(sorted(queue), sorted(counts), f"seed {seed}")
            self.assertEqual(len(queue), len(set(queue)))
            self.assertTrue(all(weight[first] >= weight[second] for first, second in zip(queue, queue[1:])
                                if weight[first] == weight[first] and weight[second] == weight[second]), f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
