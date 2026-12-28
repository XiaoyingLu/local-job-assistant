"""The checklist of a job: what the posting asks of the applicant, and source lines that may help.

The model finds the requirements in the posting and picks among numbered source lines. The app
takes the words from the posting and the lines from the sources, never the model's wording.
Whether the user meets a requirement is for the user to say: a labelled test showed that the
model does not judge it well enough (issue #107).
"""
import hashlib
import json
import re
from dataclasses import dataclass
from backend.app import ollama_client
from backend.app.config import settings
from backend.app.sentence_checks import split_sentences
from backend.app.services import BULLET_START_RE
from backend.app.source_facts import SourceFact, source_facts

LONG_LINE = 300  # characters
MAX_LINES = 3  # suggested for one requirement
MAX_PICKED = 40  # lines of a posting; a model may otherwise repeat numbers without end
MAX_ANSWER = 3000  # tokens
CONTEXT = 8192  # tokens; Ollama's own default would cut off a long posting


@dataclass(frozen=True)
class Requirement:
    words: str  # exactly as in the posting
    nice_to_have: bool = False


@dataclass(frozen=True)
class Line:
    """A source line as the model reads it and the user sees it."""
    fact: SourceFact
    skills: tuple[str, ...] = ()  # those listed with a record

    @property
    def is_list(self) -> bool:
        """A list of skills, which names tools without saying what was done with them."""
        return self.fact.record_id is None and bool(SKILLS_SECTION_RE.search(self.fact.section))

    @property
    def shown_text(self) -> str:
        return self.fact.text + (f" (Skills: {', '.join(self.skills)})" if self.skills else "")


SKILLS_SECTION_RE = re.compile(r"\b(?:skills|technologies|tools|languages|stack)\b", re.IGNORECASE)


def source_lines(resume_text: str, evidence: list[dict]) -> list[Line]:
    """Every source line that says something about the user. Their name, contact details and the
    bare section headings are left out."""
    skills = {item["id"]: tuple(item["skills"]) for item in evidence}
    return [Line(fact, skills.get(fact.record_id, ())) for fact in source_facts(resume_text, evidence)
            if fact.record_id is not None
            or (fact.section or fact.employer) and fact.text != fact.section]


# --- Asking the model ------------------------------------------------------------------

