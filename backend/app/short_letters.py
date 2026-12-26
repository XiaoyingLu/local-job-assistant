"""Short letters from facts the user chose.

The model first suggests source facts (suggest_facts). The user adjusts the choice, and the
model writes the middle paragraphs from the kept facts alone (write_cover_letter). The app
writes the opening and closing. These letters are never lengthened.
"""
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import combinations
from backend.app import sentence_checks, services
from backend.app.config import settings
from backend.app.confirmations import Confirmations, same_fact
from backend.app.sentence_checks import split_sentences
from backend.app.services import parse_evidence_ids, resume_lines, specific_keys
from backend.app.source_facts import (
    TITLE_START_RE, SourceFact, is_title, same_employer, source_facts,
)

# How many facts a letter is written from. Study facts come on top.
MIN_FACTS, MAX_FACTS = 4, 6
# Limits on a suggestion. The user may choose otherwise.
MAX_EMPLOYERS, MAX_STUDY = 2, 2
# The length asked for, in words, without the opening and closing.
MIN_WORDS, MAX_WORDS = 120, 180


# --- Facts to choose from ------------------------------------------------------------

# Sections whose lines are no particular piece of work.
GENERAL_SECTION_RE = re.compile(
    r"\b(?:summary|profile|objective|about|skills|languages|technologies|tools|certific\w+|"
    r"interests|hobbies|awards|publications|references)\b", re.IGNORECASE)
# A line that lists tools under a job.
TOOLS_LINE_RE = re.compile(
    r"(?:technologies|technology|tech|tools|skills|languages|stack|environment)\b[^:.]{0,25}:",
    re.IGNORECASE)
EDUCATION_SECTION_RE = re.compile(r"\beducation\b", re.IGNORECASE)


@dataclass(frozen=True)
class LetterFact:
    """A source fact a letter may be built on."""
    source: SourceFact
    study: bool  # study, volunteering or a hobby: labelled, and on top of the four to six

    def as_dict(self, suggested: bool) -> dict:
        return {**self.source.as_dict(), "title": self.source.title, "study": self.study,
                "suggested": suggested}


def usable_facts(resume_text: str, evidence: list[dict],
                 employers: Iterable[str] = ()) -> list[LetterFact]:
    """Every fact that describes a piece of work or study, once: a record that repeats a
    resume line is left out. employers are as in source_facts."""
    introduction = title_and_years(resume_text)
    sources = source_facts(resume_text, evidence, employers)
    found: list[LetterFact] = []
    for fact in sources:
        if fact.record_id is None and (
                fact.is_header
                or len(fact.text.split()) < 5 and not services.action_verbs(fact.text)
                or TOOLS_LINE_RE.match(fact.text)
                # A heading above a job may be a company: "CONTOSO TECHNOLOGIES".
                or not fact.title and GENERAL_SECTION_RE.search(fact.section)
                or title_and_years(fact.text) == introduction != ""):
            continue
        if fact.record_id is not None:
            # A record may word the title more loosely than the resume does.
            held = {f.title for f in sources if f.record_id is None and f.title
                    and same_place(f.employer, fact.employer)}
            if len(held) == 1:
                fact = replace(fact, title=held.pop())
        if not any(same_fact(fact, other.source) for other in found):
            found.append(LetterFact(fact, bool(
                fact.qualifiers or EDUCATION_SECTION_RE.search(fact.section))))
    return found


def same_place(a: str, b: str) -> bool:
    """As same_employer, but an employer that is not known is no other one."""
    return bool(a) == bool(b) and same_employer(a, b)


def find_fact(wanted: SourceFact, facts: list[LetterFact]) -> LetterFact | None:
    """The usable fact that a client shows as wanted, if it is still as it was."""
    return next((fact for fact in facts if same_fact(fact.source, wanted)), None)


def count_work(facts: list[LetterFact]) -> int:
    return sum(not fact.study for fact in facts)


# --- Suggesting facts ----------------------------------------------------------------

def suggest_facts(job_description: str, resume_text: str, evidence: list[dict]) -> dict:
    """Every usable fact, the suggested ones first and marked, how many must be kept, and
    the requirements of the job that the sources do not show."""
    facts = usable_facts(resume_text, evidence)
    chosen, gaps = choose_facts(job_description, resume_text, evidence, facts)
    return {"facts": [fact.as_dict(True) for fact in chosen]
            + [fact.as_dict(False) for fact in facts if fact not in chosen],
            "min": MIN_FACTS, "max": MAX_FACTS, "gaps": gaps}


