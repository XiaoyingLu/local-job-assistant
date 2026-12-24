"""The user's own reason for changing role, as a paragraph of a letter.

It is the user's statement, not a claim to trace to a source. So it is taken out of a letter
before anything checks the letter or sends it to a model, and put back after the opening.
"""
REASON_PART = "reason"


def is_reason(paragraph) -> bool:
    return isinstance(paragraph, dict) and paragraph.get("part") == REASON_PART


def without_reason(letter: dict) -> tuple[dict, str]:
    """The letter without the reason, and the reason, or "" when it gives none."""
    reasons = [str(p.get("text", "")) for p in letter["paragraphs"] if is_reason(p)]
    others = [p for p in letter["paragraphs"] if not is_reason(p)]
    return {**letter, "paragraphs": others}, "\n".join(reasons)


def with_reason(letter: dict, reason: str) -> dict:
    """A checked letter with the reason, word for word, after its opening paragraph."""
    if not reason.strip():
        return letter
    paragraph = {"text": reason, "evidence_ids": [], "part": REASON_PART, "sentences": [],
                 "validation": {"needs_review": False}}
    first, rest = letter["paragraphs"][:1], letter["paragraphs"][1:]
    return {**letter, "paragraphs": [*first, paragraph, *rest]}
