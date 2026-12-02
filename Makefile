SKILL := $(patsubst %/SKILL.md,%,$(wildcard */SKILL.md))
ifneq ($(words $(SKILL)),1)
$(error expected exactly one <skill>/SKILL.md, found: $(SKILL))
endif

export PYTHONDONTWRITEBYTECODE := 1

# `make` with no target runs the default check.
.DEFAULT_GOAL := check

.PHONY: help check check-full mutants validate test selfcheck testing testing-page links site site-check

help:
	@echo "make check       the default check, sized for CI: validator, unit tests, selfcheck, site check."
	@echo "                 Each mutant harness (tests/test_*mutants*.py) runs only its one cheap control."
	@echo "make mutants     the slow part: every planted-edit run of those harnesses, one process at a time."
	@echo "make check-full  make check, then make mutants."
	@echo "make check REQUIRE_TOOLS=1   fail instead of skipping when ruff, ast-grep, eslint, vulture or knip is missing."
	@echo "Also: validate test selfcheck testing testing-page links site site-check (see the comments below)."

# The default check. It does not run the slow mutant runs; `make mutants` does, and `make check-full` runs both.
check: validate test selfcheck site-check

# Everything `check` runs, then every planted-edit run.
check-full: check mutants

# The in-test mutant runs: each harness plants its edits in throwaway copies of the project and shows a test fails for each.
# RUN_MUTANTS=1 is what turns the slow tests on; without it they skip and only the controls run.
mutants:
	RUN_MUTANTS=1 python3 tests/run_suite.py -p 'test_*mutants*.py'

validate:
	python3 $(SKILL)/scripts/validate_skill.py $(SKILL)

test:
	python3 tests/run_suite.py

selfcheck:
	python3 $(SKILL)/scripts/selfcheck.py

# Run every real command, record the results in docs/results/ and regenerate docs/TESTING.md (slow).
testing:
	python3 scripts/record_testing.py

# Regenerate docs/TESTING.md from the recorded results; no command is re-run.
testing-page:
	python3 scripts/gen_testing.py

links:
	python3 scripts/check_links.py README.md docs/REFERENCE.md docs/BRAND.md docs/IDEAS.md docs/TESTING.md site/index.html

# Rebuild site/ from README.md and the brand files. Run it after any README edit; `make check` fails if you forgot.
site:
	python3 scripts/build_site.py

# Fail if site/ is not byte for byte what the build writes. Writes nothing.
site-check:
	python3 scripts/build_site.py --check
