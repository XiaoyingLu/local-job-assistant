"""What a posting asks of the applicant, and which source lines back it.

The model reads the requirements from the posting and chooses among numbered source lines. The
app checks that the words are the posting's own and the lines exist, and applies the rules that
do not depend on the model (settle). There is no score.
"""
import json
import math
import re
from dataclasses import dataclass
from backend.app import ollama_client
from backend.app.config import settings
from backend.app.matching import canonical, key_set
from backend.app.sentence_checks import split_sentences
from backend.app.services import BULLET_START_RE, terms
from backend.app.short_letters import EDUCATION_SECTION_RE
from backend.app.source_facts import SourceFact, source_facts

SHOWN = "shown"
RELATED = "related"
NOT_SHOWN = "not_shown"
CHECK = "check"  # for the user to check: a source line rarely settles it
RESULTS = (SHOWN, RELATED, NOT_SHOWN, CHECK)
LONG_LINE = 300  # characters
MAX_LINES = 3  # cited for one requirement
MAX_PICKED = 40  # lines of a posting; a model may otherwise repeat numbers without end
MAX_ANSWER = 3000  # tokens
CONTEXT = 8192  # tokens; Ollama's own default would cut off a long posting


@dataclass(frozen=True)
class Requirement:
    words: str  # exactly as in the posting
    nice_to_have: bool = False
    attitude: bool = False  # asks only for a trait or wish, which no source line settles
    tools: tuple[str, ...] = ()  # those the model named, all of them in words


@dataclass(frozen=True)
class Line:
    """A source line as the model reads it and the user sees it."""
    fact: SourceFact
    skills: tuple[str, ...] = ()  # those listed with a record

    @property
    def study(self) -> bool:
        return bool(self.fact.qualifiers)

    @property
    def is_list(self) -> bool:
        """A list of skills, which names tools without saying what was done with them."""
        return self.fact.record_id is None and bool(SKILLS_SECTION_RE.search(self.fact.section))

    @property
    def is_education(self) -> bool:
        return self.fact.record_id is None and bool(
            EDUCATION_SECTION_RE.search(self.fact.section))

    @property
    def shown_text(self) -> str:
        return self.fact.text + (f" (Skills: {', '.join(self.skills)})" if self.skills else "")


SKILLS_SECTION_RE = re.compile(r"\b(?:skills|technologies|tools|languages|stack)\b", re.IGNORECASE)


def source_lines(resume_text: str, evidence: list[dict]) -> list[Line]:
    """Every source line that says something about the user. Their name, contact details and the
    bare section headings are left out."""
    skills = {item["id"]: tuple(item["skills"]) for item in evidence}
    return [Line(fact, skills.get(fact.record_id, ())) for fact in source_facts(resume_text, evidence)
            if fact.record_id is not None or fact.section and fact.text != fact.section]


# --- Asking the model ------------------------------------------------------------------

class Model:
    """The drafting model, which chose source lines better than the analysis model in tuning."""

    def answer(self, prompt: str, schema: dict) -> str:
        """JSON as the schema asks."""
        return self.chat(prompt, format=schema, options={"num_predict": MAX_ANSWER})[
            "message"]["content"]

    def yes(self, prompt: str) -> float:
        """How likely the model is to answer yes to a yes-or-no question."""
        reply = self.chat(prompt, logprobs=True, top_logprobs=20, options={"num_predict": 1})
        likely = {"yes": 0.0, "no": 0.0}
        for token in (reply.get("logprobs") or [{}])[0].get("top_logprobs") or []:
            word = token["token"].strip().lower()
            if word in likely:
                likely[word] += math.exp(token["logprob"])
        if not any(likely.values()):
            raise RuntimeError("The model gave no yes or no; its probabilities need Ollama 0.12.11")
        return likely["yes"] / sum(likely.values())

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

KIND_SCHEMA = {
    "type": "object", "required": ["items"], "properties": {"items": {
        "type": "array", "maxItems": 2 * MAX_PICKED, "items": {
            "type": "object", "required": ["line", "kind", "tools"], "properties": {
                "line": {"type": "integer"},
                "kind": {"type": "string", "enum": ["ability", "attitude", "condition"]},
                "tools": {"type": "array", "maxItems": 20, "items": {"type": "string"}}}}}}}

