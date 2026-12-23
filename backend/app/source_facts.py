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

    def as_dict(self) -> dict:
        return {"type": "resume" if self.record_id is None else "evidence",
                "record_id": self.record_id, "text": self.text, "employer": self.employer}


# Resume sections whose lines belong to no employer, when not written in capitals.
SECTION_RE = re.compile(
    r"^(?:(?:technical |professional |side |personal |work )?"
    r"(?:summary|profile|skills|education|projects|certifications|certificates|languages|"
    r"interests|awards|publications|coursework|volunteering|experience|employment))\s*(?::|$)",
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
            if not is_heading(line) and ":" in line:
                facts.append(SourceFact(line))
        elif "@" in line:
            close_header()
        elif (len(line.split()) <= 12 and not line.endswith(".") and not action_verbs(line)
              and not any(line.startswith(b) for b in bullets)):
            header.append(line)
        else:
            close_header()
            facts.append(SourceFact(line, employer))
    close_header()
    return facts + [SourceFact(e["content"], (e["company"] or "").strip(), e["id"])
                    for e in evidence]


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
