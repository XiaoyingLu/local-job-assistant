"""Evidence checks by sentence.

Every sentence of a bullet, summary or letter paragraph gets its closest source fact
and its own flags. The checks are those in services.py, without a few words that claim
nothing and with a list of inflating words, plus rules for errors that no word shows: a dropped
qualifier, a wrong employer and those in claim_rules.py. The backend decides whether a flag can be confirmed.
What the model wrote is first put back in the tense of its sources (keep_tense).
"""
import re
from collections.abc import Iterator
from backend.app import claim_rules, services
from backend.app.confirmations import Confirmations
from backend.app.matching import SCOPE_KEYS, canonical
from backend.app.services import (
    FLAG_KINDS, LETTER_KEYS, NEUTRAL_ACTIONS, OUTCOME_RE, STRONG_ACTIONS,
    WEAK_ACTIONS, action_key, action_verbs, all_source_text, check_claim,
    checked_letter_text, evidence_source_text, own_sources, source_actions, specific_keys, terms,
)
from backend.app.source_facts import (
    CLEAR_MATCH, LIKELY_MATCH, SourceFact, clear_matches, closest_fact, employers_at, employers_named,
    same_employer, same_project, source_facts, split_lead, stated_qualifiers, unsaid_labels,
)
from backend.app.tense import in_fact_tense

# --- Sentences ---------------------------------------------------------------------

BOUNDARY_RE = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]*[A-Z0-9])|\s*\n\s*")
ABBREVIATION_RE = re.compile(
    r"(?:\b(?:e\.g|i\.e|vs|approx|no|inc|ltd|co|corp|dr|mr|ms|mrs|prof|sr|jr|st|dept)"
    r"|\b[A-Za-z]\.[A-Za-z])\.$", re.IGNORECASE)


def split_sentences(text: str) -> list[str]:
    parts, start = [], 0
    for match in BOUNDARY_RE.finditer(text):
        if "\n" not in match.group() and ABBREVIATION_RE.search(text[:match.start()]):
            continue
        parts.append(text[start:match.end()].strip())
        start = match.end()
    parts.append(text[start:].strip())
    return [part for part in parts if part]


# --- Words -------------------------------------------------------------------------

# Words that claim nothing. Removed before checking, so they can neither be flagged
# nor help to match a sentence with a source.
NO_CLAIM_RE = re.compile(r"(?<![\w-])(?:at|also|where|such)(?![\w-])", re.IGNORECASE)

# "am" where it is not the verb: a time of day ("10 am") or a title ("the AM"). The verb is
# not in NO_CLAIM_RE, since without it "I am trained in" would read as "I trained in".
OTHER_AM_RE = re.compile(r"\d\s*(?i:am)\b|\bAM\b")

# Inflating words, one family per line: a source that says "proficient" supports
# "proficiency". Matched as written, since other forms may praise nothing: the heading
# "SKILLS" does not support "skilled".
INFLATING_FAMILIES = {
    word: group.split()[0]
    for group in (
        "adept adeptly", "complex complexity complexities", "proven", "expert expertly expert-level",
        "expertise", "proficient proficiency proficiently", "robust robustly robustness",
        "sophisticated", "seasoned", "seamless seamlessly", "cutting-edge",
        "state-of-the-art", "world-class", "best-in-class", "exceptional exceptionally",
        "outstanding", "extensive extensively", "comprehensive comprehensively", "advanced",
        "skilled", "mastery", "in-depth", "detailed", "innovative", "mission-critical",
        "enterprise-grade", "production-grade", "high-impact",
    )
    for word in group.split()
}
# "cutting edge" is "cutting-edge".
INFLATING_PHRASE_RE = re.compile(
    r"\b(?:" + "|".join(key.replace("-", "[- ]") for key in INFLATING_FAMILIES if "-" in key)
    + r")\b", re.IGNORECASE)