def choose_facts(job_description: str, resume_text: str, evidence: list[dict],
                 facts: list[LetterFact]) -> tuple[list[LetterFact], list[str]]:
    """Ask the model which facts suit a job, and what the job asks for that no source shows."""
    numbered = "\n".join(
        f"[F{number}] {one_line(fact.source.text)} ({placed(fact)})"
        for number, fact in enumerate(facts, 1))
    chosen_from = {fact.source for fact in facts}
    others = [fact.text for fact in source_facts(resume_text, []) if fact not in chosen_from]
    skills = sorted({skill for item in evidence for skill in item["skills"]})
    prompt = f"""
Choose the source facts for a short cover letter for the job below.

1. Choose {MIN_FACTS} to {MAX_FACTS} facts about work, from at most {MAX_EMPLOYERS} employers: those closest to what
   this job involves. Put the closest fact first.
2. Add a fact marked as study or unpaid only if it is closer to this job than most of the
   work facts, and at most {MAX_STUDY} of them. They come on top of the {MIN_FACTS} to {MAX_FACTS}.
3. The job description describes the employer's work, not the applicant's. A requirement
   that neither the facts nor the other source lines show is a gap.

Return JSON with:
- facts: array of the numbers of the chosen facts, e.g. [3, 1]
- gaps: array of job requirements the sources do not show

JOB DESCRIPTION:
{job_description}

FACTS:
{numbered or "(None)"}

OTHER SOURCE LINES (only for finding gaps):
{chr(10).join(others)}
{", ".join(skills)}
"""
    raw = services.generate(prompt, json_mode=True, model=settings.model_for("tailor"))
    try:
        data = json.loads(raw)
        if not isinstance(data.get("facts"), list):
            raise ValueError("facts must be an array")
        gaps = data.get("gaps") or []
        if not isinstance(gaps, list):
            raise ValueError("gaps must be an array")
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"Invalid fact selection JSON: {raw}") from exc
    picked = [facts[n - 1] for n in parse_evidence_ids(data["facts"]) if 1 <= n <= len(facts)]
    return within_limits(picked, facts, job_description), [str(gap) for gap in gaps]


def one_line(text: str) -> str:
    return " ".join(text.split())


def placed(fact: LetterFact) -> str:
    if fact.study:
        return "study or unpaid"
    return ", ".join(p for p in (fact.source.title, fact.source.employer) if p) or "employer not given"


def within_limits(picked: list[LetterFact], facts: list[LetterFact],
                  job_description: str) -> list[LetterFact]:
    """The model's choice, kept to six work facts from two employers and two study facts. A
    choice of fewer than four work facts is filled up with those that share the most specific
    words with the posting. The employers are the first ones picked that have four facts."""
    wanted = specific_keys(job_description)
    rest = sorted((fact for fact in facts if fact not in picked),
                  key=lambda fact: -len(wanted & specific_keys(fact.source.text)))
    work = [fact for fact in picked + rest if not fact.study]
    employers: list[str] = []
    for fact in work:
        if not at_one_of(fact, employers):
            employers.append(fact.source.employer)
    groups = list(combinations(employers, min(MAX_EMPLOYERS, len(employers))))
    group = next(
        (g for g in groups if sum(at_one_of(fact, g) for fact in work) >= MIN_FACTS),
        max(groups, key=lambda g: sum(at_one_of(fact, g) for fact in work)))
    work = [fact for fact in work if at_one_of(fact, group)]
    count = min(MAX_FACTS, max(MIN_FACTS, sum(fact in picked for fact in work)))
    chosen = work[:count] + [fact for fact in picked if fact.study][:MAX_STUDY]
    return sorted(chosen, key=(picked + rest).index)


def at_one_of(fact: LetterFact, employers: Iterable[str]) -> bool:
    return any(same_place(fact.source.employer, name) for name in employers)


# --- Opening and closing ----------------------------------------------------------------------

CLOSING = "I would welcome the opportunity to talk about the role."

# "Software engineer with 6 years of experience ...", at the start of a sentence.
TITLE_YEARS_RE = re.compile(
    r"(?:(?:I am|I['’]m) )?(?:an? )?(?P<title>[^,.;:|]+?)(?: with |, | [|–—-] )"
    r"(?P<years>(?:[a-z]+ ){0,3}"
    r"(?:\d+\+?|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty) "
    r"years?\b.*)", re.IGNORECASE)
