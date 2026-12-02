"""An eslint check runs its own rules even when the repository's config does not enable them.
The shim tests need no tool; the real-tool tests skip when eslint is not on PATH."""
import tempfile
import unittest
from pathlib import Path

from gitrepo import RepoCase
from test_detect import DetectCase
import toolskip
import detect

EMPTY_CATCH_AND_BLOCK = "try { run(); } catch (error) {}\nfunction pick(a) { if (a) {} }\n"
NO_RULES_CONFIG = "module.exports = [{ files: ['**/*.js'], rules: {} }];\n"


class ExplicitRules(DetectCase):
    def run_detect(self, *items):
        root = self.repo({"eslint.config.js": "export default []\n", "src/a.js": "x\n"})
        self.shim("eslint", [])
        detect.detect(root, self.checks(*items))
        (argv,) = self.argv_log("eslint")
        return argv

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_checks_rules_are_passed_to_eslint_at_error_severity(self):
        argv = self.run_detect({"id": "js-throw-001", "method": "eslint", "ref": "no-throw-literal,prefer-promise-reject-errors"})
        pairs = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--rule"]
        self.assertEqual(pairs, ["no-throw-literal: error", "prefer-promise-reject-errors: error"])

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_checks_sharing_a_run_pass_each_rule_once(self):
        argv = self.run_detect({"id": "js-a-001", "method": "eslint", "ref": "no-empty,complexity"},
                               {"id": "js-b-001", "method": "eslint", "ref": "complexity"})
        pairs = [argv[i + 1] for i, arg in enumerate(argv) if arg == "--rule"]
        self.assertEqual(pairs, ["complexity: error", "no-empty: error"])
        self.assertEqual(argv[:4], [".", "--format", "json", "--no-cache"])


class FailureReason(unittest.TestCase):
    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_an_eslint_failure_shows_the_error_not_the_advice_or_a_stack_frame_after_it(self):
        unknown_rule = ["", "Oops! Something went wrong! :(", "", "ESLint: 10.13.0", "",
                        'TypeError: Key "rules": Key "x": Could not find "x" in plugin "@".',
                        "    at throwRuleNotFoundError (/somewhere/config.js:119:16)",
                        "    at async globSearch (/somewhere/eslint-helpers.js:366:20)"]
        missing_plugin = ["Oops! Something went wrong! :(", "", "ESLint: 10.13.0", "",
                          'A configuration object specifies rule "a/b", but could not find plugin "a".', "",
                          "Common causes of this problem include:", "", '1. The "a" plugin is not defined.',
                          '2. The "a" plugin is not defined within the same configuration object.']
        self.assertEqual(detect.error_line(unknown_rule), 'TypeError: Key "rules": Key "x": Could not find "x" in plugin "@".')
        self.assertEqual(detect.error_line(missing_plugin), 'A configuration object specifies rule "a/b", but could not find plugin "a".')

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_other_tools_keep_their_last_line(self):
        self.assertEqual(detect.error_line(["Error: Cannot parse rule", "Kind `x` is invalid."]), "Kind `x` is invalid.")
        self.assertEqual(detect.error_line([]), "no error output")


@toolskip.skip_unless_on_path("eslint")
class RealEslint(RepoCase):
    def checks(self, ref):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        path = Path(scratch.name) / "checks.yaml"
        path.write_text(f'- id: js-a-001\n  severity: medium\n  detection:\n    method: eslint\n    ref: "{ref}"\n')
        return detect.load_checks([str(path)])

    def hits(self, config, ref="no-empty"):
        root = self.repo({"eslint.config.js": config, "src/a.js": EMPTY_CATCH_AND_BLOCK})
        result = detect.detect(root, self.checks(ref))
        self.assertEqual(result["skipped"], [])
        (check,) = result["checks"]
        return check["hits"]

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_the_repo_config_never_mentions_still_reports(self):
        self.assertEqual(self.hits(NO_RULES_CONFIG), 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_the_repo_config_turns_off_still_reports(self):
        self.assertEqual(self.hits("module.exports = [{ files: ['**/*.js'], rules: { 'no-empty': 'off' } }];\n"), 2)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_options_the_repo_sets_for_the_rule_are_kept(self):
        config = "module.exports = [{ files: ['**/*.js'], rules: { 'no-empty': ['warn', { allowEmptyCatch: true }] } }];\n"
        self.assertEqual(self.hits(config), 1)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_the_repo_config_still_decides_which_files_are_linted(self):
        config = "module.exports = [{ ignores: ['src/**'] }, { files: ['**/*.js'], rules: {} }];\n"
        self.assertEqual(self.hits(config), 0)

    # Assisted-by: Claude Code (agent worker), approved by the project owner
    def test_a_rule_eslint_cannot_resolve_skips_the_check_instead_of_reporting_zero(self):
        root = self.repo({"eslint.config.js": NO_RULES_CONFIG, "src/a.js": "x\n"})
        result = detect.detect(root, self.checks("nosuchplugin/nosuchrule"))
        self.assertEqual(result["checks"], [])
        self.assertEqual(result["skipped"][0]["id"], "js-a-001")
        self.assertIn("eslint", result["skipped"][0]["reason"])
        self.assertIn('could not find plugin "nosuchplugin"', result["skipped"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
