"""Rules for unsupported claims made of words that the sources do use. The word checks in services.py cannot see these. Each rule returns the
words to flag; sentence_checks.py makes the flags."""
import re
from typing import NamedTuple
from backend.app.matching import canonical, key_set
from backend.app.services import (
    NEUTRAL_ACTIONS, action_key, action_verbs, resume_lines, source_actions,
    numbers, specific_keys, terms,
)
from backend.app.source_facts import CLEAR_MATCH, LIKELY_MATCH

# "good at running stock counts" for a source that says "ran two stock counts".
SKILL_CLAIM_RE = re.compile(
    r"\b(?:good|great|strong|excellent|skilled|skillful|talented|gifted|competent|capable|effective|"
    r"fluent|versed) (?:at|in|with|of)\b(?!-)", re.IGNORECASE)


def skill_claims(sentence: str, sources: str) -> list[str]:
    """Phrases that claim a general skill and that no source uses."""
    said = {phrase.lower() for phrase in SKILL_CLAIM_RE.findall(sources)}
    return [p.lower() for p in SKILL_CLAIM_RE.findall(sentence) if p.lower() not in said]


# --- Results --------------------------------------------------------------------------

def action_keys(words: str) -> frozenset[str]:
    return frozenset(action_key(word) for word in words.split())


# Verbs that say something changed.
CHANGES = action_keys("improve increase reduce accelerate streamline optimize eliminate double")
CHANGE_RE = re.compile(r"\b[a-z]+(?:ed|ing)\b(?![- ]edge)|\bcut\b|\bgrew\b", re.IGNORECASE)
FROM_TO_RE = re.compile(r"\bfrom \W?\d[^;]*? to \W?\d[\d.,]*", re.IGNORECASE)
# Links that present what follows as a result.
RESULT_RE = re.compile(
    r"\b(?:result(?:ing|ed)? in|(?:leading|led) to)\b", re.IGNORECASE)
# How a source says that one thing followed from another.
STATED_RESULT_RE = re.compile(
    r"\b(?:result\w*|led|leading|leads|so that|because|therefore|caus\w+|by \w+ing)\b",
    re.IGNORECASE)
# Someone asked for or planned something, which does not say that it happened.
REQUEST_RE = re.compile(
    r"\b(?:ask(?:s|ed|ing)?|request\w*|question\w*|[ei]nquir\w+|want(?:s|ed)?|suggest\w*|"
    r"propos\w+|recommend\w*|"
    r"hop(?:ed|ing)|consider(?:ed|ing))\b", re.IGNORECASE)


def change_verbs(text: str) -> dict[str, str]:
    """The verbs of change in a text, by their key."""
    found = {action_key(word): word.lower() for word in CHANGE_RE.findall(text)}
    return {key: word for key, word in found.items() if key in CHANGES}


def changed_things(text: str, verbs: frozenset[str] = CHANGES) -> dict[str, list[set[str]]]:
    """What each of these verbs in a text is about, by the verb's key: the specific words of each thing named
    between it and the next comma, "by" or other verb, as in "improving speed and uptime"."""
    things: dict[str, list[set[str]]] = {}
    for found in CHANGE_RE.finditer(text):
        key = action_key(found.group())
        if key in verbs:
            named = re.split(r"[,;.](?!\d)|\bby\b|\band (?=[a-z]+(?:ed|ing)\b)", text[found.end():])[0]
            things.setdefault(key, []).extend(
                specific_keys(thing) - {key} for thing in re.split(r"\band\b", named))
    return things


def added_results(sentence: str, sources: list[str], others: list[str] = ()) -> list[str]:
    """Words that claim a result which none of the sources of a sentence states, though they
    may share all its other words. others are the remaining sources: a sentence that sums up
    several pieces of work may take a result from one it shares little else with."""
    if not sources:
        return []
    stated = set().union(*map(change_verbs, sources))
    about = changed_things(sentence)
    elsewhere = [changed_things(source) for source in others]

    def stated_elsewhere(key: str) -> bool:
        known = set().union(*(thing for things in elsewhere for thing in things.get(key, [])))
        return key in about and all(thing & known for thing in about[key])

    found = [word for key, word in change_verbs(sentence).items()
             if key not in stated and not stated_elsewhere(key)]
    # "Cut reprints from 40 to 5" where the source says that they "fell from 40 to 5".
    if any(len(numbers(m.group()) & numbers(source)) == 2
           for m in FROM_TO_RE.finditer(sentence) for source in sources):
        found = []
    result = RESULT_RE.search(sentence)
    if result and not any(states_result(source, sentence) for source in sources):
        found.append(result.group().lower())
    return found


def states_result(source: str, sentence: str) -> bool:
    if REQUEST_RE.search(source) and not REQUEST_RE.search(sentence):
        return False
    return bool(change_verbs(source) or STATED_RESULT_RE.search(source))


# --- Facts joined as one ----------------------------------------------------------------

# Where a sentence ties a second activity to the first: "by adding ...", "which cut ...",
# "the faults I logged". Facts merely listed, as in "and I logged ...", are not tied.
TIE_RE = re.compile(
    r"\b(?:by|through) (?=[a-z]+ing\b)|, (?:thereby )?(?=(?:cutting|reducing|increasing|improving)\b)|"
    r"\bwhich (?=[a-z]+ed\b|cut\b)|"
    r"(?<![,;])(?<!\band)(?<!\bbut)\s(?=I [a-z]+ed\b)")