class Model:
    """The drafting model, which chose source lines better than the analysis model in tuning."""

    def answer(self, prompt: str, schema: dict) -> str:
        """JSON as the schema asks."""
        return self.chat(prompt, format=schema, options={"num_predict": MAX_ANSWER})[
            "message"]["content"]

    def chat(self, prompt: str, options: dict, **request) -> dict:
        return ollama_client.chat({
            "model": settings.model_for("tailor"), "think": False,
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_ctx": CONTEXT, **options}, **request})


MODEL = Model()


def answered(raw: str, key: str) -> dict:
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and key in data:
            return data
    except json.JSONDecodeError:
        pass
    raise RuntimeError(f"Invalid fit JSON: {raw[:300]}")


PICK_SCHEMA = {
    "type": "object", "required": ["required", "nice_to_have"], "properties": {
        "required": {"type": "array", "maxItems": MAX_PICKED, "items": {"type": "integer"}},
        "nice_to_have": {"type": "array", "maxItems": MAX_PICKED, "items": {"type": "integer"}}}}

PICK_PROMPT = """Below is a job posting with numbered lines. Find the lines that say what the applicant must
have, be or be able to do.

These count:
- Every line of the lists of requirements, often under a heading such as "Requirements", "Who you
  are" or "What we're looking for", also when it asks for an attitude.
- Every line of the lists of extras, such as "Nice to have", "Extra credit" or "Bonus".
- Any line elsewhere with a condition for the applicant: the city or office to work from, days in
  the office, travel, the right to work, a degree, years of experience.

These do not count: headings, what the company does, what the applicant will do in the job
("What you'll do", "Responsibilities"), values, benefits, pay, the hiring process, privacy and
equal opportunity. Only if the posting has no list of requirements at all, the lines about what
the applicant will do count instead.

Answer with the numbers of the lines:
- required: those the applicant must meet
- nice_to_have: those that are a plus, preferred or optional

JOB POSTING:
{posting}
"""

MATCH_SCHEMA = {
    "type": "object", "required": ["lines"], "properties": {
        "lines": {"type": "array", "maxItems": MAX_LINES, "items": {"type": "integer"}}}}

MATCH_PROMPT = """An applicant goes through the requirements of a job posting. Find the lines of their resume and
records that they could mention for one requirement.

SOURCE LINES:
{lines}

Answer with lines: the numbers of at most 3 lines, the best first.
- A line need not use the same words: "BSc Physics" helps with "a degree in a technical field",
  "Wrote the user manual" with "good written communication", work for a shop with "experience in
  retail".
- A line that shows a part of the requirement, a lower level or a similar tool helps too.
- A shared general word such as "team" or "customer" is not enough: "Answered customer emails"
  does not help with "experience in sales".
- Give fewer than 3 lines, or [], rather than one that is not about the requirement. For a pure
  wish or trait, such as curiosity or passion, give [].

REQUIREMENT:
{requirement}
"""


def flat(text: str) -> str:
    return " ".join(text.split())


@dataclass
class PostingLine:
    text: str
    list_number: int | None = None  # the list of the posting it is an item of
    heading: str = ""  # of that list, when it says that the items are requirements


def posting_lines(description: str) -> list[PostingLine]:
    """The lines of a posting; a long paragraph gives one for each sentence, and a line such as
    "one or more of these areas:" keeps the lists below it."""
    lines: list[PostingLine] = []
    posting, lists, in_list, heading = flat(description), 0, False, ""
    for raw in description.splitlines():
        text = flat(raw).strip(" -•*·")
        if not text:
            continue
        item = bool(BULLET_START_RE.match(raw))
        last = lines[-1].text if lines else ""
        if item and not in_list:
            lists += 1
            heading = last if LIST_HEADING_RE.fullmatch(last) else ""
        if (last and not is_posting_heading(last) and SUBLIST_RE.match(text)
                and (last.endswith(":") or SUBLIST_RE.search(last)) and f"{last} {text}" in posting):
            lines[-1].text += f" {text}"
            continue
        in_list = item
        parts = split_sentences(text) if len(text) > LONG_LINE and not item else [text]
        lines += [PostingLine(part, lists, heading) if item else PostingLine(part) for part in parts]
    return lines


def picked_lines(lines: dict[int, PostingLine], picked: list[int]) -> list[int]:
    """The lines the model picked, with what it overlooked: a list with a heading such as
    "Requirements", the rest of a list it picked most of, and the place of work."""
    chosen = set(picked)
    for number in {lines[n].list_number for n in picked} - {None}:
        items = [n for n, line in lines.items() if line.list_number == number]
        if 2 * len(chosen.intersection(items)) > len(items):
            chosen.update(items)
    chosen.update(n for n, line in lines.items() if line.heading or PLACE_RE.search(line.text))
    return [n for n in sorted(chosen) if not is_posting_heading(lines[n].text)]


SUBLIST_RE = re.compile(r"(?:^|(?<=: ))[A-Z][\w/& -]{1,25}: (?=\w)")


NICE = r"nice[- ]to[- ]haves?(?: \w+)?|extra credit|bonus(?: points)?"
LIST_HEADING_RE = re.compile(
    r"(?:(?:(?:role|job|key|basic|minimum|preferred) )?(?:requirements|qualifications|skills|experience)|"
    rf"{NICE}):?", re.IGNORECASE)


def is_posting_heading(line: str) -> bool:
    return (bool(LIST_HEADING_RE.fullmatch(line)) or line.isupper()
            or line.endswith((":", "?")) and len(line.split()) <= 7)


def numbered(lines: dict[int, str]) -> str:
    return "\n".join(f"[{number}] {text}" for number, text in lines.items())


def read_requirements(description: str, model: Model = MODEL) -> list[Requirement]:
    """What the posting asks for, in its own words and order."""
    lines = dict(enumerate(posting_lines(description), 1))
    picked = answered(model.answer(PICK_PROMPT.format(posting=numbered(
        {n: line.text for n, line in lines.items()})), PICK_SCHEMA), "required")
    nice = whole_numbers(picked.get("nice_to_have"), lines)
    required = whole_numbers(picked["required"], lines)
    chosen = {n: lines[n].text for n in picked_lines(lines, [*required, *nice])}
    if not chosen:
        return []
    # What the model did not pick itself goes with its list, if that holds only extras.
    nice_lists = {lines[n].list_number for n in nice} - {lines[n].list_number for n in required} - {None}
    found: dict[str, Requirement] = {}
    for number, text in chosen.items():
        line = lines[number]
        is_nice = (number in nice or line.list_number in nice_lists
                   or bool(re.match(NICE, line.heading, re.IGNORECASE)))
        for words in split_requirement(text):
            found.setdefault(words, Requirement(words, is_nice))
    return list(found.values())


# Where a line goes on to something that is checked by itself.
SPLIT_RE = re.compile(
    r"; (?=[A-Z])|"
    r",? (?:and|with) (?=(?:(?:you )?have )?(?:at least|a minimum of|over|\d+\+?) ?[\w-]* ?years?\b)|"
    r",? and (?=(?:you )?(?:have |are )?(?:experienced? (?:with|in|working|using)|proficien\w+ |"
    r"fluen\w+ |familiar\w* |knowledge of |an understanding of ))", re.IGNORECASE)


def split_requirement(text: str) -> list[str]:
    return [part for piece in SPLIT_RE.split(text) if (part := piece.strip(" ,;"))]


def whole_numbers(value, allowed) -> list[int]:
    return [n for n in dict.fromkeys(value if isinstance(value, list) else []) if n in allowed]


def lines_for(requirement: Requirement, lines: list[Line], model: Model = MODEL) -> list[Line]:
    """The source lines the user could mention, at most MAX_LINES, the best first."""
    if not lines or no_line_settles(requirement.words):
        return []
    data = answered(model.answer(MATCH_PROMPT.format(
        lines=listed(lines), requirement=requirement.words), MATCH_SCHEMA), "lines")
    return [lines[n - 1] for n in whole_numbers(data["lines"], range(1, len(lines) + 1))][:MAX_LINES]


def listed(lines: list[Line]) -> str:
    return numbered({n: described(line) for n, line in enumerate(lines, 1)})


def described(line: Line) -> str:
    fact = line.fact
    where = "list of skills" if line.is_list else fact.label or ", ".join(
        part for part in (fact.title, fact.employer) if part) or fact.section.capitalize()
    return f"{flat(line.shown_text)} ({where})"


def make_checklist(description: str, resume_text: str, evidence: list[dict],
                   model: Model = MODEL) -> dict:
    lines = source_lines(resume_text, evidence)
    return {"sources": fingerprint(lines), "requirements": [
        {"words": requirement.words, "nice_to_have": requirement.nice_to_have,
         "lines": [as_dict(line) for line in lines_for(requirement, lines, model)]}
        for requirement in read_requirements(description, model)]}


def as_dict(line: Line) -> dict:
    return {**line.fact.as_dict(), "label": line.fact.label}


def fingerprint(lines: list[Line]) -> str:
    return hashlib.sha256(json.dumps([[as_dict(line), line.skills] for line in lines]).encode()
                          ).hexdigest()


def checklist_now(saved: dict, marks: dict[str, str], resume_text: str, evidence: list[dict]) -> dict:
    """A saved checklist with the user's marks. Lines that are no longer in the sources as they
    were are left out."""
    lines = source_lines(resume_text, evidence)
    current = [as_dict(line) for line in lines]
    return {"sources_changed": saved["sources"] != fingerprint(lines), "requirements": [
        {**item, "lines": [line for line in item["lines"] if line in current],
         "mark": marks.get(item["words"])} for item in saved["requirements"]]}


# --- What no source line settles --------------------------------------------------------

NUMBER = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
YEARS_RE = re.compile(
    rf"\b{NUMBER}\s*\+?(?:\s*(?:-|–|to)\s*{NUMBER}\s*\+?)?\s*(?:or more )?(?:years?|yrs?)\b", re.IGNORECASE)
CONDITION_RE = re.compile(
    r"\b(?:eligib\w+|authori[sz]\w+|right|permit|permitted) to work\b|\bwork (?:permit|authori[sz]ation)\b|"
    r"\bvisas?\b|\bvisa sponsorship\b|\bsecurity clearance\b|"
    r"\b(?:able|willing\w*|ability|required?) (?:and able )?to travel\b|"
    r"\btravel (?:is )?(?:required|up to|occasionally)\b|"
    r"\b(?:based|located|reside|living|relocate) (?:in|to|at)\b|\blocations?:|"
    r"\bdays (?:a|per|each|in the|in) (?:week|office|person)\b|\bin[- ](?:the )?office\b.*\bdays?\b|"
    r"\bon-?site\b|\bhybrid (?:work\w*|role|model|schedule)\b|"
    r"\b(?:evenings?|weekends?|shifts?|overtime)\b|\bstart date\b|\bnotice period\b", re.IGNORECASE)


def no_line_settles(words: str) -> bool:
    """Whether it asks for years, a permit, a place or hours, which a source line rarely settles."""
    return bool(YEARS_RE.search(words) or CONDITION_RE.search(words))


# The place and days of work often stand outside the lists, where the model overlooks them.
PLACE_RE = re.compile(
    r"\b(?:role|position|job|candidates?|you)\b.{0,40}\b(?:based|located) (?:in|at)\b|"
    r"^[\w ]{0,20}\blocations?:|"
    r"\bdays (?:a|per|each|in the|in) (?:week|office|person)\b.*|\b(?:days?)\b.{0,60}\bin the office\b|"
    r"\bin the office\b.{0,60}\bdays?\b|\b(?:eligib\w+|authori[sz]\w+|right) to work\b", re.IGNORECASE)
