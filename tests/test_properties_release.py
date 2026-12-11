"""The release scan's private-path patterns find every home, mounted-volume and tilde-user path, and not the placeholders.

The paths are built here from generated names, and the expected answer comes from how each path was built: a path made
from a real-looking name is a home-path hit, one made from a placeholder name from documentation is not.
"""
import importlib.util
import random
import sys
import unittest

from helpers import ROOT

spec = importlib.util.spec_from_file_location("release_scan_under_test", ROOT / "scripts" / "release_scan.py")
scan = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = scan
spec.loader.exec_module(scan)

PLACEHOLDERS = ["user", "username", "you", "yourname", "name", "example", "me"]
NAME_CHARS = "abcdefghijklmnopqrstuvwxyz0123456789._-"
PATHS = ["/Users/{n}/work", "/home/{n}/.config/x", "C:\\Users\\{n}\\Desktop", "C:/Users/{n}/x", "/Volumes/{n}/data", "/mnt/{n}/data", "see ~{n}/notes"]
LEADS = ["", "at ", "cd ", "\"", "(", "= ", "file:"]


def home_hits(text: str) -> list:
    matcher = scan.Matcher(scan.builtin_patterns(), scan.Allow([]))
    return [pattern.name for pattern, _, _ in matcher.in_text(text) if pattern.category == "home-path"]


def name(rng: random.Random) -> str:
    return rng.choice("abcdefghijklmnopqrstuvwxyz") + "".join(rng.choice(NAME_CHARS) for _ in range(rng.randint(2, 10)))


class PrivatePaths(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_made_from_a_real_looking_name_is_a_home_path_hit(self):
        for seed in range(400):
            rng = random.Random(seed)
            who = name(rng)
            if any(who == word or who.startswith(word) and who[len(word)] not in "abcdefghijklmnopqrstuvwxyz0123456789._-" for word in PLACEHOLDERS):
                continue
            for template in PATHS:
                text = rng.choice(LEADS) + template.format(n=who)
                self.assertTrue(home_hits(text), f"seed {seed}: {text!r} was not found")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_path_made_from_a_placeholder_name_is_not_a_hit(self):
        for who in PLACEHOLDERS:
            for template in PATHS:
                text = template.format(n=who)
                self.assertEqual(home_hits(text), [], text)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_text_with_no_path_in_it_is_not_a_hit(self):
        for text in ["mount the volume", "the user home page", "a ~ b", "x = a ~ b / c", "100% /s", "url: https://x.dev/Users", "mnt/data", "Volumes/x"]:
            self.assertEqual(home_hits(text), [], text)


if __name__ == "__main__":
    unittest.main()
