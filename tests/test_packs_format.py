"""What a pack file is, and what the skill does with one that is not: read through `packs.py` as a command.

The oracle is the command's own exit status and output against what the file says by hand, and for every hostile file the
two facts that matter: it is refused with the file named, and nothing it says reaches the result or the disk.
"""
# Assisted-by: Claude Code (agent worker), approved by the project owner
import json
import os
import unittest

from packcli import ORG, OTHER, PACK_FOLDER, PackCase, REASON, pack_text, stderr_of, stdout_of
import _config  # after packcli, which puts the skill's scripts on sys.path


class ReadingAValidPack(PackCase):
    def test_a_required_rule_is_shown_with_the_pack_name_and_the_reason(self):
        self.put_pack(pack_text(rules=[("py-err-003", True, REASON), ("py-err-004", False, "Optional here.")]))
        shown = self.shown()
        self.assertEqual(
            shown["required"],
            [{"id": "py-err-003", "packs": [{"name": ORG, "reason": REASON}], "standing": "pending", "waiver": None}],
        )
        self.assertEqual([(p["name"], p["publisher"]) for p in shown["packs"]], [(ORG, "Acme Platform Team")])
        self.assertEqual(shown["problems"], [])

    def test_the_text_output_says_required_with_the_name_and_the_reason(self):
        self.put_pack(pack_text())
        done = self.run_packs("--date", self.today)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        text = stdout_of(done)
        for word in ("py-err-003", "required", ORG, REASON):
            self.assertIn(word, text)

    def test_a_pack_that_marks_nothing_required_requires_nothing(self):
        self.put_pack(pack_text(rules=[("py-err-004", False, "Optional here.")]))
        self.assertEqual(self.required_ids(), [])

    def test_an_empty_rule_list_is_a_valid_pack(self):
        self.put_pack(pack_text(rules=[]))
        shown = self.shown()
        self.assertEqual((shown["required"], [p["name"] for p in shown["packs"]]), ([], [ORG]))

    def test_an_empty_or_missing_folder_has_no_packs_and_is_not_an_error(self):
        self.assertEqual(self.shown()["packs"], [])
        self.packs.mkdir(parents=True)
        shown = self.shown()
        self.assertEqual((shown["packs"], shown["required"], shown["problems"]), ([], [], []))
        self.assertIn("no org packs found", stdout_of(self.run_packs("--date", self.today)))

    def test_a_pack_with_windows_line_endings_reads_as_it_does_with_unix_ones(self):
        self.put_pack(pack_text(newline="\r\n"))
        self.assertEqual(self.required_ids(), ["py-err-003"])

    def test_only_yaml_files_directly_in_the_folder_are_read_and_the_others_are_reported(self):
        self.put_pack(pack_text(), "a.yaml")
        self.put_pack(pack_text(OTHER, [("py-err-004", True, "Other.")]), "b.yml")
        self.put_pack("not a pack", "notes.txt")
        self.put_pack(pack_text(OTHER, [("py-err-004", True, "Other.")]), "nested.yaml", self.packs / "deeper")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual([e["id"] for e in json.loads(done.stdout)["required"]], ["py-err-003"])
        self.assertIn("b.yml", stdout_of(done) + stderr_of(done))


HOSTILE = [
    ("an unknown key at the top", pack_text() + 'command: "touch /tmp/never"\n', ["command", "unknown"]),
    ("an unknown key in a rule", pack_text().replace("    reason:", '    text: "Do it."\n    reason:'), ["text", "unknown"]),
    ("a path key", pack_text() + 'path: "../../etc/passwd"\n', ["path", "unknown"]),
    ("a url key", pack_text() + 'url: "https://example.invalid/pack"\n', ["url", "unknown"]),
    ("another pack format version", pack_text(version=2), ["pack_version"]),
    ("no name", pack_text().replace('name: "org/backend@1.4.0"\n', ""), ["name"]),
    ("a name without a version", pack_text("org/backend"), ["name"]),
    ("a name with a space", pack_text("org backend@1.0.0"), ["name"]),
    ("no publisher", pack_text().replace('publisher: "Acme Platform Team"\n', ""), ["publisher"]),
    ("a blank publisher", pack_text(publisher="   "), ["publisher"]),
    ("rules that are not a list", "pack_version: 1\nname: org/backend@1.4.0\npublisher: Acme\nrules: nope\n", ["rules"]),
    ("a required that is not a boolean", pack_text().replace("required: true", 'required: "yes"'), ["required"]),
    ("no reason", pack_text().replace('    reason: "' + REASON + '"\n', ""), ["reason"]),
    ("a blank reason", pack_text(rules=[("py-err-003", True, "  ")]), ["reason"]),
    ("a reason that draws nothing", pack_text(rules=[("py-err-003", True, "ㅤㅤ")]), ["reason"]),
    ("a rule id that is not an id", pack_text(rules=[("Py_Err", True, REASON)]), ["id"]),
    ("a comment", "# hello\n" + pack_text(), ["comment"]),
    ("a duplicate key", pack_text() + "name: org/other@1.0.0\n", ["duplicate"]),
    ("a rule named twice with the same value", pack_text(rules=[("py-err-003", True, REASON)] * 2), ["py-err-003", "twice"]),
    ("a rule named twice with conflicting values",
     pack_text(rules=[("py-err-003", True, REASON), ("py-err-003", False, "Not really.")]), ["py-err-003", "twice"]),
    ("a byte order mark", b"\xef\xbb\xbf" + pack_text().encode(), ["byte order mark"]),
    ("a file that is not UTF-8", b"pack_version: 1\nname: org/x@1.0.0\npublisher: \xff\xfe\nrules: []\n", ["UTF-8"]),
    ("a NUL byte", pack_text().encode() + b"\x00", ["NUL"]),
    ("an empty file", b"", ["empty"]),
    ("a file of only blank lines", b"\n\n\n", ["empty"]),
    ("an oversized file", b"x" * 1_000_000, ["large"]),
]