def inflating_words(text: str) -> dict[str, str]:
    """The inflating words of a text, each with its family."""
    words = sorted(terms(text)) + [m.lower() for m in INFLATING_PHRASE_RE.findall(text)]
    families = {w: INFLATING_FAMILIES.get(w.replace(" ", "-")) for w in words}
    return {word: family for word, family in families.items() if family}


def past_tense(verb: str) -> str:
    if verb.endswith("e"):
        return verb + "d"
    return verb[:-1] + "ied" if verb.endswith("fy") or verb.endswith("ry") else verb + "ed"


# Verbs for an ordinary activity: rewording with one may suggest a different kind of
# work, but not a bigger part in it. Only these can be confirmed, so when in doubt a
# word stays off the list. canonical() may give the two forms of a verb different keys.
ORDINARY_VERBS = frozenset(canonical(form) for w in (
    "analyze analyse present explain document demonstrate summarize investigate test check "
    "validate verify compare calculate measure track monitor report research collect gather "
    "clean prepare compile organize record query debug troubleshoot diagnose install "
    "configure integrate update edit draft write visualize chart plot interview answer "
    "respond discuss communicate share show describe identify examine evaluate assess "
    "resolve fix migrate convert extract load connect deploy translate map survey schedule "
    "conduct perform refactor interpret inspect".split()) for form in (w, past_tense(w))
) - STRONG_ACTIONS - SCOPE_KEYS
# Those whose base form is often a noun: "contributed to research" has no verb "research".
NOUN_FORMS = frozenset(
    "document test check report research record query draft chart plot interview answer "
    "share show map survey schedule load track measure monitor update fix".split())
IRREGULAR_VERBS = frozenset("wrote written shown".split())

BEFORE_PAST = frozenset(
    "i we and but then who which that have has had i've we've was were".split())
BEFORE_ING = frozenset("by while when before after".split())
BEFORE_BASE = frozenset("i we to can".split())


def used_as_verb(key: str, sentence: str) -> bool:
    """Whether every use of a word in a sentence is clearly a verb: "analyzed orders",
    but not "A/B testing" or "documented requirements"."""
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9+#.'/-]*|,", sentence.replace("’", "'"))
    actions = {verb.lower() for verb in action_verbs(sentence)}
    found = False
    for i, token in enumerate(tokens):
        word = token.lower().rstrip(".'-/")
        if canonical(word) != key:
            continue
        found = True
        j = i - 1
        while j >= 0 and tokens[j].lower().endswith("ly"):  # "I carefully analyzed"
            j -= 1
        before = tokens[j].lower() if j >= 0 else ""
        if word.endswith("ed") or word in IRREGULAR_VERBS:
            verb = j < 0 or before == "," or before in BEFORE_PAST or word in actions
        elif word.endswith("ing"):
            verb = before in BEFORE_ING
        else:
            verb = before in BEFORE_BASE and not (before == "to" and word in NOUN_FORMS)
        if not verb:
            return False
    return found


# --- Flags -------------------------------------------------------------------------

# A minor part that is not worded with one of WEAK_ACTIONS.
MINOR_PART_RE = re.compile(
    r"\b(?:(?:took|taken|take|taking|played a) part|involved (?:in|with)|involvement in|"
    r"(?:part|member) of (?:a|the)\b[\w ]{0,30}\bteam)\b", re.IGNORECASE)
# "2021 - Present" says nothing about presenting.
PRESENT_DATE_RE = re.compile(r"((?:[-–—]|\bto|\buntil)\s*)present\b", re.IGNORECASE)


def source_verbs(text: str) -> set[str]:
    """Verbs of a source, including the first word of a line in the present tense
    ("Assist with ..."), which source_actions does not read as a verb."""
    first = re.match(r"\W*(?:I |We )?([A-Za-z]+)", text)
    keys = {canonical(key) for key in source_actions(text)}
    known = ORDINARY_VERBS | WEAK_ACTIONS | STRONG_ACTIONS | NEUTRAL_ACTIONS
    if first and canonical(first.group(1)) in known:
        keys.add(canonical(first.group(1)))
    return keys