def tied_facts(sentence: str, facts: list[str]) -> list[str]:
    """The verb of a part that is tied to the rest of its sentence but restates other work."""
    tie = TIE_RE.search(sentence)
    if not tie:
        return []
    keys = [specific_keys(fact) for fact in facts]

    def restated(part: str) -> tuple[int, list[set[str]]]:
        wanted = specific_keys(part)
        most = max((len(wanted & k) for k in keys), default=0)
        return most, [k for k in keys if len(wanted & k) == most]

    # In "leaflets on the faults I logged" the faults belong to the second part.
    start = tie.start()
    if sentence[tie.end():].startswith("I "):
        start = max((m.start() for m in re.finditer(
            r"\b(?:on|about|for|from|of|with)\b", sentence[:start])), default=start)
    clause = max((m.end() for m in re.finditer(r"[,;] and\b|;", sentence[:start])), default=0)
    first, second = sentence[clause:start], sentence[start:]
    shared_first, facts_first = restated(first)
    shared_second, facts_second = restated(second)
    if shared_first < LIKELY_MATCH or shared_second < CLEAR_MATCH:
        return []
    wanted = specific_keys(second)
    if any(len(wanted & k) >= LIKELY_MATCH for k in facts_first):
        return []
    # Two sources may describe the same work.
    if any(len(a & b) >= CLEAR_MATCH for a in facts_first for b in facts_second):
        return []
    words = sentence[tie.end():].removeprefix("I ").split()
    return [words[0].lower()]


# --- Verbs for more than the user did -----------------------------------------------------

# Verbs that finish a piece of work: "fixed" for a source that says "logged".
FINISHES = action_keys("fix mend resolve solve repair correct eliminate")
# Another person as the subject of a verb: "An events manager planned the evening."
OTHERS_RE = re.compile(
    r"(?<!with )(?<!for )(?<!to )\b(?:an?|the|our|my|another) (?:[\w-]+ ){0,3}?"
    r"(?:manager|lead|leader|director|supervisor|colleague|coworker|developer|"
    r"engineer|analyst|designer|coordinator|consultant|teacher|team|vendor|supplier|contractor|agency) "
    r"([a-z]+ed|led|ran|wrote|built|made|drew|chose|set)\b",
    re.IGNORECASE)


def raised_verbs(sentence: str, sources: list[str]) -> list[str]:
    """Verbs for a part of the work that the sources of a sentence do not give to the user."""
    if not sources:
        return []
    own, others = set(), set()
    about = changed_things(sentence, FINISHES)
    for source in sources:
        others |= {action_key(verb) for verb in OTHERS_RE.findall(source)}
        own |= source_actions(OTHERS_RE.sub(" ", source))
        first = re.match(r"\W*([A-Za-z]+)", source)  # "Fix broken scanners"
        if first:
            own.add(action_key(first.group(1)))
        # "..., eliminating resource contention" supports that alone, not "eliminated the queue".
        for passing in re.finditer(r", (?=[a-z]+ing\b)", source):
            for key, things in changed_things(source[passing.end():], FINISHES).items():
                if all(thing & known for thing in about.get(key, []) for known in things):
                    own.add(key)
    found = []
    for verb in action_verbs(OTHERS_RE.sub(" ", sentence)):
        key = action_key(verb)
        if key not in own and canonical(verb) not in NEUTRAL_ACTIONS and (
                key in others or key in FINISHES):
            found.append(verb.lower())
    return found


# --- Total years ------------------------------------------------------------------------

NUMBER_WORDS = {word: str(i) for i, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}
YEARS_RE = re.compile(rf"\b(\d+|{'|'.join(NUMBER_WORDS)})\+? years?\b", re.IGNORECASE)
# Where a sentence turns from the work of those years to something else.
YEARS_END_RE = re.compile(
    r"[;.](?=\s|$)|, and I\b(?! (?:also )?have\b)|,? \b(?:after|following|before|since|previously|formerly|where|who|having)\b|"
    r", (?:with|skilled|proficient|adept|known|including|[a-z]+ed (?:by|with))\b", re.IGNORECASE)
YEARS_FILLER = frozenset(canonical(w) for w in (
    "experience experienced background professional hands-on career total combined overall "
    "relevant practical industry role roles field job jobs as at".split()))


class Years(NamedTuple):
    """A total of years, as a text states it."""
    number: str
    phrase: str  # "6 years"
    before: str
    scope: str  # the work it is given for, up to "after ..." or the like


def years_stated(text: str) -> Years | None:
    found = YEARS_RE.search(text)
    if not found:
        return None
    end = YEARS_END_RE.search(text, found.end())
    number = found.group(1).lower()
    return Years(NUMBER_WORDS.get(number, number), found.group().lower(), text[:found.start()],
                 text[found.end():end.start() if end else None])


def widened_years(sentence: str, resume_text: str, employers: set[str]) -> list[str]:
    """The years in a sentence when it applies them to work that the resume line giving the
    same years does not mention with them. Naming an employer adds no kind of work."""
    said = years_stated(sentence)
    if not said:
        return []
    totals = [t for t in map(years_stated, resume_lines(resume_text))
              if t and t.number == said.number]
    if not totals:
        return []  # a number that no source has is flagged as such
    given = " ".join([f"{t.before} {t.scope}" for t in totals] + sorted(employers))
    extra = {key for key in specific_keys(said.scope) if not key.isdigit()}
    return [said.phrase] if extra - key_set(given, terms(given)) - YEARS_FILLER else []


# --- Plain rewordings -------------------------------------------------------------------

# Words for telling or asking someone something, which claim the same activity.
SAME_ACT = [frozenset(canonical(w) for w in group.split()) for group in (
    "told tell telling informed communicated communicating",
    "asked asking request requested question questions")]


def plain_rewording(word: str, source: str) -> bool:
    """Whether the source of a sentence says the same with another word for telling or asking."""
    key = canonical(word)
    return any(key in group and group & key_set(source, terms(source)) for group in SAME_ACT)
