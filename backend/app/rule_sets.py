"""Named sets of drafting prompts and evidence checks.

A job's kind of role decides which set the app uses; the evals choose one by name.
"""
from collections.abc import Callable
from dataclasses import dataclass
from backend.app import services


@dataclass(frozen=True)
class RuleSet:
    name: str
    tailor_resume: Callable[..., dict]
    validate_draft: Callable[..., dict]
    write_cover_letter: Callable[..., dict]
    expand_cover_letter: Callable[..., dict]
    validate_letter: Callable[..., dict]


ORIGINAL = RuleSet(
    name="original",
    tailor_resume=services.tailor_resume,
    validate_draft=services.validate_draft,
    write_cover_letter=services.write_cover_letter,
    expand_cover_letter=services.expand_cover_letter,
    validate_letter=services.validate_letter,
)

RULE_SETS = {rules.name: rules for rules in (ORIGINAL,)}

# The name of the set each kind of role uses.
KIND_RULES = {
    "solutions_engineer": "original",
    "data_analyst": "original",
    "software_engineer": "original",
    "other": "original",
}


def rules_for(kind_of_role: str) -> RuleSet:
    return RULE_SETS[KIND_RULES[kind_of_role]]
