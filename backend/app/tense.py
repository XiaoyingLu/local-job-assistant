"""Puts a sentence of a draft back in the tense of the source fact it restates.

Asked to, the model still often puts a line about a current job in the past tense ("Booked
deliveries" for "Book deliveries"). That suggests the work has ended, and the judge may flag it.
A sentence is changed only when nothing but the tense of its verbs differs from the fact's: when
in doubt it stays as it is. Sources.keep_tense in sentence_checks.py applies this to a draft.
"""
import re
from backend.app.services import MORE_PAST, SUBJECT_FILLER, looks_like_action, numbers

PAST_FORMS = dict(pair.split("/") for pair in (
    "write/wrote rewrite/rewrote keep/kept run/ran hold/held teach/taught take/took make/made "
    "lead/led build/built rebuild/rebuilt give/gave sell/sold meet/met find/found send/sent "
    "bring/brought speak/spoke drive/drove do/did get/got oversee/oversaw grow/grew buy/bought "
    "pay/paid tell/told draw/drew win/won spend/spent choose/chose begin/began feed/fed "
    "lend/lent sing/sang leave/left see/saw go/went stand/stood lay/laid").split())
WORD_RE = re.compile(r"[A-Za-z]+(?:['’-][A-Za-z]+)*")
# After these the verb is no plain past tense ("have booked"), or the past is meant.
OTHER_FORM_RE = re.compile(
    r"\b(?:have|has|had|was|were|been|being|previously|formerly|once|until|"
    r"last|ago)\b|['’]ve\b",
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


def first_verb(fact: str) -> str:
    """The verb a fact starts with, or "" when it is surely a noun ("Support for 30 users")."""
    start = re.match(r"\W*(?:I |We )?([A-Za-z]+)(?! (?:of|for)\b)\b", fact)
    return start.group(1).lower() if start else ""


def next_word(text: str, end: int) -> str:
    found = WORD_RE.search(text, end)
    return found.group().lower() if found else ""


def follows_subject(before: str) -> bool:
    """Whether a verb after this part of a sentence says what the user did: at the start, or
    after "I" or an opening phrase."""
    before = before.rstrip()
    while (last := re.search(r"[A-Za-z]+$", before)) and last.group().lower() in SUBJECT_FILLER:
        before = before[:last.start()].rstrip()
    return not before or bool(re.search(r"(?:,|\bI)$", before))


def in_fact_tense(sentence: str, fact: str) -> str:
    """The sentence with the present-tense verbs of a fact, or as it is."""
    main_verb = first_verb(fact)
    if not main_verb or OTHER_FORM_RE.search(sentence) or numbers(sentence) - numbers(fact):
        return sentence
    fact_words = {word.lower() for word in WORD_RE.findall(fact)}
    # The fact's other verbs, each with the word after it. That word must be the same in the
    # sentence, since "and repair requests" does not say that the user repaired anything.
    joined_verbs = {(match.group(1).lower(), next_word(fact, match.end()))
                    for match in re.finditer(r"(?:,|\band)\s+([A-Za-z]+)", fact)}
    words = list(WORD_RE.finditer(sentence))
    changes: list[tuple[re.Match, str]] = []  # in the order of the sentence
    for word in words:
        past, after = word.group().lower(), next_word(sentence, word.end())
        if past in fact_words:
            continue
        if not changes:
            if past in past_forms(main_verb):
                if after == "by" or not follows_subject(sentence[:word.start()]):
                    return sentence
                changes.append((word, main_verb))
        elif re.search(r"(?:,|\band)\s+$", sentence[:word.start()]):
            verb = next((verb for verb, following in joined_verbs
                         if past in past_forms(verb) and after == following), None)
            if verb:
                changes.append((word, verb))
    if not changes:
        return sentence
    others = {word.group().lower() for word in words} - fact_words - {
        word.group().lower() for word, _ in changes}
    if any(looks_like_action(word, present=False) or word in MORE_PAST
           or word in PAST_FORMS.values() for word in others):
        return sentence  # it also says something else in the past
    for word, verb in reversed(changes):
        verb = verb.capitalize() if word.group()[0].isupper() else verb
        sentence = sentence[:word.start()] + verb + sentence[word.end():]
    return sentence