KIND_PROMPT = """These numbered lines are the requirements of a job posting. For every line give:
- line: its number
- kind:
  - "attitude": it asks only for a wish, interest or character trait, such as curiosity, passion,
    humility or comfort with change
  - "condition": a place, office days, travel, work permit, working hours or start date
  - "ability": everything else, such as a skill, knowledge, experience, a degree or communication,
    also when the line adds a trait to it
- tools: the software products and programming languages it names, such as "Figma" or "PHP". Never
  a field, an industry or a kind of work. [] if it names none.

LINES:
{lines}
"""

MATCH_SCHEMA = {
    "type": "object", "required": ["lines", "result"], "properties": {
        "lines": {"type": "array", "maxItems": MAX_LINES, "items": {"type": "integer"}},
        "result": {"type": "string", "enum": [SHOWN, RELATED, NOT_SHOWN]}}}

MATCH_PROMPT = """You compare one requirement of a job posting with the numbered lines of an applicant's resume and
records.

SOURCE LINES:
{lines}

Answer with:
- lines: the numbers of at most 3 lines that a fair reader would point to for this requirement, the
  best first. [] if there are none.
- result:
  - "shown": a fair reader would agree that the applicant has done or has this. The line need not use
    the same words: "a degree in a technical field" is shown by "BSc Physics", "good written
    communication" by "Wrote the user manual", "experience in retail" by work for a shop.
  - "related": the lines come close, but the requirement asks for a higher level, a larger scale, a
    special method or another tool than they show: "expert in Excel" with "Kept a list in Excel",
    "experience with Looker" with "Built charts in Metabase".
  - "not_shown": no line is about this. A shared general word such as "team" or "customer" is not
    enough: "experience in sales" is not shown by "Answered customer emails".

REQUIREMENT:
{requirement}
"""

# The model calls too much shown. Asked again about its own lines alone, how sure it is tells
# most of the wrong ones from the right ones.
PROOF_PROMPT = """A hiring manager compares one requirement of a job posting with lines from an applicant's resume.

LINES:
{lines}

REQUIREMENT: {requirement}

Do these lines by themselves prove that the applicant meets the whole requirement, at the level, in the
field and with the audience it names? Answer with one word, yes or no."""
# Chosen on the tuning pairs of issue #105. Low, since the model seldom calls anything proven.
SHOWN_FROM = 0.06


def flat(text: str) -> str:
    return " ".join(text.split())


@dataclass
class PostingLine:
    text: str
    list_number: int | None = None  # the list of the posting it is an item of


def posting_lines(description: str) -> list[PostingLine]:
    """The lines of a posting; a long paragraph gives one for each sentence, and a line such as
    "one or more of these areas:" keeps the lists below it."""
    lines: list[PostingLine] = []
    posting, lists, in_list = flat(description), 0, False
    for raw in description.splitlines():
        text = flat(raw).strip(" -•*·")
        if not text:
            continue
        item = bool(BULLET_START_RE.match(raw))
        lists += item and not in_list
        last = lines[-1].text if lines else ""
        if (last and not is_posting_heading(last) and SUBLIST_RE.match(text)
                and (last.endswith(":") or SUBLIST_RE.search(last)) and f"{last} {text}" in posting):
            lines[-1].text += f" {text}"
            continue
        in_list = item
        parts = split_sentences(text) if len(text) > LONG_LINE and not item else [text]
        lines += [PostingLine(part, lists if item else None) for part in parts]
    return lines


def picked_lines(lines: dict[int, PostingLine], picked: list[int]) -> list[int]:
    """The lines the model picked, with what it overlooked: the rest of a list it picked most
    of, and the place of work."""
    chosen = set(picked)
    for number in {lines[n].list_number for n in picked} - {None}:
        items = [n for n, line in lines.items() if line.list_number == number]
        if 2 * len(chosen.intersection(items)) > len(items):
            chosen.update(items)
    chosen.update(n for n, line in lines.items() if PLACE_RE.search(line.text))
    return [n for n in sorted(chosen) if not is_posting_heading(lines[n].text)]


SUBLIST_RE = re.compile(r"(?:^|(?<=: ))[A-Z][\w/& -]{1,25}: (?=\w)")