def describes_minor_part(text: str) -> bool:
    return bool(source_verbs(text) & WEAK_ACTIONS or MINOR_PART_RE.search(text))


def flag(kind: str, word: str, check: str, confirmable: bool = False) -> dict:
    """check is the check in services.py, or the rule here, that raised the flag."""
    return {"kind": kind, "word": word, "confirmable": confirmable, "check": check}


def word_flag(word: str, check: str, sentence: str, outcome_keys: set[str],
              source: SourceFact | None, minor_part: bool) -> dict:
    key = canonical(word)
    if check == "unsupported_numbers" or word[:1].isdigit():
        return flag("changed_number", word, check)
    if word.lower() in INFLATING_FAMILIES:
        return flag("inflating_word", word, check)
    if key in STRONG_ACTIONS or key in SCOPE_KEYS or check == "unsupported_actions":
        return flag("scope_verb", word, check)
    if check == "unsupported_outcomes" or key in outcome_keys:
        return flag("added_outcome", word, check)
    if key in ORDINARY_VERBS and used_as_verb(key, sentence):
        if minor_part:
            return flag("scope_verb", word, check)
        # A confirmation is for one source fact, so there must be an activity to reword.
        if source and source_verbs(source.text):
            return flag("borderline_rewording", word, check, confirmable=True)
    return flag("other_source" if check == "mixed_source_terms" else "unsupported_term",
                word, check)


# Checks of a whole sentence, which no word check covers and no confirmation clears.
RULE_KINDS = ("dropped_qualifier", "wrong_employer", "widened_years")


def dropped_qualifier(sentence: str, matches: list[SourceFact],
                      labelled: list[SourceFact] = ()) -> list[dict]:
    """A flag when a sentence restates study, volunteering or a hobby without saying so.
    The word is the missing qualifier. labelled are facts for which its paragraph has already
    said so, which holds for the rest of the same project."""
    said = stated_qualifiers(sentence)
    if not matches or any(
            not fact.qualifiers or fact.qualifiers & said
            or any(same_project(fact, earlier) for earlier in labelled) for fact in matches):
        return []
    return [flag("dropped_qualifier", min(matches[0].qualifiers), "dropped_qualifier")]


def wrong_employer(sentence: str, matches: list[SourceFact], named: set[str]) -> list[dict]:
    """A flag when the work a sentence restates does not belong to the employer
    named for it (see check_sentence). The word is the employer named, source_employer the right one."""
    if not matches or not named or stated_qualifiers(sentence):
        return []
    if any(not fact.employer or same_employer(fact.employer, name)
           for fact in matches for name in named):
        return []
    # Without the short form of a name that is given in full.
    names = sorted(n for n in named if not any(m.startswith(f"{n} ") for m in named))
    return [{**flag("wrong_employer", ", ".join(names), "wrong_employer"),
             "source_employer": matches[0].employer}]


# Where a letter paragraph turns to paid work without naming an employer.
PAID_RE = re.compile(
    r"\b(?:at work|professionally|paid|paying|employed|clients?|(?:my|day|full-time) job)\b",
    re.IGNORECASE)


