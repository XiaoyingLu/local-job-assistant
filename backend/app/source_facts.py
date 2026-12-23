"""The facts a draft may restate: resume lines and evidence records, with their employer."""
import re
from dataclasses import dataclass
from backend.app.services import (
    BULLET_MARKS, BULLET_START_RE, YEAR_RE, action_verbs, is_heading, resume_lines, specific_keys,
)


@dataclass(frozen=True)
class SourceFact:
    text: str
    employer: str = ""  # empty when the source does not make it clear
    record_id: int | None = None  # None for a resume line
    is_header: bool = False  # a title, employer or dates line
    labels: frozenset[str] = frozenset()  # "coursework": not ordinary work

    def as_dict(self) -> dict:
        return {"type": "resume" if self.record_id is None else "evidence",
                "record_id": self.record_id, "text": self.text, "employer": self.employer}


# Wording by which a source or a sentence says that work was not ordinary work. Naming
# students, volunteers or a course is not enough: paid work may involve them.
STATED_LABELS = {
    "coursework": re.compile(
        r"\bcoursework\b|\bcourse (?:project|assignment)|"
        r"\bstudent project|\b(?:university|college|degree|academic|class|capstone|thesis|final[- ]year) "
        r"(?:course|class|project|assignment)|"
        r"\b(?:in|during|as part of) (?:a|an|my) (?:[\w-]+ ){0,3}(?:course|class|degree|thesis)\b|"
        r"\b(?:for|in|during|of) my (?:[\w-]+ )?(?:degree|studies|thesis|dissertation)\b|"
        r"\bas an? (?:[\w-]+ )?student\b|\bwhile studying\b|\bat (?:university|college)\b",
        re.IGNORECASE),
    "volunteering": re.compile(
        r"^\W*volunteer\b(?! (?:co-?ordinat|manag|direct|recruit))|\bas an? (?:[\w-]+ )?volunteer\b|"
        r"\bvolunteer(?:ed|ing)\b|\bvolunteer (?:work|role|project|position|basis)|"
        r"\bunpaid\b|\bpro bono\b", re.IGNORECASE),
    "hobby": re.compile(
        r"\bhobb(?:y|ies)\b|\bhobbyist\b|\b(?:personal|side|home) projects?\b|\b(?:spare|free)[- ]time\b|\bfor fun\b",
        re.IGNORECASE),
}
# The same said by the whole of a record's category or role.
FIELD_LABELS = {
    "coursework": re.compile(r"(?:.*\b)?student|study|studies|academic|course", re.IGNORECASE),
    "volunteering": re.compile(r".*\bvolunteer\W*", re.IGNORECASE),
}


def stated_labels(text: str) -> frozenset[str]:
    return frozenset(label for label, said in STATED_LABELS.items() if said.search(text))


def record_labels(item: dict) -> frozenset[str]:
    """Whether a record is study, volunteering or a hobby, from any of its fields."""
    fields = [(item[name] or "").strip() for name in ("category", "role", "project", "content")]
    return frozenset().union(*map(stated_labels, fields)) | {
        label for label, named in FIELD_LABELS.items() for field in fields[:2]
        if named.fullmatch(field)}


# Resume sections whose lines belong to no employer, when not written in capitals.
SECTION_RE = re.compile(
    r"^(?:(?:technical |professional |side |personal |work |volunteer |academic |relevant )?"
    r"(?:summary|profile|skills|education|projects|certifications|certificates|languages|"
    r"interests|hobbies|awards|publications|coursework|volunteering|experience|employment))\s*(?::|$)",
    re.IGNORECASE)
# Sections where a line with a year names a school, project or certificate.
NO_EMPLOYER_RE = re.compile(
    r"\b(?:summary|profile|skills|education|projects?|certific\w+|languages|interests|awards|"
    r"publications|coursework)\b", re.IGNORECASE)
TITLE_RE = re.compile(
    r"\b(?:engineer|engineering|developer|analyst|consultant|manager|intern|internship|co-op|"
    r"architect|scientist|designer|administrator|specialist|technician|assistant|associate|"
    r"director|lead|representative|coordinator|tutor|teacher|programmer|officer|advisor|"
    r"tester|trainer|recruiter)\b", re.IGNORECASE)
# Parts of a job header that are neither a title nor an employer.
DETAIL_RE = re.compile(
    r"\b(?:team|department|division|full[- ]time|part[- ]time|contract|remote|hybrid)\b",
    re.IGNORECASE)
PLACE_RE = re.compile(r"\b[A-Z][\w.' ]*, ?[A-Z]{2}\b(?:, ?[A-Z][A-Za-z ]+)?")
DATE_RE = re.compile(
    r"(?:\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? )?\b(?:19|20)\d{2}\b|"
    r"\b(?:present|current|now)\b", re.IGNORECASE)


