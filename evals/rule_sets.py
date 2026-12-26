"""Named sets of drafting prompts and evidence checks, for the evals to compare. The app uses
"sentence" for every job; "original" is what it started with.
"""
from collections.abc import Callable
from dataclasses import dataclass
from backend.app import sentence_checks, services, short_letters
from evals import original_prompts


@dataclass(frozen=True)
class RuleSet:
    name: str
    tailor_resume: Callable[..., dict]
    validate_draft: Callable[..., dict]
    write_cover_letter: Callable[..., dict]
    validate_letter: Callable[..., dict]


ORIGINAL = RuleSet(
    name="original",
    tailor_resume=services.tailor_resume,
    validate_draft=services.validate_draft,
    write_cover_letter=original_prompts.write_cover_letter,
    validate_letter=original_prompts.validate_letter,
)

SENTENCE = RuleSet(
    name="sentence",
    tailor_resume=sentence_checks.tailor_resume,
    validate_draft=sentence_checks.validate_draft,
    write_cover_letter=short_letters.write_cover_letter,
    validate_letter=short_letters.validate_letter,
)

RULE_SETS = {rules.name: rules for rules in (ORIGINAL, SENTENCE)}
