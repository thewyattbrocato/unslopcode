import unittest

from helpers import SKILL
import _config


class DerivedStrings(unittest.TestCase):
    def test_directory_matches_constant(self):
        self.assertEqual(SKILL.name, _config.NAME)

    def test_every_derived_string_is_built_from_the_constant(self):
        self.assertEqual(_config.LEDGER_DIR, "." + _config.NAME)
        self.assertEqual(_config.BLOCK_BEGIN, f"<!-- {_config.NAME}:begin -->")
        self.assertEqual(_config.BLOCK_END, f"<!-- {_config.NAME}:end -->")
        self.assertEqual(_config.SCHEMA_FORMAT, _config.NAME + "/rules@5")
        self.assertEqual(
            _config.COMMIT_TEMPLATE.format(rule_id="R1", summary="fix"), f"{_config.NAME}(R1): fix"
        )


if __name__ == "__main__":
    unittest.main()
