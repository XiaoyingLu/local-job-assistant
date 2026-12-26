"""Keeps a draft in the tense of its source.

Asked to, the model still often puts a line about a current job in the past tense ("Booked
deliveries" for "Book deliveries"). That suggests the work has ended, and the judge may flag it.
So the app puts the source's own verbs back, only where it is clear which fact a sentence
restates and that nothing but the tense differs in its verbs. What the user writes is not changed.
"""
import re
from backend.app.services import SUBJECT_FILLER, looks_like_action

PAST_FORMS = dict(pair.split("/") for pair in (
    "write/wrote rewrite/rewrote keep/kept run/ran hold/held teach/taught take/took make/made "
    "lead/led build/built rebuild/rebuilt give/gave sell/sold meet/met find/found send/sent "
    "bring/brought speak/spoke drive/drove do/did get/got oversee/oversaw grow/grew buy/bought "
    "pay/paid tell/told draw/drew win/won spend/spent choose/chose begin/began feed/fed "
    "lend/lent sing/sang leave/left see/saw go/went stand/stood lay/laid").split())
WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
# After these the verb is no plain past tense ("have booked"), or the past is meant.
OTHER_FORM_RE = re.compile(
    r"\b(?:have|has|had|was|were|been|being|previously|formerly|once|until)\b|['’]ve\b",
    re.IGNORECASE)


def past_forms(verb: str) -> set[str]:
    """What the past tense of a verb may look like."""
    if verb in PAST_FORMS:
        return {PAST_FORMS[verb]}
    forms = {f"{verb}ed", f"{verb}{verb[-1]}ed"}
    if verb.endswith("e"):
        forms = {f"{verb}d"}
    elif re.search(r"[^aeiou]y$", verb):
        forms = {f"{verb[:-1]}ied"}
    return forms


def present_verb(source: str) -> str:
    """The verb a source starts with, or "" when it may be a noun ("Support for 30 users")."""
    start = re.match(r"\W*(?:I |We )?([A-Za-z]+)(?! (?:of|for)\b)\b", source)
    return start.group(1).lower() if start else ""


def next_word(text: str, end: int) -> str:
    found = WORD_RE.search(text, end)
    return found.group().lower() if found else ""


def in_source_tense(sentence: str, source: str) -> str:
    """The sentence with the verbs of a source in the present tense, or as it is when that is
    not clearly the only difference between their verbs."""
    main = present_verb(source)
    if not main or OTHER_FORM_RE.search(sentence):
        return sentence
    known = {word.lower() for word in WORD_RE.findall(source)}
    # The other verbs of the source, each with the word after it. That word must be the same in
    # the sentence, since "and repair requests" does not say that the user repaired anything.
    joined = {(match.group(1).lower(), next_word(source, match.end()))
              for match in re.finditer(r"(?:,|\band)\s+([A-Za-z]+)", source)}
    words = list(WORD_RE.finditer(sentence))
    changed = {}
    for word in words:
        past = word.group().lower()
        if past in known:
            continue
        if past in past_forms(main) and not changed:
            changed[word] = main
        elif changed:
            after = next_word(sentence, word.end())
            changed.update({word: verb for verb, following in joined
                            if past in past_forms(verb) and after == following})
    if not changed:
        return sentence
    # The first verb must be what the user did: at the start, or after "I" or an opening phrase.
    before = sentence[:next(iter(changed)).start()].rstrip()
    while (last := re.search(r"[A-Za-z]+$", before)) and last.group().lower() in SUBJECT_FILLER:
        before = before[:last.start()].rstrip()
    if before and not re.search(r"(?:,|\bI)$", before):
        return sentence
    others = {word.group().lower() for word in words if word not in changed} - known
    if any(looks_like_action(word, present=False) or word in PAST_FORMS.values() for word in others):
        return sentence  # it also says something else in the past
    for word, verb in reversed(changed.items()):
        verb = verb.capitalize() if word.group()[0].isupper() else verb
        sentence = sentence[:word.start()] + verb + sentence[word.end():]
    return sentence