class Sources:
    """The sources and posting that the sentences of one draft are checked against."""

    def __init__(self, job_description: str, resume_text: str, evidence: list[dict],
                 confirmed: Confirmations | None):
        self.job_description = job_description
        self.resume_text = PRESENT_DATE_RE.sub(r"\1", resume_text)
        self.by_id = {item["id"]: item for item in evidence}
        self.confirmed = confirmed or Confirmations()
        self.facts = source_facts(resume_text, evidence)
        # What the source of a sentence is chosen from. A draft may be given only some records.
        self.all_facts = source_facts(resume_text, evidence + [
            item for item in self.confirmed.records if item["id"] not in self.by_id])
        self.all_text = all_source_text(resume_text, self.by_id)
        self.inflating = set(inflating_words(self.all_text).values())

    def claim_flags(self, claim: str) -> Iterator[dict]:
        """The flags of the rules in claim_rules.py."""
        wanted = specific_keys(claim)
        facts = [fact.text for fact in self.facts if not fact.is_header]
        near = [text for text in facts if len(wanted & specific_keys(text)) >= LIKELY_MATCH]
        for words, kind, check in (
                (claim_rules.skill_claims(claim, self.all_text), "inflating_word",
                 "unsupported_job_terms"),
                (claim_rules.raised_verbs(claim, near), "scope_verb", "unsupported_actions"),
                (claim_rules.tied_facts(claim, facts), "other_source", "mixed_source_terms"),
                (claim_rules.added_results(claim, near, facts), "added_outcome", "unsupported_outcomes"),
                (claim_rules.widened_years(
                    claim, self.resume_text, {fact.employer for fact in self.facts}),
                 "widened_years", "widened_years")):
            yield from (flag(kind, word, check) for word in words)

    def check_sentence(self, text: str, claim: str, cited_ids: list[int],
                       named: set[str] = frozenset(), labelled: list[SourceFact] = (),
                       **options) -> dict:
        """The source fact and flags of one sentence. claim is the part of it that says
        something about the user, named the employers that the letter paragraph last named, or
        that a resume sentence says the work was done at. labelled is as in dropped_qualifier."""
        whole_claim, claim = claim, NO_CLAIM_RE.sub(" ", claim)
        source = closest_fact(claim, self.all_facts, cited_ids)
        found = check_claim(claim, cited_ids, self.job_description, self.resume_text,
                            self.by_id, **options)
        cited_texts = [evidence_source_text(self.by_id[i]) for i in cited_ids if i in self.by_id]
        own_texts = own_sources(claim, cited_texts, self.resume_text)
        if source:
            own_texts.append(source.text)
        minor_part = any(describes_minor_part(t) for t in own_texts)
        outcome_keys = {canonical(w) for m in OUTCOME_RE.finditer(claim)
                        for w in terms(m.group())}
        # check_claim may take the job's heading for the source of "At Fabrikam, as an
        # Analyst, I trained ...", since those words are in it.
        stated = source_actions(source.text) if source and not source.is_header else set()
        found["unsupported_actions"] = [
            word for word in found["unsupported_actions"] if action_key(word) not in stated]
        flags = {}
        for check in FLAG_KINDS[1:]:  # invalid record references are not words
            for word in found[check]:
                flags.setdefault(canonical(word), word_flag(
                    word, check, claim, outcome_keys, source, minor_part))
        for word, family in inflating_words(claim).items():
            if family not in self.inflating:
                flags.setdefault(canonical(word),
                                 flag("inflating_word", word, "unsupported_job_terms"))
        if not OTHER_AM_RE.search(claim):
            flags.pop("am", None)  # the posting may say "10 am"
        flags = {key: f for key, f in flags.items()
                 if not (source and (claim_rules.plain_rewording(f["word"], source.text)
                                     # The label may stand only in the heading above the source.
                                     or key in map(canonical, [*source.qualifiers, *source.label.split()])))}
        for found_flag in self.claim_flags(whole_claim):
            key = canonical(found_flag["word"].split()[0])
            if key not in flags or flags[key]["confirmable"]:
                flags[key] = found_flag
        # A confirmation clears only what may be confirmed.
        cleared = [f for key, f in flags.items()
                   if f["confirmable"] and self.confirmed.covers(key, source)]
        for key, f in flags.items():
            earlier = self.confirmed.earlier(key, source, self.all_facts, f["confirmable"])
            if earlier and f not in cleared:
                f["earlier_confirmation"] = earlier
        matches = clear_matches(claim, self.facts)
        rules = dropped_qualifier(text, matches, labelled) + wrong_employer(text, matches, named)
        return {"text": text, "source": source.as_dict() if source else None,
                "flags": [f for f in flags.values() if f not in cleared] + rules,
                "confirmed_words": [f["word"] for f in cleared]}

    def turns_to_paid_work(self, sentence: str, claim: str) -> bool:
        matches = clear_matches(claim, self.facts)
        return bool(PAID_RE.search(sentence)) or (
            bool(matches) and not any(fact.qualifiers for fact in matches))

    def labelled_in(self, sentence: str, claim: str) -> list[SourceFact]:
        """The facts that a sentence calls study, volunteering or a hobby: those it restates,
        and those of a project it names."""
        said = stated_qualifiers(sentence)
        if not said:
            return []
        wanted = specific_keys(claim)
        matches = clear_matches(claim, self.facts)
        return [fact for fact in self.facts if fact.qualifiers & said and (
            fact in matches or len(wanted & specific_keys(fact.project)) >= CLEAR_MATCH)]

    def check_passage(self, text: str, cited_ids: list[int], claim_of=lambda s: s,
                      check_employers: bool = False, **options) -> tuple[list[dict], dict]:
        """The checked sentences of a passage, and the same flags for the whole passage in
        the form of services.check_claim, which the evals and summaries count."""
        sentences, current, labelled = [], set(), []
        for sentence in split_sentences(text):
            # A bullet has no employer of its own, so only "at Fabrikam" places its work.
            named = employers_at(sentence, self.facts)
            if check_employers:  # a name holds until the paragraph places work elsewhere
                mentioned, placed = employers_named(sentence, self.facts)
                current = placed or current
                named = current | mentioned
                if placed or self.turns_to_paid_work(sentence, claim_of(sentence)):
                    labelled = []  # a label holds until then too
            checked = self.check_sentence(sentence, claim_of(sentence), cited_ids, named,
                                          labelled, **options)
            if check_employers:
                labelled = labelled + self.labelled_in(sentence, claim_of(sentence))
                for found in checked["flags"]:
                    if found["kind"] == "wrong_employer":
                        # Under another employer the sentence is right, unless it names this
                        # one in a way that a move cannot leave out.
                        found["movable"] = not employers_named(
                            split_lead(sentence, self.facts)[1], self.facts)[1]
            sentences.append(checked)
        if sentences:
            # A reference belongs to the passage, so it is reported once.
            sentences[0]["flags"] = [
                flag("invalid_reference", f"E{i}", "invalid_evidence_ids")
                for i in cited_ids if i not in self.by_id] + sentences[0]["flags"]
        flags = [f for s in sentences for f in s["flags"]]
        validation = {check: sorted({f["word"] for f in flags if f["check"] == check})
                      for check in FLAG_KINDS + RULE_KINDS}
        validation["invalid_evidence_ids"] = [i for i in cited_ids if i not in self.by_id]
        validation["accepted_terms"] = sorted(
            {w for s in sentences for w in s["confirmed_words"]})
        validation["needs_review"] = bool(flags)
        return sentences, validation

    def keep_tense(self, text: str, cited_ids: list[int], **options) -> str:
        """A passage the model wrote, with each sentence in the tense of the fact it restates.
        options are those of check_passage. A change that would clear a flag is not made: the
        flagged verb may be made up from a noun of the source."""
        def flagged(passage: str) -> set[tuple[str, str]]:
            return {(f["kind"], f["word"])
                    for s in self.check_passage(passage, cited_ids, **options)[0] for f in s["flags"]}

        current: set[str] = set()
        for sentence in split_sentences(text):
            lead, claim = split_lead(sentence, self.facts)
            current = employers_named(sentence, self.facts)[1] or current
            matches = clear_matches(claim, self.facts)
            found = {in_fact_tense(claim, fact.text) for fact in matches}
            elsewhere = current and any(
                fact.employer and not any(same_employer(fact.employer, name) for name in current)
                for fact in matches)
            if len(found) != 1 or elsewhere:
                continue  # it is not clear which fact is meant
            changed = text.replace(sentence, lead + found.pop(), 1)
            if changed != text and flagged(text) <= flagged(changed):
                text = changed
        return text


