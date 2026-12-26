"""The facts a draft may restate: resume lines and evidence records, with their employer."""
import re
from collections.abc import Iterable
from dataclasses import dataclass
from backend.app.matching import GENERIC_KEYS, canonical
from backend.app.services import (
    BULLET_MARKS, BULLET_START_RE, YEAR_RE, action_verbs, is_heading, resume_lines, specific_keys,
)


@dataclass(frozen=True)
class SourceFact:
    text: str
    employer: str = ""  # empty when the source does not make it clear
    record_id: int | None = None  # None for a resume line
    is_header: bool = False  # a title, employer or dates line
    qualifiers: frozenset[str] = frozenset()  # "coursework": not ordinary work
    title: str = ""  # the title held, as the source gives it
    section: str = ""  # the resume heading it stands under
    project: str = ""  # the job or project lines above it, or the names a record gives

    @property
    def label(self) -> str:
        """What a draft calls study, volunteering or hobby work, "" for ordinary work. A side
        project keeps the source's own name."""
        named = [found for text in (self.text, self.project, self.section)
                 for found in PROJECT_LABEL_RE.findall(text)] if "hobby" in self.qualifiers else []
        return f"{named[0].lower()} project" if named else min(self.qualifiers, default="")

    def as_dict(self) -> dict:
        return {"type": "resume" if self.record_id is None else "evidence",
                "record_id": self.record_id, "text": self.text, "employer": self.employer}


