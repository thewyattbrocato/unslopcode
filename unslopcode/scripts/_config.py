"""Single source of truth for the project name and every string derived from it.

Change NAME, then run rename.py. Nothing else in the repository may spell the name.
"""

NAME = "unslopcode"

LEDGER_DIR = f".{NAME}"
BLOCK_BEGIN = f"<!-- {NAME}:begin -->"
BLOCK_END = f"<!-- {NAME}:end -->"
COMMIT_TEMPLATE = NAME + "({rule_id}): {summary}"
SCHEMA_FORMAT = f"{NAME}/rules@5"

DEMOTED_SKILL = "demoted-rules"  # the one skill a demote writes, in <skills dir>/<this>/SKILL.md
DEFAULT_SKILLS_DIR = ".claude/skills"
SKILL_MARKER = f"<!-- {NAME}:demoted-rules -->"  # a skill file without it is not one this project wrote
RULE_BEGIN = f"<!-- {NAME}:rule {{id}} begin -->"
RULE_END = f"<!-- {NAME}:rule {{id}} end -->"
LINE_MARKER = f"<!-- {NAME}:line "