# --- Drafts ------------------------------------------------------------------------

def validate_draft(draft: dict, job_description: str, resume_text: str, evidence: list[dict],
                   confirmed: Confirmations | None = None) -> dict:
    """As services.validate_draft, with sentences on each bullet and summary_sentences."""
    draft = services.validate_draft(draft, job_description, resume_text, evidence)
    sources = Sources(job_description, resume_text, evidence, confirmed)
    for bullet in draft["suggested_bullets"]:
        bullet["sentences"], bullet["validation"] = sources.check_passage(
            bullet["proposed_bullet"], bullet["evidence_ids"])
    # The summary may draw on any supplied record.
    draft["summary_sentences"], draft["summary_validation"] = sources.check_passage(
        draft["summary"], sorted(sources.by_id), check_mixing=False)
    draft["validation_summary"]["bullets_needing_review"] = sum(
        b["validation"]["needs_review"] for b in draft["suggested_bullets"])
    return draft


def letter_options(job_title: str, company: str,
                   no_claims: frozenset[str] | set[str] = frozenset()) -> dict:
    """The options of Sources.check_passage for a letter paragraph."""
    return {"claim_of": lambda s: (
                "" if s in no_claims else checked_letter_text(s, job_title, company)),
            "check_employers": True, "check_mixing": False, "ignore_keys": LETTER_KEYS}


