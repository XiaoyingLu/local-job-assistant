"""The resume lines that a draft does not use, for the user to notice and add.

Information, not a flag. Used for the kinds of role whose drafts are checked by sentence.
"""
import re
from backend.app.confirmations import same_fact
from backend.app.revisions import Missing, source_wording
from backend.app.services import action_verbs, specific_keys
from backend.app.short_letters import usable_facts
from backend.app.source_facts import LIKELY_MATCH, SourceFact, same_employer

# A web address or phone number, in a line above the first section.
CONTACT_RE = re.compile(r"https?://|\bwww\.|\b(?:linkedin|github)\.com\b|\d{3}[ .)-]+\d{3}[ .-]\d{4}\b",
                        re.IGNORECASE)
# The time in a job or degree. A single year may belong to a piece of work.
DATE_RANGE_RE = re.compile(
    r"\b(?:19|20)\d{2}\s*(?:[-–—]|to\b|until\b)\s*(?:[a-z]+\.? )?(?:(?:19|20)\d{2}|present|current|now)\b",
    re.IGNORECASE)


def lines_to_use(resume_text: str, positions: list[dict]) -> list[SourceFact]:
    """The resume lines that describe a piece of work or study."""
    return [fact.source for fact in usable_facts(resume_text, [], [p["company"] for p in positions])
            if not is_long_header(fact.source)]


def is_long_header(line: SourceFact) -> bool:
    """A position or contact line that source_facts takes for a sentence, as it is so long."""
    if action_verbs(line.text):
        return False
    contact = not line.section and not line.title and CONTACT_RE.search(line.text)
    return bool(contact or DATE_RANGE_RE.search(line.text))


def left_out_lines(draft: dict, resume_text: str, positions: list[dict]) -> list[SourceFact]:
    """The lines that no sentence of a checked draft restates."""
    sentences = draft["summary_sentences"] + [
        s for bullet in draft["suggested_bullets"] for s in bullet["sentences"]]
    restated = [SourceFact(s["source"]["text"], s["source"]["employer"])
                for s in sentences if s["source"]]
    keys = [(specific_keys(s["text"]), specific_keys(s["source"]["text"]))
            for s in sentences if s["source"]]
    bullets = {" ".join(b["proposed_bullet"].split()) for b in draft["suggested_bullets"]}

    def used(line: SourceFact) -> bool:
        # A sentence has one source, but may also restate most of what another line adds to
        # that source. A line of common words is no sentence's source, even when a bullet
        # repeats it.
        own = specific_keys(line.text)
        return (any(same_fact(line, source) for source in restated)
                or any(len((own - source) & said) >= max(LIKELY_MATCH, len(own - source) / 2)
                       for said, source in keys)
                or source_wording(line, first_person=False) in bullets)

    return [line for line in lines_to_use(resume_text, positions) if not used(line)]


def add_line(draft: dict, wanted: SourceFact, resume_text: str, positions: list[dict]) -> None:
    """Add a left-out line as the last bullet, placed under its own employer."""
    line = next((line for line in left_out_lines(draft, resume_text, positions)
                 if same_fact(line, wanted)), None)
    if not line:
        raise Missing("This line has changed or is already in the draft; re-check the draft first")
    draft["suggested_bullets"].append({
        "original_context": line.text, "proposed_bullet": source_wording(line, first_person=False),
        "evidence_used": "", "evidence_ids": [],
        "suggested_position_id": position_of(line, positions)})


def position_of(line: SourceFact, positions: list[dict]) -> int | None:
    """The position a line was written under: at its employer, the one with the most similar
    title. "Delta" may be short for "Delta Dental", unless both are saved."""
    if not line.employer:
        return None
    there = [p for p in positions if same_employer(p["company"], line.employer)]
    exact = [p for p in there if p["company"].strip().lower() == line.employer.lower()]
    held = set(line.title.lower().split())

    def similarity(position: dict) -> float:
        title = set(position["title"].lower().split())
        return len(held & title) / len(held | title)

    return max(exact or there, key=similarity, default={"id": None})["id"]
