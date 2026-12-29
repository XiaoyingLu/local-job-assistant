from datetime import date
from typing import Annotated, Literal
from urllib.parse import urlsplit
from backend.app.posting_text import clean_line
from pydantic import (
    AfterValidator, BaseModel, Field, ConfigDict, StringConstraints, model_validator
)

KindOfRole = Literal["solutions_engineer", "data_analyst", "software_engineer", "other"]
ApplicationStatus = Literal["saved", "applied", "interviewing", "offer", "rejected", "withdrawn"]

def web_address(link: str) -> str:
    """The link, if it is empty or safe to open from the page: no "javascript:" or "file:"."""
    if link:
        parts = urlsplit(link)
        if parts.scheme not in ("http", "https") or not parts.hostname or not all(
                c.isprintable() and not c.isspace() for c in link):
            raise ValueError("Enter a full web address that starts with http:// or https://")
    return link

DESCRIPTION_MIN = 30
LOCATION_MAX = 160
Link = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000),
                 AfterValidator(web_address)]
Location = Annotated[str, StringConstraints(strip_whitespace=True, max_length=LOCATION_MAX)]

class JobLink(BaseModel):
    """The link of a posting to import. What it may be is checked where it is read."""
    link: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]

class PostingText(BaseModel):
    """The text of a posting, copied from its page."""
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=DESCRIPTION_MIN)]

COMPANY_MAX = 160

class CompanyLink(JobLink):
    """The link of a board to watch, or of one of its postings."""

class CompanyName(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=COMPANY_MAX)

def with_a_word(text: str) -> str:
    text = clean_line(text)
    if not any(c.isalnum() for c in text):
        raise ValueError("Enter at least one word")
    return text

SearchWords = Annotated[str, StringConstraints(max_length=200), AfterValidator(with_a_word)]
Country = Annotated[str, StringConstraints(max_length=100), AfterValidator(with_a_word)]

class SearchCreate(BaseModel):
    """What to look up on Himalayas."""
    model_config = ConfigDict(extra="forbid")
    words: SearchWords
    country: Country
    worldwide: bool = True  # whether jobs open worldwide count too
    all_titles: bool = False  # whether postings are listed whose title lacks some of the words

class SearchChange(SearchCreate):
    """Only what is given is changed."""
    words: SearchWords = ""
    country: Country = ""
    paused: bool = False

FilterTerms = Annotated[list[Annotated[str, StringConstraints(max_length=2000)]],
                        Field(max_length=1000)]

class PostingFilters(BaseModel):
    """What hides found postings. An empty list hides nothing."""
    model_config = ConfigDict(extra="forbid")
    title_includes: FilterTerms = []
    title_excludes: FilterTerms = []
    places: FilterTerms = []
    remote_counts: bool = False  # whether a remote posting passes the filter on places

class PostingFiltersChange(PostingFilters):
    """Only the filters that are given are changed."""

class JobCreate(BaseModel):
    title: str = "Target role"
    company: str = ""
    description: str = Field(min_length=DESCRIPTION_MIN)
    link: Link = ""
    location: Location = ""
    # May be left out when saving; drafting asks for it.
    kind_of_role: KindOfRole | None = None

class JobUpdate(BaseModel):
    """The fields to change; one that is left out stays as it is. The defaults are never
    saved. "" clears a text and null clears a date."""
    model_config = ConfigDict(str_strip_whitespace=True)
    kind_of_role: KindOfRole = "other"
    status: ApplicationStatus = "saved"
    link: Link = ""
    location: Location = ""
    notes: str = Field(default="", max_length=20000)
    date_applied: date | None = None
    follow_up_date: date | None = None

    @model_validator(mode="after")
    def names_a_field(self):
        if not self.model_fields_set:
            raise ValueError("Give at least one field to change")
        return self

class HeadlineInput(BaseModel):
    """The focus terms the user approves for one job; none removes them."""
    terms: list[str] = Field(max_length=20)

class ChangeReasonInput(BaseModel):
    """The user's reason for changing role. An empty one removes the saved text."""
    model_config = ConfigDict(str_strip_whitespace=True)
    reason: str = Field(max_length=2000)

class ExperienceItemInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    category: str = Field(min_length=2, max_length=80)
    content: str = Field(min_length=10, max_length=5000)
    skills: list[str] = Field(default_factory=list)
    company: str = Field(default="", max_length=160)
    project: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=160)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    evidence_note: str = Field(default="", max_length=2000)
    verified: bool = False

class ProfileInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(default="", max_length=160)
    headline: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=60)
    location: str = Field(default="", max_length=160)
    links: list[str] = Field(default_factory=list, max_length=10)
    education: str = Field(default="", max_length=3000)

class PositionInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    company: str = Field(min_length=1, max_length=160)
    title: str = Field(min_length=1, max_length=160)
    location: str = Field(default="", max_length=160)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    sort_order: int = 0

class ExportBullet(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    text: str = Field(max_length=2000)
    position_id: int | None = None

class ExportRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    summary: str = Field(default="", max_length=5000)
    # Plain strings are accepted for compatibility and go under Selected Highlights.
    bullets: list[str | ExportBullet] = Field(default_factory=list, max_length=100)
    keywords: list[str] = Field(default_factory=list, max_length=200)
    template: Literal["classic", "compact", "highlights"] = "highlights"
    include_contact: bool = True

class ProfileImport(BaseModel):
    profile: ProfileInput = Field(default_factory=ProfileInput)
    positions: list[PositionInput] = Field(default_factory=list, max_length=50)

class EvalCaseCapture(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    draft: dict | None = None
    letter: dict | None = None
    forbidden_terms: list[str] = Field(default_factory=list, max_length=50)
    gap_terms: list[str] = Field(default_factory=list, max_length=50)
    # Words accurate for you that no source states: flagging them is a false flag.
    allowed_terms: list[str] = Field(default_factory=list, max_length=50)

class SourceFactInput(BaseModel):
    """A source fact as the API returned it."""
    record_id: int | None = None
    text: str
    employer: str = ""

class SentenceInput(BaseModel):
    """One sentence, with the draft or letter it is in and the source fact shown for it."""
    draft: dict | None = None
    letter: dict | None = None
    sentence: str = Field(min_length=1)
    source: SourceFactInput | None = None

class WordConfirmationInput(SentenceInput):
    """A flagged word of one sentence."""
    word: str = Field(min_length=1, max_length=200)

class ResumeLineInput(BaseModel):
    """A new text for a resume line, given as the source fact the API returned."""
    source: SourceFactInput
    new_text: str = Field(max_length=5000)

class ReviseInput(BaseModel):
    """One change to a draft or letter, at a place counted from 0 as the checks returned it."""
    draft: dict | None = None
    letter: dict | None = None
    action: Literal["replace", "source_wording", "add", "move", "add_line"]
    part: Literal["summary", "bullet", "paragraph"]
    index: int = Field(default=0, ge=0)  # which bullet or paragraph
    # None for the whole passage, or to add a new paragraph after this one.
    sentence: int | None = Field(default=None, ge=0)
    text: str = Field(default="", max_length=5000)
    source: SourceFactInput | None = None  # the source shown, for source_wording and add_line

class JudgeInput(BaseModel):
    """A draft or a letter, as it was last checked."""
    draft: dict | None = None
    letter: dict | None = None

class DraftRecheck(BaseModel):
    draft: dict

class LetterRecheck(BaseModel):
    letter: dict

class DraftSave(DraftRecheck):
    """A draft as the page shows it, with what the user chose for it."""
    choices: dict | None = None
    version: int  # the saved version that this changes

class LetterSave(LetterRecheck):
    """As DraftSave, for a letter."""
    choices: dict | None = None
    version: int

class MarkInput(BaseModel):
    """The user's answer to one requirement of the checklist; null takes it back."""
    words: str = Field(min_length=1)
    mark: Literal["yes", "partly", "no"] | None

class LetterInput(BaseModel):
    """What the user chose for a new letter."""
    model_config = ConfigDict(str_strip_whitespace=True)
    # The source facts to write it from, as suggested or swapped in, for the kinds of role
    # whose letters are written from chosen facts.
    facts: list[SourceFactInput] | None = Field(default=None, max_length=100)
    # The reason for changing role in this letter. The saved one is only offered, so a letter
    # sent without a reason gives none.
    reason: str = Field(default="", max_length=2000)
    # The gaps found when the facts were suggested, to keep with the letter.
    gaps: list[str] = Field(default_factory=list, max_length=100)

class LetterExport(BaseModel):
    paragraphs: list[str] = Field(min_length=1)
    greeting: str = Field(default="Dear Hiring Manager,", max_length=200)
    closing: str = Field(default="Sincerely,", max_length=200)
    include_contact: bool = True
