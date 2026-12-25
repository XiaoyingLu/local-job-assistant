"""Changes to one sentence of a draft or letter, and to the resume line it restates.

Used for the kinds of role whose drafts are checked by sentence. These functions only write
text: the result is checked again like any edited draft.
"""
import re
from collections.abc import Callable
from backend.app.change_reason import is_reason
from backend.app.matching import canonical
from backend.app.sentence_checks import ORDINARY_VERBS, split_sentences
from backend.app.services import (
    BULLET_MARKS, NEUTRAL_ACTIONS, STRONG_ACTIONS, WEAK_ACTIONS, action_verbs, resume_line_spans,
    resume_lines,
)
from backend.app.short_letters import article
from backend.app.source_facts import (
    SourceFact, employers_named, same_employer, source_facts, split_lead, stated_qualifiers,
)


class Refused(ValueError):
    """A change that cannot be made. The message is for the user."""


class Missing(Refused):
    """The place or source of a change is no longer there."""


# --- Resume lines ---------------------------------------------------------------------

def edit_resume_line(resume_text: str, source: SourceFact, new_text: str) -> str:
    """The resume with another text for one line, which stays a line of its own."""
    new_text = " ".join(new_text.split()).strip(BULLET_MARKS)
    if not new_text:
        raise Refused("Write a text for this resume line")
    # The same text may stand under two employers.
    same = [fact for fact in source_facts(resume_text, [])
            if fact.text.split() == source.text.split()]
    number = next((n for n, fact in enumerate(same)
                   if same_employer(fact.employer, source.employer)), None)
    spans = resume_line_spans(resume_text)
    places = [i for i, (text, _, _) in enumerate(spans) if text.split() == source.text.split()]
    if number is None or number >= len(places):
        raise Missing("This resume line has changed; re-check the draft first")
    place = places[number]
    old, first, last = spans[place]
    if new_text == old:
        return resume_text
    raw = resume_text.splitlines()
    mark = raw[first][:len(raw[first]) - len(raw[first].lstrip(BULLET_MARKS))]
    wanted = [text for text, _, _ in spans]
    wanted[place] = new_text
    # Blank lines keep it apart from a neighbour that it would otherwise be joined to.
    for apart in ([], [""]):
        edited = "\n".join([*raw[:first], *apart, mark + new_text, *apart, *raw[last + 1:]])
        if resume_lines(edited) == wanted:
            return edited
    raise Refused("This text would not stay one line of the resume; reword it")


# --- Wording of a source ----------------------------------------------------------------

LABELS = {"coursework": "As coursework, ", "volunteering": "As a volunteer, ",
          "hobby": "As a hobby, "}
LABEL_START_RE = re.compile(
    r"(?:coursework|course project|volunteer(?:ing| work)?|hobby|hobby project)\s*[:–—-]\s+",
    re.IGNORECASE)
VERB_KEYS = ORDINARY_VERBS | WEAK_ACTIONS | STRONG_ACTIONS | NEUTRAL_ACTIONS
# Past forms that the checks do not read as verbs.
MORE_PAST = frozenset(
    "sat gave told met sent cut chose put read spoke went saw bought paid drew laid stood "
    "came did left lent spent got dealt fed".split())


def starts_with_verb(text: str) -> bool:
    first = re.match(r"[A-Za-z]+(?![\w'’-])", text)
    return bool(first) and (
        first.group() in action_verbs(text) or first.group().lower() in MORE_PAST
        or canonical(first.group()) in VERB_KEYS)


def source_wording(source: SourceFact, first_person: bool) -> str:
    """A sentence in the source's own words. Study, volunteering and hobby work is called
    that, and a letter says "I"."""
    text = " ".join(source.text.split())
    if first_person:
        unlabelled = LABEL_START_RE.sub("", text, count=1)
        if starts_with_verb(unlabelled):
            text = unlabelled
        text = " ".join(f"I {s[0].lower()}{s[1:]}" if starts_with_verb(s) else s
                        for s in split_sentences(text))
    if source.qualifiers and not source.qualifiers & stated_qualifiers(text):
        if not first_person and starts_with_verb(text):
            text = text[0].lower() + text[1:]
        text = LABELS[min(source.qualifiers)] + text
    return text


