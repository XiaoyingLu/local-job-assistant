"""The headline for one job: the held title, then a few focus terms that the user approved.

The terms come from the draft's keywords. A term is offered or approved only if one place in the
sources supports all of it; the title comes from the work history and is never a choice.
"""
import re
from backend.app.matching import SCOPE_KEYS, keyed_terms, key_set
from backend.app.sentence_checks import Sources, split_sentences
from backend.app.services import STRONG_ACTIONS, numbers, terms
from backend.app.short_letters import EDUCATION_SECTION_RE
from backend.app.source_facts import NO_EMPLOYER_RE, TITLE_RE

MAX_SUGGESTED, MAX_APPROVED = 8, 4
MAX_WORDS = 5
# Where a term is known only from such work, the headline says so.
LABEL_RE = re.compile(r" \((?:coursework|volunteering|hobby)\)$")
# Sections that show no work or skill.
NO_SUPPORT_RE = re.compile(r"\b(?:interests|objective|references)\b", re.IGNORECASE)
# Sentences that name something the user did not do or only watched.
NOT_DONE_RE = re.compile(
    r"\b(?:without|not|never|no|instead of|rather than|interest(?:ed)? in|eager|keen|hop(?:e|ing) to|"
    r"want(?:s|ed)? to|seeking|looking (?:for|to)|aspiring|(?<!machine )(?<!deep )learning|"
    r"attended|shadow(?:ed|ing)|observed)\b(?!-)", re.IGNORECASE)
# "The data science team" says what others do.
OTHERS = r"(?: \w+)? (?:teams?|departments?|groups?|staff|colleagues|companies|clients|customers)\b"
# The end of a clause, or of an item in a list of skills.
CLAUSE_RE = re.compile(r"[;:|()\n]|[.,](?=\s|$)")
# "R" and the letters of "A/B testing", but not those of "R&D". terms() leaves them out.
LETTER_RE = re.compile(r"(?<![\w&'’.])[A-Z](?![\w&'’+#.]\w?)")


def letters_and_numbers(text: str) -> set[str]:
    return set(LETTER_RE.findall(text)) | numbers(text)


def words_of(text: str) -> set[str]:
    return key_set(text, terms(text)) | letters_and_numbers(text)


def held_title(positions: list[dict]) -> str:
    """The title of the first saved position, or "". Not read from the resume, where a wrong
    guess such as the title under "Objective" would be printed as held."""
    return positions[0]["title"].strip() if positions else ""


def headline(title: str, focus: list[str]) -> str:
    listed = " and ".join(p for p in (", ".join(focus[:-1]), focus[-1]) if p)
    return f"{title} | {listed}"


class FocusTerms:
    """Checks focus terms for one job against the resume and the verified records."""

    def __init__(self, job_description: str, resume_text: str, evidence: list[dict]):
        self.sources = Sources(job_description, resume_text, evidence, None)
        skills = {item["id"]: item["skills"] for item in evidence}
        # Every clause of the sources, and the label that its work needs.
        self.clauses: list[tuple[str, str]] = []
        for fact in self.sources.facts:
            # A short line below "SKILLS" counts as a header too, but names no job.
            names_job = fact.is_header and not NO_EMPLOYER_RE.search(fact.section)
            if names_job or NO_SUPPORT_RE.search(fact.section):
                continue
            label = min(fact.qualifiers, default="")
            if not label and EDUCATION_SECTION_RE.search(fact.section):
                label = "coursework"
            clauses = [clause for sentence in split_sentences(fact.text)
                       if not NOT_DONE_RE.search(sentence) for clause in CLAUSE_RE.split(sentence)]
            self.clauses += [(" ".join(clause.split()), label)
                             for clause in clauses + skills.get(fact.record_id, [])]

    def as_printed(self, term: str) -> str | None:
        """The term as the headline may print it, with a label if only study or unpaid work
        shows it, or None if the sources do not support it."""
        term = LABEL_RE.sub("", " ".join(term.split()))
        # Of a phrase such as "machine learning" only the whole counts, not its words.
        wanted = set(keyed_terms(term, terms(term))) | letters_and_numbers(term)
        # A title in this place would read as one that was held.
        titles = [word for word in re.findall(r"[\w-]+", term)
                  if TITLE_RE.fullmatch(word.removesuffix("s")) and word.lower() != "engineering"]
        if not wanted or titles or CLAUSE_RE.search(term) or len(term.split()) > MAX_WORDS:
            return None
        # "Partner management" is not shown by "managed imports for partner teams".
        as_written = bool(wanted & (STRONG_ACTIONS | SCOPE_KEYS))
        written = rf"(?<!\w){re.escape(term)}(?!\w)"
        others = re.compile(written + OTHERS, re.IGNORECASE)
        labels = {label for clause, label in self.clauses for text in [others.sub(" ", clause)]
                  if wanted <= words_of(text)
                  and (not as_written or re.search(written, text, re.IGNORECASE))}
        if not labels or self.is_flagged(term):
            return None
        return term if "" in labels else f"{term} ({min(labels)})"

    def is_flagged(self, term: str) -> bool:
        """Whether the checks of a draft's sentences flag it. The label has its own rule."""
        return any(flag["kind"] != "dropped_qualifier"
                   for flag in self.sources.check_sentence(term, term, [])["flags"])

    def suggest(self, keywords: list) -> list[str]:
        """The supported ones of a draft's keywords, without repeats."""
        found: dict[frozenset[str], str] = {}
        for keyword in keywords:
            if isinstance(keyword, str) and (term := self.as_printed(keyword)):
                found.setdefault(frozenset(words_of(term)), term)
        return list(found.values())[:MAX_SUGGESTED]
