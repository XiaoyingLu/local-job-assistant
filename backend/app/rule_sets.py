"""Named sets of drafting prompts and evidence checks.

A job's kind of role decides which set the app uses; the evals choose one by name.
"""
from collections.abc import Callable
from dataclasses import dataclass
from backend.app import sentence_checks, services


@dataclass(frozen=True)
class RuleSet:
    name: str
    tailor_resume: Callable[..., dict]
    validate_draft: Callable[..., dict]
    write_cover_letter: Callable[..., dict]
    expand_cover_letter: Callable[..., dict]
    validate_letter: Callable[..., dict]
    # Whether a word is confirmed for one source fact (Confirmations) or everywhere
    # (accepted terms). The functions above take the matching kind as their last argument.
    confirms_by_fact: bool = False
    # Whether the judge gives the sentences a status after the checks (judge.py).
    judged: bool = False


ORIGINAL = RuleSet(
    name="original",
    tailor_resume=services.tailor_resume,
    validate_draft=services.validate_draft,
    write_cover_letter=services.write_cover_letter,
    expand_cover_letter=services.expand_cover_letter,
    validate_letter=services.validate_letter,
)

# Resume drafts that restate source facts, and checks that flag sentences.
SENTENCE = RuleSet(
    name="sentence",
    tailor_resume=sentence_checks.tailor_resume,
    validate_draft=sentence_checks.validate_draft,
    write_cover_letter=sentence_checks.write_cover_letter,
    expand_cover_letter=sentence_checks.expand_cover_letter,
    validate_letter=sentence_checks.validate_letter,
    confirms_by_fact=True,
    judged=True,
)

RULE_SETS = {rules.name: rules for rules in (ORIGINAL, SENTENCE)}

# The set each kind of role uses.
KIND_RULES = {
    "solutions_engineer": SENTENCE,
    "data_analyst": SENTENCE,
    "software_engineer": ORIGINAL,
    "other": ORIGINAL,
}


def rules_for(kind_of_role: str) -> RuleSet:
    return KIND_RULES[kind_of_role]