# Words that a title has no use for: "Trained an engineer with 6 years of experience".
NOT_TITLE_RE = re.compile(r"\b(?:I|an?|the|for|to|by|as|my|who)\b", re.IGNORECASE)
# First words of a title that need no capital inside a sentence. Others may be names.
LOWERED = frozenset(
    "senior junior lead principal staff software data full-stack fullstack front-end frontend "
    "back-end backend web cloud solutions sales support systems business product technical "
    "mobile security platform experienced engineer developer analyst consultant".split())
# Letters whose names start with a vowel sound: "an SRE".
AN_LETTERS = "AEFHILMNORSX"


def article(title: str) -> str:
    first = title.split()[0]
    acronym = len(first) > 1 and first.isupper()
    vowel = first[0] in AN_LETTERS if acronym else first[0].lower() in "aeio"
    return "an" if vowel else "a"


def title_and_years(resume_text: str) -> str:
    """The resume's own sentence giving title and years of experience, as "I am a ...", or
    "" when it has none. Only the start and the word between the two change, to make it a
    sentence."""
    for line in resume_lines(resume_text):
        for sentence in split_sentences(line):
            match = TITLE_YEARS_RE.fullmatch(sentence)
            title = match and match["title"]
            # "Trained engineers ..." starts with a verb, but "Lead engineer" does not.
            if (not title or not is_title(title) or NOT_TITLE_RE.search(title)
                    or title.isupper()
                    or services.action_verbs(title) and not TITLE_START_RE.match(title)):
                continue
            first, *others = title.split()
            if first.lower() in LOWERED and not any(word[0].isupper() for word in others[:1]):
                title = title[0].lower() + title[1:]
            return f"I am {article(title)} {title} with {match['years'].rstrip('.!')}."
    return ""


def opening(job_title: str, company: str, resume_text: str) -> str:
    role = f"the {job_title.strip()} role" if job_title.strip() else "this role"
    employer = f" at {company.strip().rstrip('.')}" if company.strip() else ""
    return f"I am applying for {role}{employer}. {title_and_years(resume_text)}".strip()


# --- Writing -------------------------------------------------------------------------

SHORT_LETTER_RULES = """\
1. Keep the strength of each source verb. If the source says contributed to, helped,
   supported, participated in, assisted or reviewed, keep that meaning. Write led,
   owned, managed, mentored, designed, architected, spearheaded or directed only if the
   source uses that word for the same work. Reviewing code is not mentoring.
2. Use only numbers that appear in the source, unchanged. Do not state years of
   experience anywhere: they are added later.
3. Describe each fact as it happened. Do not merge two facts into one achievement.
4. Do not claim a job requirement the facts do not show, even as familiarity or
   eagerness to use it.
5. Rewording is fine, but it must not add skills, tools, scope or seniority.
6. Do not add outcomes, benefits or abilities the source does not state, such as
   "ensuring reliability", "improving efficiency" or "demonstrating my ability to ...".
   State what was done and the result the source gives, and stop there.
""" + services.WORDING_RULES + """
11. Every sentence restates one particular fact: what was done, on what, for whom. Do not
   write general sentences about the applicant, such as "My experience includes ..." or
   "This shows that I can ...", and no sentence that links a fact to the job, introduces
   a paragraph or sums it up.
12. Write only the middle of the letter. Do not write an opening that names the role or a
   closing: they are added later.
13. Each paragraph covers one employer and starts by naming it with the job title held
   there, for example "At Harbor Books, as a Web Developer, I ...". Put every fact under
   the employer it is listed under. Never put work from two employers in one paragraph.
   If no employer is listed, do not name or describe one. Study and unpaid work gets its
   own short paragraph, which says what it is. Do not write "in a previous role", "in a
   separate role" or "in a separate project"."""