def validate_letter(letter: dict, job_description: str, job_title: str, company: str,
                    resume_text: str, evidence: list[dict],
                    confirmed: Confirmations | None = None,
                    no_claims: frozenset[str] | set[str] = frozenset()) -> dict:
    """As services.validate_letter, with sentences on each paragraph. no_claims are
    sentences written by the app, which claim nothing about the user."""
    letter = services.validate_letter(letter, job_description, job_title, company,
                                      resume_text, evidence)
    sources = Sources(job_description, resume_text, evidence, confirmed)
    for paragraph in letter["paragraphs"]:
        paragraph["sentences"], paragraph["validation"] = sources.check_passage(
            paragraph["text"], paragraph["evidence_ids"],
            **letter_options(job_title, company, no_claims))
    letter["validation_summary"]["paragraphs_needing_review"] = sum(
        p["validation"]["needs_review"] for p in letter["paragraphs"])
    return letter


# Resume drafts that restate source facts. Letters are written in short_letters.py.

def without_notes(evidence: list[dict]) -> list[dict]:
    """The records as the model gets them: no evidence note, since the checks do not
    read it and so would flag anything a draft took from it."""
    return [{k: v for k, v in item.items() if k != "evidence_note"} for item in evidence]


def with_labels(resume_text: str) -> str:
    """The resume as the model gets it: study, volunteering and hobby work is called that on
    each line, since a model overlooks the heading above."""
    lines = resume_text.splitlines()
    labels = unsaid_labels(resume_text)
    for text, _, last in services.resume_line_spans(resume_text):
        if text in labels:
            lines[last] = f"{lines[last].rstrip()} ({labels[text]})"
    return "\n".join(lines)


def tailor_resume(job_description: str, resume_text: str, evidence: list[dict],
                  confirmed: Confirmations | None = None) -> dict:
    draft = services.tailor_resume(job_description, with_labels(resume_text), without_notes(evidence),
                                   rules=services.RESTATE_RULES)
    sources = Sources(job_description, resume_text, evidence, confirmed)
    draft["summary"] = sources.keep_tense(draft["summary"], sorted(sources.by_id), check_mixing=False)
    for bullet in draft["suggested_bullets"]:
        bullet["proposed_bullet"] = sources.keep_tense(
            bullet["proposed_bullet"], bullet["evidence_ids"])
    return validate_draft(draft, job_description, resume_text, evidence, confirmed)