def employer_in(lines: list[str], known: list[str]) -> str:
    """The employer named in a job's header lines: a known one, or the first part that
    is not a title, place or date, looking at the line with the dates first. Empty when
    no title is recognised, since the first part may then be the title: a wrong name
    misleads."""
    dated = [line for line in lines if YEAR_RE.search(line)]
    if not dated:
        return ""
    text = "\n".join(lines)
    for name in sorted(known, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
            return name
    if not TITLE_RE.search(text):
        return ""
    text = DATE_RE.sub("|", PLACE_RE.sub("|", "\n".join(dated + lines)))
    for part in re.split(r"[\n|,()•·\t]|\s[–—-]\s|\s{2,}|\sat\s", text):
        part = part.strip(" -–—:")
        if (re.search(r"\w", part) and len(part.split()) <= 5
                and not TITLE_RE.search(part) and not DETAIL_RE.search(part)):
            return part
    return ""


def source_facts(resume_text: str, evidence: list[dict]) -> list[SourceFact]:
    """Every resume line and evidence record, except headings and contact lines."""
    known = [e["company"].strip() for e in evidence if (e["company"] or "").strip()]
    bullets = {raw.strip(BULLET_MARKS) for raw in resume_text.splitlines()
               if BULLET_START_RE.match(raw)} - {""}
    lines = resume_lines(resume_text)
    facts: list[SourceFact] = []
    header: list[str] = []
    employer, names_employers = "", True
    section_labels: frozenset[str] = frozenset()

    def close_header():
        nonlocal employer
        if header:
            named = header[1:] if header[0] == lines[0] else header  # the user's name
            employer = employer_in(named, known) if names_employers else ""
            facts.extend(SourceFact(line, employer, is_header=True) for line in header)
            header.clear()

    for line in lines:
        if is_heading(line) or SECTION_RE.match(line):
            close_header()
            employer, names_employers = "", not NO_EMPLOYER_RE.search(line)
            section_labels = stated_labels(line)
            if not is_heading(line) and ":" in line:
                facts.append(SourceFact(line, labels=section_labels))
        elif "@" in line:
            close_header()
        elif (len(line.split()) <= 12 and not line.endswith(".") and not action_verbs(line)
              and not any(line.startswith(b) for b in bullets)):
            header.append(line)
        else:
            close_header()
            facts.append(SourceFact(line, employer, labels=section_labels | stated_labels(line)))
    close_header()
    return facts + [SourceFact(e["content"], (e["company"] or "").strip(), e["id"],
                               labels=record_labels(e)) for e in evidence]


def closest_fact(text: str, facts: list[SourceFact], cited_ids: list[int]) -> SourceFact | None:
    """The fact a sentence most likely restates, by shared specific words and numbers.

    None when none shares two of them. A title line is chosen only when no other fact
    matches. Ties go to a cited record, then to a fact with an employer, then to the
    fact with the largest share of its words used."""
    wanted = specific_keys(text)
    best, best_rank = None, None
    for fact in facts:
        keys = specific_keys(fact.text)
        shared = len(wanted & keys)
        cited = fact.record_id is not None and fact.record_id in cited_ids
        if shared < 2:
            continue
        rank = (not fact.is_header, shared, cited, bool(fact.employer), shared / len(keys))
        if best_rank is None or rank > best_rank:
            best, best_rank = fact, rank
    return best


# Shared specific words that make it clear which fact a sentence restates.
CLEAR_MATCH = 3


def clear_matches(text: str, facts: list[SourceFact]) -> list[SourceFact]:
    """The facts sharing the most specific words and numbers with a sentence: several on
    a tie, none when even they share too few to tell."""
    wanted = specific_keys(text)
    shared = [(len(wanted & specific_keys(f.text)), f) for f in facts if not f.is_header]
    most = max((n for n, _ in shared), default=0)
    return [f for n, f in shared if n == most] if most >= CLEAR_MATCH else []


LEGAL_FORM_RE = re.compile(r"[\s,]+(?:inc|ltd|llc|limited|corp|corporation|co|gmbh|plc)\.?$",
                           re.IGNORECASE)


def same_employer(a: str, b: str) -> bool:
    """Whether two names are one employer: "Fabrikam", "Fabrikam Inc.", "Fabrikam Software"."""
    a, b = (LEGAL_FORM_RE.sub("", name).lower().split() for name in (a, b))
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def employers_named(sentence: str, facts: list[SourceFact]) -> set[str]:
    """The employers of the sources that a sentence names. A name must start with a capital,
    since one such as "Target" may also be a word."""
    names = {LEGAL_FORM_RE.sub("", fact.employer) for fact in facts if fact.employer}
    return {name for name in names
            for found in re.findall(rf"(?<!\w){re.escape(name)}(?!\w)", sentence, re.IGNORECASE)
            if not found[0].islower() or name[0].islower()}