class AHostileFile(PackCase):
    def refused(self, label, body, words):
        self.put_pack(body, "bad.yaml")
        done = self.run_packs("--json", "--date", self.today, timeout=30)
        self.assertEqual(done.returncode, 1, f"{label}: {stdout_of(done)} {stderr_of(done)}")
        message = stderr_of(done)
        self.assertNotIn("Traceback", message, label)
        self.assertIn("bad.yaml", message, label)
        for word in words:
            self.assertIn(word.lower(), message.lower(), label)
        shown = json.loads(done.stdout)
        self.assertEqual(shown["required"], [], f"{label}: a pack that was refused must not require anything")
        self.assertTrue(shown["problems"], label)

    def test_every_malformed_pack_is_refused_with_its_file_named_and_requires_nothing(self):
        for label, body, words in HOSTILE:
            with self.subTest(label):
                self.refused(label, body, words)
                os.remove(self.packs / "bad.yaml")

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_refused_pack_is_not_followed_by_a_line_saying_no_packs_were_found(self):
        self.put_pack(pack_text(publisher="   "), "bad.yaml")
        done = self.run_packs("--date", self.today)
        self.assertEqual(done.returncode, 1)
        self.assertIn("bad.yaml", stderr_of(done))
        self.assertNotIn("no org packs found", stdout_of(done) + stderr_of(done))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_folder_that_holds_a_refused_pack_and_a_good_one_still_lists_the_good_one(self):
        self.put_pack(pack_text(publisher="   "), "bad.yaml")
        self.put_pack(pack_text(OTHER, [("py-err-004", True, "Other.")]), "good.yaml")
        done = self.run_packs("--date", self.today)
        self.assertEqual(done.returncode, 1)
        self.assertIn(f"pack {OTHER} by Acme Platform Team (", stdout_of(done))
        self.assertNotIn("no org packs found", stdout_of(done))

    def test_the_boundary_of_the_size_limit_is_where_the_message_says_it_is(self):
        import _packs
        limit = _packs.PACK_POLICY.max_bytes
        text = pack_text().encode()
        self.put_pack(text + b"\n" * (limit - len(text)), "edge.yaml")
        self.assertEqual(self.required_ids(), ["py-err-003"])
        self.put_pack(text + b"\n" * (limit - len(text) + 1), "edge.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1)
        self.assertIn(str(limit), stderr_of(done))

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_pack_may_name_two_hundred_rules_and_not_two_hundred_and_one(self):
        # 200 is the number references/org-packs.md gives; it is written out here, not read from the code under test.
        def entries(count):
            return [(f"py-gen-{number:03d}", False, "Optional.") for number in range(count)]

        self.put_pack(pack_text(rules=entries(200)), "edge.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.put_pack(pack_text(rules=entries(201)), "edge.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1, stdout_of(done))
        self.assertIn("201 rules, a pack holds at most 200", stderr_of(done))

    def test_a_folder_with_more_packs_than_the_limit_is_refused(self):
        import _packs
        for number in range(_packs.PACK_POLICY.max_files + 1):
            self.put_pack(pack_text(f"org/p{number}@1.0.0", []), f"p{number}.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1)
        self.assertIn(str(_packs.PACK_POLICY.max_files), stderr_of(done))

    def test_a_good_pack_beside_a_bad_one_is_still_listed_but_the_run_fails(self):
        self.put_pack(pack_text(), "good.yaml")
        self.put_pack("pack_version: 9\n", "bad.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1)
        shown = json.loads(done.stdout)
        self.assertEqual([e["id"] for e in shown["required"]], ["py-err-003"])
        self.assertIn("bad.yaml", stderr_of(done))

    def test_two_files_that_carry_the_same_pack_name_are_refused(self):
        self.put_pack(pack_text(), "a.yaml")
        self.put_pack(pack_text(rules=[("py-err-004", True, "Different.")]), "b.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1)
        message = stderr_of(done)
        for word in (ORG, "a.yaml", "b.yaml"):
            self.assertIn(word, message)


class ASymlinkOrASpecialFile(PackCase):
    def outside_pack(self):
        outside = self.scratch / "elsewhere"
        return self.put_pack(pack_text(rules=[("py-err-003", True, "Planted outside the repository.")]), "real.yaml", outside)

    def test_a_symlinked_pack_is_refused_and_what_it_points_to_is_never_read(self):
        target = self.outside_pack()
        self.packs.mkdir(parents=True)
        os.symlink(target, self.packs / "link.yaml")
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1, stdout_of(done))
        self.assertIn("symlink", stderr_of(done))
        self.assertIn("link.yaml", stderr_of(done))
        self.assertEqual(json.loads(done.stdout)["required"], [])
        self.assertNotIn("Planted outside", stdout_of(done))

    def test_a_symlinked_pack_folder_is_refused(self):
        target = self.outside_pack()
        self.packs.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target.parent, self.packs)
        done = self.run_packs("--json", "--date", self.today)
        self.assertEqual(done.returncode, 1, stdout_of(done))
        self.assertIn("symlink", stderr_of(done))
        self.assertEqual(json.loads(done.stdout)["required"], [])

    def test_a_named_pipe_and_a_folder_named_like_a_pack_are_refused_without_hanging(self):
        self.packs.mkdir(parents=True)
        os.mkfifo(self.packs / "pipe.yaml")
        (self.packs / "folder.yaml").mkdir()
        done = self.run_packs("--json", "--date", self.today, timeout=20)
        self.assertEqual(done.returncode, 1, stdout_of(done))
        for word in ("pipe.yaml", "folder.yaml", "not a regular file"):
            self.assertIn(word, stderr_of(done))

    def test_a_file_swapped_for_a_symlink_after_the_folder_was_listed_is_still_refused(self):
        import _packs
        target = self.outside_pack()
        path = self.put_pack(pack_text(), "swap.yaml")
        listed = _packs.list_pack_files(self.packs)
        self.assertEqual([p.name for p in listed], ["swap.yaml"])
        path.unlink()
        os.symlink(target, path)
        with self.assertRaises(_packs.PackError) as raised:
            _packs.read_pack_file(listed[0])
        self.assertIn("symlink", str(raised.exception))

    def test_a_file_that_grows_past_the_limit_after_it_was_measured_is_still_refused(self):
        import _packs
        path = self.put_pack(pack_text(), "grow.yaml")
        path.write_bytes(b"x" * (_packs.PACK_POLICY.max_bytes + 10))
        with self.assertRaises(_packs.PackError) as raised:
            _packs.read_pack_file(path)
        self.assertIn("large", str(raised.exception))


class WhereTheSkillLooks(PackCase):
    def test_the_user_level_folder_is_read_only_when_a_flag_names_it(self):
        self.put_pack(pack_text(OTHER, [("py-err-004", True, "From the user folder.")]), "user.yaml", self.user)
        self.assertEqual(self.required_ids(), [])
        self.assertEqual(self.required_ids("--user-packs", str(self.user)), ["py-err-004"])

    def test_the_ledger_records_nothing_about_where_the_user_folder_was(self):
        self.put_pack(pack_text(OTHER, [("py-err-004", True, "From the user folder.")]), "user.yaml", self.user)
        done = self.run_packs("--user-packs", str(self.user), "--date", self.today)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertFalse(self.ledger_path().exists())

    def test_packs_in_the_working_directory_the_home_directory_and_above_the_repository_are_never_read(self):
        planted = pack_text(rules=[("py-err-003", True, "Planted.")])
        for place in (self.scratch / PACK_FOLDER, self.scratch / "home" / PACK_FOLDER,
                      self.scratch / "home" / ".config" / _config.NAME / "packs", self.scratch / "packs"):
            self.put_pack(planted, "planted.yaml", place)
        env = {"HOME": str(self.scratch / "home"), "XDG_CONFIG_HOME": str(self.scratch / "home" / ".config")}
        done = self.cli("packs.py", "--repo", str(self.root), "--json", "--date", self.today, cwd=self.scratch, env=env)
        self.assertEqual(done.returncode, 0, stderr_of(done))
        self.assertEqual(json.loads(done.stdout)["packs"], [])

    def test_a_folder_inside_the_repository_that_is_not_the_pack_folder_is_not_read(self):
        self.put_pack(pack_text(), "stray.yaml", self.root / "docs")
        self.put_pack(pack_text(), "stray.yaml", self.root / _config.LEDGER_DIR)
        self.assertEqual(self.shown()["packs"], [])


if __name__ == "__main__":
    unittest.main()