# --- Passages ------------------------------------------------------------------------------

def span(text: str, number: int) -> tuple[int, int]:
    """Where a sentence of a passage stands in its text."""
    end = 0
    for count, sentence in enumerate(split_sentences(text)):
        start = text.index(sentence, end)
        end = start + len(sentence)
        if count == number:
            return start, end
    raise Missing("This sentence has changed; re-check the draft first")


def sentence_at(text: str, position: int) -> int:
    """The number of the sentence at a position. A changed sentence may have become part of
    the one before it, e.g. when it starts in lower case."""
    count = len(split_sentences(text))
    return max((n for n in range(count) if span(text, n)[0] <= position), default=0)


def closed(text: str) -> str:
    """With a full stop if the text has no end, so that it does not run into what follows."""
    return text if re.search(r"[.!?][\"'”’)\]]*$", text) else f"{text}."


def replaced(text: str, number: int, new: str) -> str:
    """A passage with another text for one sentence, or without it if the text is empty."""
    start, end = span(text, number)
    before, after = text[:start], text[end:]
    if not new:
        return f"{before.rstrip()} {after.lstrip()}".strip()
    return before + (closed(new) if after.strip() else new) + after


def inserted(text: str, number: int, new: str) -> str:
    """A passage with a text added after one sentence."""
    _, end = span(text, number)
    after = text[end:]
    return f"{closed(text[:end])} {closed(new) if after.strip() else new}{after}"


# --- Changes ----------------------------------------------------------------------------------

# The key that marks a changed paragraph, whose number may change when the letter is checked.
CHANGED = "changed"


def passage(output: dict, part: str, index: int) -> tuple[dict, str]:
    """The item that holds a passage's text, and the key it is under."""
    if part == "summary" and "suggested_bullets" in output:
        return output, "summary"
    name, key = {"bullet": ("suggested_bullets", "proposed_bullet"),
                 "paragraph": ("paragraphs", "text")}.get(part, ("", ""))
    items = output.get(name)
    if not isinstance(items, list) or index >= len(items):
        raise Missing("This part of the draft has changed; re-check it first")
    return items[index], key


def replace(output: dict, part: str, index: int, sentence: int | None, new: str) -> int | None:
    """Change one sentence, or the whole passage without a sentence number. Returns the number
    of the sentence now there, or None if the passage is gone."""
    item, key = passage(output, part, index)
    new = new.strip()
    start = 0 if sentence is None else span(item[key], sentence)[0]
    text = new if sentence is None else replaced(item[key], sentence, new)
    if not text and part == "bullet":
        raise Refused("A bullet needs a text. Untick it to leave it out")
    item[key] = text
    if not text and part == "paragraph":
        output["paragraphs"].pop(index)
    return sentence_at(text, start) if text else None


def use_source(output: dict, part: str, index: int, sentence: int | None, source: SourceFact,
               facts: list[SourceFact]) -> int | None:
    """Replace a sentence with the wording of its source. A letter sentence that places its
    work at the source's employer goes on doing so."""
    item, key = passage(output, part, index)
    new = source_wording(source, first_person=part == "paragraph")
    if sentence is not None:
        start, end = span(item[key], sentence)
        lead, _ = split_lead(item[key][start:end], facts)
        if new.startswith("I ") and any(same_employer(name, source.employer)
                                        for name in employers_named(lead, facts)[1]):
            new = lead + new
    if part != "summary":
        cite(item, source.record_id)
    return replace(output, part, index, sentence, new)


def cite(item: dict, record_id: int | None) -> None:
    """Add the record a sentence now restates to those its passage is checked against."""
    if record_id is not None and record_id not in item["evidence_ids"]:
        item["evidence_ids"] = [*item["evidence_ids"], record_id]


