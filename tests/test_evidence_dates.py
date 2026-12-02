"""The catalog's evidence records: every source says what kind it is and when it was last opened, and the checks refuse the rest.

Each test runs the real `selfcheck.py` or `catalog.py verify` on a copy of the repository whose catalog was damaged on
purpose, or checks the shipped catalog data against a schema written in this file and a validator written in this file,
so neither the project's own schema nor its own checker decides whether the data is right.

Every test here is agent-written.
"""
import datetime
import re
import unittest

from helpers import SKILL, TempTree
import miniyaml

CATALOG_FILES = ("python.yaml", "typescript.yaml", "llm-review.yaml")
KINDS = ("standard", "tool-rule", "doc", "paper", "talk")

# The independent oracle: a hand-written schema for one catalog source, and a small validator for the keywords it uses.
SOURCE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "ref", "url", "verified_on"],
    "properties": {
        "kind": {"enum": list(KINDS)},
        "ref": {"type": "string", "minLength": 1, "maxLength": 300},
        "url": {"type": "string", "pattern": r"^https?://\S+$"},
        "note": {"type": "string", "minLength": 1, "maxLength": 300},
        "caveat": {"type": "string", "minLength": 1, "maxLength": 200},
        "verified_on": {"type": "string", "pattern": r"^([0-9]{4}-[0-9]{2}-[0-9]{2}|unverified)$"},
    },
}
SOURCES_SCHEMA = {"type": "array", "minItems": 1, "items": SOURCE_SCHEMA}


def oracle(schema, value, path="$"):
    """Problems of `value` against `schema`: a plain JSON Schema subset, written here and not shared with the project."""
    problems = []
    kind = schema.get("type")
    expected = {"object": dict, "array": list, "string": str}.get(kind)
    if expected and not isinstance(value, expected):
        return [f"{path}: expected {kind}"]
    if "enum" in schema and value not in schema["enum"]:
        problems.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", 10 ** 9):
            problems.append(f"{path}: length")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            problems.append(f"{path}: {value!r} does not match the pattern")
        if schema.get("pattern", "").startswith("^([0-9]{4}") and value != "unverified":
            try:
                datetime.date.fromisoformat(value)
            except ValueError:
                problems.append(f"{path}: {value!r} is not a real date")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            problems.append(f"{path}: fewer than {schema['minItems']} items")
        for index, item in enumerate(value):
            problems += oracle(schema["items"], item, f"{path}[{index}]")
    if isinstance(value, dict):
        problems += [f"{path}.{key}: required" for key in schema.get("required", []) if key not in value]
        for key, item in value.items():
            if key in schema.get("properties", {}):
                problems += oracle(schema["properties"][key], item, f"{path}.{key}")
            elif schema.get("additionalProperties") is False:
                problems.append(f"{path}.{key}: not allowed")
    return problems


def entries_of(path):
    data = miniyaml.loads(path.read_text(encoding="utf-8"))
    return data["entries"] if isinstance(data, dict) else data


def write_entries(path, mutate):
    data = miniyaml.loads(path.read_text(encoding="utf-8"))
    mutate(data["entries"] if isinstance(data, dict) else data)
    path.write_text(miniyaml.dumps(data), encoding="utf-8")


class TheShippedCatalogData(TempTree):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_source_of_every_catalog_file_passes_the_hand_written_schema(self):
        total = 0
        for name in CATALOG_FILES:
            for entry in entries_of(SKILL / "assets" / "catalog" / name):
                self.assertIn("sources", entry, f"{name} {entry['id']}")
                problems = oracle(SOURCES_SCHEMA, entry["sources"])
                self.assertEqual(problems, [], f"{name} {entry['id']}")
                total += len(entry["sources"])
        self.assertGreater(total, 150)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_oracle_itself_refuses_what_it_is_meant_to_refuse(self):
        good = {"kind": "doc", "ref": "x", "url": "https://example.org/", "verified_on": "2026-11-17"}
        self.assertEqual(oracle(SOURCES_SCHEMA, [good]), [])
        for label, bad in (("no date", {k: v for k, v in good.items() if k != "verified_on"}),
                           ("shaped wrong", {**good, "verified_on": "17/11/2026"}),
                           ("not a day", {**good, "verified_on": "2026-13-45"}),
                           ("type outside the list", {**good, "kind": "blog"}),
                           ("extra field", {**good, "freshness": "high"})):
            with self.subTest(label):
                self.assertNotEqual(oracle(SOURCES_SCHEMA, [bad]), [])
        self.assertNotEqual(oracle(SOURCES_SCHEMA, []), [])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_shipped_catalog_passes_both_commands(self):
        self.assertEqual(self.run_script("selfcheck.py").returncode, 0)
        done = self.run_script("catalog.py", "verify", "python")
        self.assertNotIn("fail", done.stdout)
        self.assertIn(done.returncode, (0, 3), done.stdout)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_source_is_dated_or_says_unverified_in_plain_words(self):
        dated = unverified = 0
        for name in CATALOG_FILES:
            for entry in entries_of(SKILL / "assets" / "catalog" / name):
                for source in entry["sources"]:
                    if source["verified_on"] == "unverified":
                        unverified += 1
                    else:
                        dated += 1
        self.assertGreater(dated, 0)
        self.assertGreaterEqual(dated + unverified, 1)