# Wording by which a source or a sentence says that work was not ordinary work. Naming
# students, volunteers or a course is not enough: paid work may involve them.
STATED_QUALIFIERS = {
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
PROJECT_LABEL_RE = re.compile(r"\b(personal|side|home) projects?\b", re.IGNORECASE)
# The same said by the whole of a record's category or role.
FIELD_QUALIFIERS = {
    "coursework": re.compile(r"(?:.*\b)?student|study|studies|academic|course", re.IGNORECASE),
    "volunteering": re.compile(r".*\bvolunteer\W*", re.IGNORECASE),
}
# Categories that mean study unless the role is a job, such as a teacher's.
EDUCATION_RE = re.compile(r"education|university|college|school", re.IGNORECASE)


def stated_qualifiers(text: str) -> frozenset[str]:
    return frozenset(name for name, said in STATED_QUALIFIERS.items() if said.search(text))


def unsaid_labels(resume_text: str) -> dict[str, str]:
    """The label of each resume line that is study, volunteering or hobby work by its heading
    or job lines, but does not say so itself. A line that also stands under a job has none."""
    facts = [fact for fact in source_facts(resume_text, []) if not fact.is_header]
    paid = {fact.text for fact in facts if not fact.qualifiers}
    return {fact.text: fact.label for fact in facts
            if fact.text not in paid and fact.qualifiers - stated_qualifiers(fact.text)}


def record_qualifiers(item: dict) -> frozenset[str]:
    """Whether a record is study, volunteering or a hobby, from any of its fields."""
    fields = [(item[name] or "").strip() for name in ("category", "role", "project", "content")]
    found = frozenset().union(*map(stated_qualifiers, fields)) | {
        qualifier for qualifier, named in FIELD_QUALIFIERS.items() for field in fields[:2]
        if named.fullmatch(field)}
    if EDUCATION_RE.fullmatch(fields[0]) and not TITLE_RE.search(fields[1]):
        found |= {"coursework"}
    return found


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


# A company line that ends in a period without being a sentence: "Fabrikam Inc.".
COMPANY_LINE_RE = re.compile(r"[^.]*\b(?:Inc|Ltd|Co|Corp)\.")


def title_in(lines: list[str], employer: str) -> str:
    """The title held in a job's header lines, or "" when none is recognised."""
    for line in lines:
        for part in re.split(r"[|,()•·\t]|\s{2,}|\sat\s", DATE_RE.sub("|", line)):
            part = part.strip(" -–—:")
            # "Fabrikam - Analyst" names both, but "Consultant - Data" is one title.
            pieces = re.split(r"\s[–—-]\s", part)
            others = [piece for piece in pieces if not (employer and same_employer(piece, employer))]
            if len(others) < len(pieces):
                part = " - ".join(others)
            if TITLE_RE.search(part):
                return part
    return ""


def source_facts(resume_text: str, evidence: list[dict],
                 employers: Iterable[str] = ()) -> list[SourceFact]:
    """Every resume line and evidence record, except headings and contact lines. employers
    are names to recognise in the resume besides those of the records."""
    known = [name.strip() for name in employers if name.strip()] + [e["company"].strip() for e in evidence if (e["company"] or "").strip()]
    bullets = {raw.strip(BULLET_MARKS) for raw in resume_text.splitlines()
               if BULLET_START_RE.match(raw)} - {""}
    lines = resume_lines(resume_text)
    facts: list[SourceFact] = []
    header: list[str] = []
    employer, title, section, project, names_employers = "", "", "", "", True
    section_qualifiers: frozenset[str] = frozenset()
    job_qualifiers: frozenset[str] = frozenset()

    def close_header():
        nonlocal employer, title, project, job_qualifiers
        if header:
            named = header[1:] if header[0] == lines[0] else header  # the user's name
            employer = employer_in(named, known) if names_employers else ""
            title = title_in(named, employer) if names_employers else ""
            project = " | ".join(named)
            job_qualifiers = frozenset().union(*map(stated_qualifiers, header))
            facts.extend(SourceFact(line, employer, is_header=True, title=title, section=section)
                         for line in header)
            header.clear()

    for line in lines:
        if is_heading(line) or SECTION_RE.match(line):
            close_header()
            employer, title, project, names_employers = "", "", "", not NO_EMPLOYER_RE.search(line)
            section = line
            section_qualifiers, job_qualifiers = stated_qualifiers(line), frozenset()
            if not is_heading(line) and ":" in line:
                facts.append(SourceFact(line, qualifiers=section_qualifiers, section=section))
        elif "@" in line:
            close_header()
        elif (len(line.split()) <= 12
              and (not line.endswith(".") or COMPANY_LINE_RE.fullmatch(line))
              and not action_verbs(line)
              and not any(line.startswith(b) for b in bullets)):
            header.append(line)
        else:
            close_header()
            facts.append(SourceFact(
                line, employer,
                qualifiers=section_qualifiers | job_qualifiers | stated_qualifiers(line),
                title=title, section=section, project=project))
    close_header()
    return facts + [SourceFact(e["content"], (e["company"] or "").strip(), e["id"],
                               qualifiers=record_qualifiers(e), title=(e["role"] or "").strip(),
                               project=" | ".join(filter(None, (e["project"], e["category"], e["role"]))))
                    for e in evidence]


# Shared specific words that make a fact the likely source of a sentence, and that make it
# clear which fact the sentence restates.
LIKELY_MATCH, CLEAR_MATCH = 2, 3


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
        if shared < LIKELY_MATCH:
            continue
        rank = (not fact.is_header, shared, cited, bool(fact.employer), shared / len(keys))
        if best_rank is None or rank > best_rank:
            best, best_rank = fact, rank
    return best


def clear_matches(text: str, facts: list[SourceFact]) -> list[SourceFact]:
    """The facts sharing the most specific words and numbers with a sentence: several on
    a tie, none when even they share too few to tell."""
    wanted = specific_keys(text)
    shared = [(len(wanted & specific_keys(f.text)), f) for f in facts if not f.is_header]
    most = max((n for n, _ in shared), default=0)
    return [f for n, f in shared if n == most] if most >= CLEAR_MATCH else []


def same_project(a: SourceFact, b: SourceFact) -> bool:
    """Whether two facts are clearly about one project: the same record, or resume lines under
    the same job or project lines. Lines of a list without such lines may be about anything."""
    if a.record_id is not None or b.record_id is not None:
        return a.record_id == b.record_id
    return a.text == b.text or a.project != "" and (a.section, a.project) == (b.section, b.project)


LEGAL_FORM_RE = re.compile(r"[\s,]+(?:inc|ltd|llc|limited|corp|corporation|co|gmbh|plc)\.?$",
                           re.IGNORECASE)
# A last word that a short form of a name leaves out: "Fabrikam" for "Fabrikam Software".
DESCRIPTOR_RE = re.compile(
    r"\s+(?:software|systems?|technology|technologies|tech|solutions|services|group|labs?|"
    r"consulting|holdings|company|international|global|bank)$", re.IGNORECASE)
# Words before a name that is mentioned without placing the work there.
PASSING_RE = re.compile(r"\b(?:leaving|left|unlike|than|since|after|before|from)\s+$",
                        re.IGNORECASE)


def name_forms(employer: str) -> set[str]:
    """An employer's name without its legal form, and its short form if that is a name."""
    name = LEGAL_FORM_RE.sub("", employer)
    short = DESCRIPTOR_RE.sub("", name)
    return {name} if canonical(short) in GENERIC_KEYS else {name, short}


def same_employer(a: str, b: str) -> bool:
    """Whether two names are one employer: "Fabrikam", "Fabrikam Inc.", "Fabrikam Software"."""
    a, b = (LEGAL_FORM_RE.sub("", name).lower().split() for name in (a, b))
    shorter = min(len(a), len(b))
    return a[:shorter] == b[:shorter]


def employers_named(sentence: str, facts: list[SourceFact]) -> tuple[set[str], set[str]]:
    """The employers of the sources that a sentence names, and those of them it names as
    the place of the work rather than in passing. A name must start with a capital, since
    one such as "Target" may also be a word."""
    names = set().union(*(name_forms(fact.employer) for fact in facts if fact.employer))
    named, placed = set(), set()
    for name in names:
        for found in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", sentence, re.IGNORECASE):
            if found.group()[0].islower() and not name[0].islower():
                continue
            named.add(name)
            if not PASSING_RE.search(sentence[:found.start()]):
                placed.add(name)
    return named, placed


# The start of a letter sentence that only places the work: "At Fabrikam, as an Analyst, I ...".
LEAD_RE = re.compile(
    r"At [^,]+(?:, (?:Inc|Ltd|LLC|Corp)\b\.?)?,\s+(?:(?:working )?as (?:an? |the |their )?[^,]+,\s+)?"
    r"(?=I\b)")


def split_lead(sentence: str, facts: list[SourceFact]) -> tuple[str, str]:
    """The start of a sentence that places its work at an employer of the sources, or "",
    and the rest."""
    lead = LEAD_RE.match(sentence)
    if not lead or not employers_named(lead.group(), facts)[1]:
        return "", sentence
    return lead.group(), sentence[lead.end():]


def employers_at(sentence: str, facts: list[SourceFact]) -> set[str]:
    """The employers of the sources that a sentence names after "at"."""
    return {name for name in employers_named(sentence, facts)[1]
            if re.search(rf"\bat {re.escape(name)}(?!\w)", sentence, re.IGNORECASE)}