def kept_facts_block(facts: list[LetterFact]) -> str:
    """The kept facts under their employers, with the titles held there."""
    groups: list[tuple[str, list[LetterFact]]] = []
    for fact in facts:
        name = "" if fact.study else fact.source.employer
        for heading, members in groups:
            if members[0].study == fact.study and same_place(heading, name):
                members.append(fact)
                break
        else:
            groups.append((name, [fact]))
    blocks = []
    for employer, members in groups:
        titles = list(dict.fromkeys(f.source.title for f in members if f.source.title))
        if members[0].study:
            lines = ["STUDY AND UNPAID WORK"]
        else:
            lines = [f"EMPLOYER: {employer or '(not listed)'}"
                     + (f" | Title held there: {titles[0]}" if len(titles) == 1 else "")]
        for fact in members:
            label = f"[E{fact.source.record_id}]" if fact.source.record_id is not None else "-"
            if fact.study:
                note = f" ({fact.source.label or 'study'})"
            else:
                note = f" (as {fact.source.title})" if len(titles) > 1 and fact.source.title else ""
            lines.append(f"{label} {one_line(fact.source.text)}{note}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def with_known_ids(paragraph, known: list[int]) -> dict:
    """The model sometimes numbers the facts itself. Such a number refers to no record and says
    nothing about the text, which is checked against every source, so it is dropped."""
    if not isinstance(paragraph, dict):
        paragraph = {"text": str(paragraph)}
    text, inline = services.split_inline_citations(str(paragraph.get("text", "")))
    cited = parse_evidence_ids(parse_evidence_ids(paragraph.get("evidence_ids")) + inline)
    return {**paragraph, "text": text, "evidence_ids": [i for i in cited if i in known]}


def write_cover_letter(job_description: str, job_title: str, company: str, resume_text: str,
                       evidence: list[dict], confirmed: Confirmations | None = None,
                       facts: list[LetterFact] | None = None) -> dict:
    """Write a letter from the kept facts alone. Without facts, as in the evals, where nobody
    can choose, it is written from the model's own suggestion."""
    gaps = []
    if facts is None:
        facts, gaps = choose_facts(job_description, resume_text, evidence,
                                   usable_facts(resume_text, evidence))
    ids = sorted({f.source.record_id for f in facts} - {None})
    id_rule = (f"The only valid evidence ids are: {', '.join(map(str, ids))}. Never cite any other id."
               if ids else "No fact has an id, so evidence_ids must always be [].")
    prompt = f"""
Write the middle paragraphs of a cover letter for the job below, in the first person.
Use every fact listed under FACTS and nothing else. No greeting, sign-off, name or
contact details: they are added later.

Write one paragraph per employer, most relevant employer first, {MIN_WORDS} to {MAX_WORDS} words in total.
A shorter letter is fine; never pad it.

Rules for every paragraph:
{SHORT_LETTER_RULES}

Return JSON with:
- paragraphs: array of objects with text and evidence_ids (array of the integer ids of
  the facts marked with an id such as [E12] that the paragraph uses; empty if none).
  {id_rule}

JOB DESCRIPTION:
{job_description}

FACTS:
{kept_facts_block(facts)}
"""
    raw = services.generate(prompt, json_mode=True, model=settings.model_for("tailor"))
    middle = [with_known_ids(p, ids) for p in services.parse_letter(raw)["paragraphs"]]
    sources = sentence_checks.Sources(job_description, resume_text, evidence, confirmed)
    for paragraph in middle:
        paragraph["text"] = sources.keep_tense(paragraph["text"], paragraph["evidence_ids"],
                                               **sentence_checks.letter_options(job_title, company))
    letter = {"paragraphs": [
        {"text": opening(job_title, company, resume_text), "evidence_ids": [], "part": "opening"},
        *middle,
        {"text": CLOSING, "evidence_ids": [], "part": "closing"}], "gaps": gaps}
    return validate_letter(letter, job_description, job_title, company, resume_text, evidence,
                           confirmed)


def validate_letter(letter: dict, job_description: str, job_title: str, company: str,
                    resume_text: str, evidence: list[dict],
                    confirmed: Confirmations | None = None) -> dict:
    """As sentence_checks.validate_letter. Sentences of the opening and closing that are still
    as the app writes them are marked as such; those about the application claim nothing."""
    introduction = title_and_years(resume_text)
    app_written = {*split_sentences(opening(job_title, company, resume_text)), CLOSING}
    letter = sentence_checks.validate_letter(
        letter, job_description, job_title, company, resume_text, evidence, confirmed,
        no_claims=app_written - {introduction})
    for paragraph in letter["paragraphs"]:
        for sentence in paragraph["sentences"]:
            if sentence["text"] in app_written:
                sentence["app_written"] = True
    words = services.letter_words({"paragraphs": [
        p for p in letter["paragraphs"] if not p.get("part")]})
    letter["length"] = {"words": words, "min": MIN_WORDS, "max": MAX_WORDS,
                        "short": words < MIN_WORDS, "long": words > MAX_WORDS}
    return letter