def add(output: dict, index: int, sentence: int | None, new: str) -> int:
    """Add the user's own text to a letter: after a sentence, or as a paragraph after this
    one without a sentence number. Marks its paragraph and returns the sentence number."""
    item, _ = passage(output, "paragraph", index)
    new = new.strip()
    if not new:
        raise Refused("Write the sentence to add")
    if sentence is None:
        output["paragraphs"].insert(index + 1, {"text": new, "evidence_ids": [], CHANGED: True})
        return 0
    if is_reason(item):
        raise Refused("Edit your reason itself, or add a new paragraph")
    end = span(item["text"], sentence)[1]
    item["text"] = inserted(item["text"], sentence, new)
    item[CHANGED] = True
    return sentence_at(item["text"], end + 2)  # after a full stop, if one was added, and a space


def under_employer(paragraph: dict, employer: str, facts: list[SourceFact]) -> int | None:
    """The last sentence of a paragraph for which it names this employer (as
    Sources.check_passage reads it), or None."""
    if paragraph.get("part"):  # the opening, the closing or the user's reason
        return None
    current, last = set(), None
    for number, sentence in enumerate(split_sentences(paragraph["text"])):
        current = employers_named(sentence, facts)[1] or current
        if any(same_employer(name, employer) for name in current):
            last = number
    return last


# Words that refer back to a sentence which a moved one leaves behind.
LINK_RE = re.compile(r"(?:There|Here|Then|Also|Additionally|In addition|Moreover|Furthermore|"
                     r"Later|Afterwards),? (?=I\b)")
# First words that are no names, so they can follow "At Litware, ".
PLAIN_START_RE = re.compile(
    r"(?:My|Our|We|The|This|That|These|An?|There|For|In|On|As|To|With|While|When|During|After|"
    r"Before|By|Through|Using|One|Another|Also|Additionally|Later|Then)\b")


def placed(text: str, employer: str, facts: list[SourceFact]) -> str:
    """The first sentence of a paragraph about an employer: named, with the title held there
    if it is clear."""
    text = LINK_RE.sub("", text, count=1)
    if not re.match(r"I\b", text):
        plain = PLAIN_START_RE.match(text)
        return f"At {employer}, {text[0].lower() + text[1:] if plain else text}"
    titles = {fact.title for fact in facts if fact.employer and fact.title
              and same_employer(fact.employer, employer)}
    title = f" as {article(*titles)} {min(titles)}," if len(titles) == 1 else ""
    return f"At {employer},{title} {text}"


def move(output: dict, index: int, sentence: int | None, checked: dict,
         facts: list[SourceFact]) -> int:
    """Move a letter sentence under the employer its source gives: to a paragraph that names
    that employer, or else to a new one after its own. checked is the sentence as the checks
    return it. Marks the paragraph and returns the sentence number there."""
    item, _ = passage(output, "paragraph", index)
    wrong = next((f for f in checked["flags"] if f.get("movable")), None)
    if sentence is None or not wrong:
        raise Refused("Moving this sentence would not fix it; edit it instead")
    employer = wrong["source_employer"]
    lead, text = split_lead(checked["text"], facts)
    item["text"] = replaced(item["text"], sentence, "")
    if lead and sentence < len(split_sentences(item["text"])):
        # The sentences that followed still need their employer.
        start, _ = span(item["text"], sentence)
        if re.match(r"I\b", item["text"][start:]):
            item["text"] = item["text"][:start] + lead + item["text"][start:]
    paragraphs = output["paragraphs"]
    found = [(p, last) for p in paragraphs
             if (last := under_employer(p, employer, facts)) is not None]
    if found:
        target, last = found[0]
        target["text"] = inserted(target["text"], last, text)
        number = last + 1
    else:
        target = {"text": placed(text, employer, facts), "evidence_ids": []}
        paragraphs.insert(index + 1, target)
        number = 0
    cite(target, (checked["source"] or {}).get("record_id"))
    target[CHANGED] = True
    if not item["text"]:
        paragraphs.remove(item)
    return number


def take_changed(letter: dict) -> int | None:
    """The number of the paragraph marked as changed, with the mark removed."""
    return next((n for n, p in enumerate(letter["paragraphs"]) if p.pop(CHANGED, False)), None)