LIST_HEADING_RE = re.compile(
    r"(?:(?:role|job|key|basic|minimum|preferred) )?(?:requirements|qualifications|skills|experience)|"
    r"nice[- ]to[- ]haves?(?: \w+)?|extra credit|bonus(?: points)?", re.IGNORECASE)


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
    chosen = {n: lines[n].text for n in picked_lines(
        lines, [*whole_numbers(picked["required"], lines), *nice])}
    if not chosen:
        return []
    nice_lists = {lines[n].list_number for n in nice} - {None}
    parts = dict(enumerate(((number, part) for number, text in chosen.items()
                            for part in split_requirement(text)), 1))
    data = answered(model.answer(KIND_PROMPT.format(lines=numbered(
        {n: words for n, (_, words) in parts.items()})), KIND_SCHEMA), "items")
    # A line the model says nothing about is an ability, which is compared with the sources.
    said = {item["line"]: item for item in data["items"]}
    return [Requirement(
        words, number in nice or lines[number].list_number in nice_lists,
        said.get(n, {}).get("kind") == "attitude",
        tuple(tool for tool in said.get(n, {}).get("tools", ()) if tool[:1].isupper() and tool in words))
        for n, (number, words) in parts.items()]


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


def match(requirement: Requirement, lines: list[Line], model: Model = MODEL) -> dict:
    """The result of one requirement, with the source lines for it."""
    if requirement.attitude:
        return as_dict(requirement, CHECK, [])
    data = answered(model.answer(MATCH_PROMPT.format(
        lines=listed(lines), requirement=requirement.words), MATCH_SCHEMA), "result")
    cited = [lines[n - 1] for n in whole_numbers(data.get("lines"), range(1, len(lines) + 1))
             ][:MAX_LINES]
    result = settle(requirement, data["result"], cited)
    if result == SHOWN and needs_proof(requirement.words, cited):
        proof = PROOF_PROMPT.format(
            lines=listed(cited), requirement=without_praise(requirement.words))
        if model.yes(proof) < SHOWN_FROM:
            result = RELATED
    return as_dict(requirement, result, [] if result == NOT_SHOWN else cited)


def as_dict(requirement: Requirement, result: str, cited: list[Line]) -> dict:
    return {"words": requirement.words, "nice_to_have": requirement.nice_to_have, "result": result,
            "lines": [{**line.fact.as_dict(), "label": line.fact.label} for line in cited]}


PRAISE_RE = re.compile(
    r"\b(?:great|excellent|strong|superior|outstanding|exceptional|good|solid) (?=\w)|"
    r",? (?:along |together )?with an? (?:passion|enthusiasm|love|desire) for\b.*", re.IGNORECASE)


def without_praise(words: str) -> str:
    """A requirement without what no line proves: praise for a skill, and a trait added to it."""
    return PRAISE_RE.sub("", words)


COMMUNICATION_RE = re.compile(
    r"(?:(?:oral|verbal|spoken|written|interpersonal|and|or|both|/|&|,) ?)*communication"
    r"(?:,? (?:and|&) (?:interpersonal|presentation))? skills?"
    r"(?: \(?(?:oral|verbal|spoken|written|and|or|both|&|,| )+\)?)?\.?",
    re.IGNORECASE)


def needs_proof(words: str, cited: list[Line]) -> bool:
    """Whether the model is asked again before a requirement is shown. Not for a degree, which
    the app compares itself, nor for communication alone, which names no level, field or
    audience to prove: a line that describes doing it is enough."""
    return not (has_degree(words, cited) or COMMUNICATION_RE.fullmatch(without_praise(words)))


def listed(lines: list[Line]) -> str:
    return numbered({n: described(line) for n, line in enumerate(lines, 1)})


def described(line: Line) -> str:
    fact = line.fact
    where = "list of skills" if line.is_list else fact.label or ", ".join(
        part for part in (fact.title, fact.employer) if part) or fact.section.capitalize()
    return f"{flat(line.shown_text)} ({where})"


def fit(description: str, resume_text: str, evidence: list[dict], model: Model = MODEL) -> list[dict]:
    lines = source_lines(resume_text, evidence)
    return [match(requirement, lines, model)
            for requirement in read_requirements(description, model)]


# --- What the app checks itself --------------------------------------------------------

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