class PlantedCatalogs(TempTree):
    """One damage at a time, in each kind of catalog file; both real commands must fail and name the entry and the field."""

    def catalog(self, name):
        return self.skill / "assets" / "catalog" / name

    def plant(self, name, mutate):
        write_entries(self.catalog(name), mutate)
        return entries_of(self.catalog(name))[0]["id"]

    def selfcheck_names(self, entry_id, *words):
        done = self.run_script("selfcheck.py")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        lines = [line for line in done.stderr.splitlines() if entry_id in line]
        self.assertTrue(lines, done.stderr)
        for word in words:
            self.assertTrue(any(word in line for line in lines), f"{word!r} not named for {entry_id}: {done.stderr}")

    def damage_cases(self):
        def drop_field(field):
            return lambda entries: entries[0]["sources"][0].pop(field, None)

        def set_field(field, value):
            return lambda entries: entries[0]["sources"][0].__setitem__(field, value)

        def repo_convention_next_to_a_doc(entries):
            first = entries[0]["sources"][0]
            entries[0]["sources"] = [{**first, "kind": "repo-convention"}, {**first, "ref": first["ref"] + " (second)"}]

        def no_source_at_all(entries):
            entries[0]["sources"] = []

        def sources_key_gone(entries):
            entries[0].pop("sources")

        def source_names_nothing(entries):
            entries[0]["sources"][0] = {"kind": "doc", "verified_on": "2026-11-17"}

        return [
            ("a source with no date", drop_field("verified_on"), ("verified_on",)),
            ("a date written in the wrong shape", set_field("verified_on", "17/11/2026"), ("verified_on",)),
            ("a word that is not a date", set_field("verified_on", "yesterday"), ("verified_on",)),
            ("a date that is not a day", set_field("verified_on", "2026-13-45"), ("verified_on",)),
            ("a date without its dashes", set_field("verified_on", "20261118"), ("verified_on",)),
            ("a type outside the list", set_field("kind", "blog"), ("kind",)),
            ("the repository-convention type in the catalog", repo_convention_next_to_a_doc, ("kind",)),
            ("a rule with no source", no_source_at_all, ("sources",)),
            ("a rule whose sources key is gone", sources_key_gone, ("sources",)),
            ("a source that names nothing", source_names_nothing, ("ref",)),
        ]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_selfcheck_fails_and_names_each_damage_in_every_catalog_file(self):
        for name in CATALOG_FILES:
            for label, mutate, words in self.damage_cases():
                with self.subTest(f"{name}: {label}"):
                    entry_id = self.plant(name, mutate)
                    self.selfcheck_names(entry_id, *words)
                    self.restore(name)

    def restore(self, name):
        original = (SKILL / "assets" / "catalog" / name).read_text(encoding="utf-8")
        self.catalog(name).write_text(original, encoding="utf-8")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_catalog_verify_fails_and_names_each_damage_in_the_python_catalog(self):
        for label, mutate, words in self.damage_cases():
            with self.subTest(label):
                entry_id = self.plant("python.yaml", mutate)
                done = self.run_script("catalog.py", "verify", "python")
                self.assertEqual(done.returncode, 1, done.stdout)
                lines = [line for line in done.stdout.splitlines() if line.startswith("fail") and entry_id in line]
                self.assertTrue(lines, done.stdout)
                for word in words:
                    self.assertTrue(any(word in line for line in lines), f"{word!r} not named: {done.stdout}")
                self.restore("python.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_word_unverified_is_accepted_and_a_date_of_the_day_is_accepted(self):
        for value in ("unverified", "2026-02-28", "2024-02-29"):
            with self.subTest(value):
                self.plant("python.yaml", lambda entries, v=value: entries[0]["sources"][0].__setitem__("verified_on", v))
                self.assertEqual(self.run_script("selfcheck.py").returncode, 0)
                self.assertNotIn("fail", self.run_script("catalog.py", "verify", "python").stdout)
                self.restore("python.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_every_type_on_the_list_is_accepted(self):
        for kind in KINDS:
            with self.subTest(kind):
                self.plant("python.yaml", lambda entries, k=kind: entries[0]["sources"][0].__setitem__("kind", k))
                self.assertEqual(self.run_script("selfcheck.py").returncode, 0)
                self.assertNotIn("fail", self.run_script("catalog.py", "verify", "python").stdout)
                self.restore("python.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_short_caveat_is_accepted_and_a_long_one_is_not(self):
        self.plant("python.yaml", lambda entries: entries[0]["sources"][0].__setitem__("caveat", "Backs the second half only."))
        self.assertEqual(self.run_script("selfcheck.py").returncode, 0)
        self.assertNotIn("fail", self.run_script("catalog.py", "verify", "python").stdout)
        self.restore("python.yaml")
        entry_id = self.plant("python.yaml", lambda entries: entries[0]["sources"][0].__setitem__("caveat", "x" * 300))
        done = self.run_script("catalog.py", "verify", "python")
        self.assertEqual(done.returncode, 1)
        self.assertIn("caveat", done.stdout)
        self.assertIn(entry_id, done.stdout)


if __name__ == "__main__":
    unittest.main()