def asks_for_check(words: str) -> bool:
    """Whether the requirement is one that no source line can settle, whatever the model says."""
    return bool(YEARS_RE.search(words) or CONDITION_RE.search(words))


# The place and days of work often stand outside the lists, where the model overlooks them.
PLACE_RE = re.compile(
    r"\b(?:role|position|job|candidates?|you)\b.{0,40}\b(?:based|located) (?:in|at)\b|"
    r"^[\w ]{0,20}\blocations?:|"
    r"\bdays (?:a|per|each|in the|in) (?:week|office|person)\b.*|\b(?:days?)\b.{0,60}\bin the office\b|"
    r"\bin the office\b.{0,60}\bdays?\b|\b(?:eligib\w+|authori[sz]\w+|right) to work\b", re.IGNORECASE)


EXPERIENCE_RE = re.compile(
    r"\b(?:experienced?|background|track record|worked|proficien\w+|expert\w*)\b", re.IGNORECASE)
ALTERNATIVES_RE = re.compile(
    r"\bor\b|\be\.?g\b|\bsuch as\b|\blike\b|\betc\b|\bsimilar\b|\balike\b|/|\bany of\b",
    re.IGNORECASE)
# Capitals that name no tool.
NO_TOOLS = frozenset(
    "saas b2b b2c poc pocs rfp rfps rfi se sa pm kpi kpis cto ceo cfo cio smb smbs gtm fp&a r&d "
    "bs ms ba ma bsc msc phd mba us usa uk eu it hr qa ux ui cx ai ml i a ii iii api apis "
    "etl bi crm emea apac tv pr".split())
TOOL_SHAPE_RE = re.compile(
    r"(?<![\w.&])(?:[A-Za-z]*[a-z][A-Z]\w*|[A-Z][A-Z0-9&]+s?|[A-Za-z]+(?:\+\+|#)|R|C)(?![\w&+#]|\.\w)")
# Makers whose name is often left out.
VENDORS = frozenset("apache google microsoft amazon aws azure adobe ms".split())


DEGREE_RE = re.compile(
    r"\bdegree\b|\b(?:bachelor|master)(?:'s|s)?\b|\b(?:B\.? ?(?:S|A|Sc|Eng)|M\.? ?(?:S|A|Sc|Eng))\b(?!\w)|"
    r"\bPh\.? ?D\b")


def has_degree(words: str, cited: list[Line]) -> bool:
    """Whether a requirement for a degree is met by an education line that names one. A
    diploma or certificate is not one."""
    return bool(DEGREE_RE.search(words)) and any(
        line.is_education and DEGREE_RE.search(line.fact.text) for line in cited)


def tools_named(requirement: Requirement) -> list[str]:
    """The tools a requirement names: those the model saw, and those their spelling shows."""
    shaped = TOOL_SHAPE_RE.findall(requirement.words)
    return [tool for tool in dict.fromkeys((*requirement.tools, *shaped))
            if tool.lower() not in NO_TOOLS]


def names_tool(line: Line, tool: str) -> bool:
    text = line.shown_text
    if len(tool) == 1:  # terms() leaves out single letters
        return bool(re.search(rf"(?<![\w.]){re.escape(tool)}(?![\w+#]|\.\w)", text))
    keys = key_set(text, terms(text))
    if canonical(tool) in keys:
        return True
    wanted = {canonical(word) for word in terms(tool) if word not in VENDORS}
    return bool(wanted) and wanted <= keys


def settle(requirement: Requirement, proposed: str, cited: list[Line]) -> str:
    """The result after the rules that hold whatever the model answered."""
    words = requirement.words
    if requirement.attitude or asks_for_check(words):
        return CHECK
    if not cited or proposed == NOT_SHOWN:
        return NOT_SHOWN
    if proposed == RELATED:
        return RELATED
    if tools := tools_named(requirement):
        named = [any(names_tool(line, tool) for line in cited) for tool in tools]
        if not (any if ALTERNATIVES_RE.search(words) else all)(named):
            return RELATED
    if DEGREE_RE.search(words):
        return SHOWN if has_degree(words, cited) else RELATED
    if EXPERIENCE_RE.search(words) and all(
            line.study or line.is_list or line.is_education for line in cited):
        return RELATED
    return SHOWN
