"""Reads one posting from Greenhouse, Lever or Ashby, given its link. boards.py reads whole
boards and himalayas.py searches with the same rules.

The link is never requested. The board and posting id are read from it, checked, and put into
an address on one of the fixed hosts below. What a site answers is untrusted too.
"""
import html
import json
import re
import time
from concurrent.futures import Future, TimeoutError as OutOfTime
from dataclasses import dataclass, field
from threading import Thread
from urllib.parse import parse_qs, quote, unquote, urlsplit
import requests
from backend.app.posting_text import clean_line, plain_text
from backend.app.schemas import DESCRIPTION_MIN, LOCATION_MAX, web_address

GREENHOUSE, LEVER, ASHBY = "Greenhouse", "Lever", "Ashby"
HIMALAYAS = "Himalayas"  # see himalayas.py; its links cannot be imported
TEAMTAILOR = "Teamtailor"  # see teamtailor.py; its boards cannot be watched
# The site of each host a link may have. Greenhouse serves its EU boards from the same API.
LINK_HOSTS = {
    "boards.greenhouse.io": GREENHOUSE, "job-boards.greenhouse.io": GREENHOUSE,
    "boards.eu.greenhouse.io": GREENHOUSE, "job-boards.eu.greenhouse.io": GREENHOUSE,
    "jobs.lever.co": LEVER, "jobs.eu.lever.co": LEVER, "jobs.ashbyhq.com": ASHBY,
}
# The hosts of the links the app builds.
PAGE_HOSTS = {host: site for host, site in LINK_HOSTS.items() if not host.startswith("boards.")}
PASTE_INSTEAD = "Paste the text of the posting into the form instead."
SECONDS = 30  # for the whole request
MB = 1_000_000
# Ashby gives its whole board at once; a real one of 878 jobs was 14.5 MB.
# A page of 20 results from Himalayas was 0.1 MB.
MAX_BYTES = {GREENHOUSE: 2 * MB, LEVER: 2 * MB, ASHBY: 32 * MB, HIMALAYAS: 4 * MB,
             TEAMTAILOR: 2 * MB}
HEADERS = {"User-Agent": "job-posting-reader", "Accept": "application/json",
           "Accept-Encoding": "gzip"}
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


# What reading an answer of another structure can raise.
NONSENSE = (ValueError, KeyError, TypeError, AttributeError, RecursionError)


class SiteProblem(Exception):
    """Why a posting or board cannot be read, in words for the user."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Board:
    """Equal for two links to the same board, however they are written."""
    site: str
    key: str
    name: str = field(compare=False)  # as the link writes it
    eu: bool = field(compare=False)

    @property
    def address(self) -> str:
        """Where the site's API gives the whole board."""
        name = quote(self.name, safe="")
        if self.site == GREENHOUSE:
            return f"https://boards-api.greenhouse.io/v1/boards/{name}/jobs"
        if self.site == LEVER:
            return f"https://{'api.eu' if self.eu else 'api'}.lever.co/v0/postings/{name}"
        return f"https://api.ashbyhq.com/posting-api/job-board/{name}"

    @property
    def link(self) -> str:
        """The board's page for applicants."""
        host = next(host for host, site in PAGE_HOSTS.items()
                    if site == self.site and (".eu." in host) == self.eu)
        return f"https://{host}/{quote(self.name, safe='')}"


@dataclass(frozen=True)
class PostingLink:
    """Equal for two links to the same posting, however they are written."""
    board: Board
    posting_id: str

    @property
    def address(self) -> str:
        # Ashby has no address for one posting.
        return self.board.address + ("" if self.board.site == ASHBY else f"/{self.posting_id}")

    @property
    def link(self) -> str:
        """The posting's page for applicants."""
        jobs = "/jobs" if self.board.site == GREENHOUSE else ""
        return f"{self.board.link}{jobs}/{self.posting_id}"


def parse_link(link: str) -> PostingLink | None:
    """The posting a link names, or None if it is not a link to one posting on a known site."""
    board, posting_id = read_link(link)
    return PostingLink(board, posting_id) if posting_id else None


def parse_board(link: str) -> Board | None:
    """The board a link names, by itself or with one of its postings."""
    return read_link(link)[0]


def read_link(link: str) -> tuple[Board, str | None] | tuple[None, None]:
    """The board and posting a link names. Both are None for a link of any other form."""
    unknown = None, None
    try:
        parts = urlsplit(web_address(link))
        port = parts.port
        site = LINK_HOSTS.get(parts.hostname)
        if not site or "@" in parts.netloc or port not in (
                None, 443 if parts.scheme == "https" else 80):
            return unknown
        path = [unquote(part, errors="strict") for part in parts.path.split("/") if part]
        if site == GREENHOUSE and path[:1] == ["embed"]:
            query = parse_qs(parts.query, errors="strict")
            if path not in (["embed", "job_app"], ["embed", "job_board"]):
                return unknown
            board = query["for"][0]
            posting_id = query["token"][0] if path[1] == "job_app" else None
        elif len(path) == 1:
            [board], posting_id = path, None
        elif site != GREENHOUSE:
            board, posting_id = path[:2]
        else:
            board, jobs, posting_id = path[:3]
            if jobs != "jobs":
                return unknown
    except (ValueError, KeyError):
        return unknown
    if posting_id is not None:
        posting_id = posting_id.lower()
        if not is_posting_id(site, posting_id):
            return unknown
    if board.strip() in ("", ".", "..") or not board.isprintable() or any(c in board for c in "/\\%"):
        return unknown
    # Lever tells boards apart by case; the others do not.
    return Board(site, board if site == LEVER else board.lower(), board,
                 eu=".eu." in parts.hostname), posting_id


def is_posting_id(site: str, posting_id: str) -> bool:
    return bool((re.compile("[0-9]+") if site == GREENHOUSE else UUID).fullmatch(posting_id))


def require_web_address(link: str) -> None:
    try:
        if web_address(link):
            return
    except ValueError:
        pass
    raise SiteProblem(400, "This is not a full web address: it must start with https:// "
                           "and have no spaces.")


def read_posting(link: str) -> dict:
    """The job fields a posting's link gives, for the user to review. Raises SiteProblem."""
    posting = parse_link(link)
    if not posting:
        require_web_address(link)
        raise SiteProblem(400, "Only links to one posting on Greenhouse, Lever, Ashby or "
                               "Teamtailor can be read, not a board or a company's own page.")
    site = posting.board.site
    answer = fetch(site, posting.address, {404: not_found(site)})
    try:
        fields = READERS[site](json.loads(answer), posting)
    except NONSENSE:
        raise not_understood(site) from None
    return job_fields(site, link, posting.board.name, *fields)


def job_fields(site: str, link: str, name: str, title, company, location, description) -> dict:
    """What a site gives for a posting, as the fields of a job. The company is guessed from its
    name in the address if the site does not give it. Raises SiteProblem."""
    try:
        title, company, location = (
            clean_line(text) if isinstance(text, str) else "" for text in (title, company, location))
        if len(description) > 2 * MB:
            raise ValueError("Description too large")
        description = plain_text(description)
        if not title or not description:
            raise ValueError("No title or description")
    except NONSENSE:
        raise not_understood(site) from None
    if len(description) < DESCRIPTION_MIN:
        raise SiteProblem(502, "The posting has too little text to save.")
    return {
        "title": title,
        "company": company or company_guess(name),
        "location": location[:LOCATION_MAX].strip(),
        "description": description,
        "link": link,
        "check_company": not company,
        "location_shortened": len(location) > LOCATION_MAX,
    }


def company_guess(board: str) -> str:
    name = clean_line(re.sub("[-_]", " ", board))
    return name.title() if name.islower() else name


def read_greenhouse(job, posting):
    # The HTML comes with its entities escaped once more.
    return (job["title"], job.get("company_name"), (job.get("location") or {}).get("name"),
            html.unescape(job["content"]))


def read_lever(job, posting):
    # "description" already has the opening, but not the lists and what follows them.
    parts = [job.get("description") or ""]
    for section in job.get("lists") or []:
        parts.append(f"<h3>{html.escape(section.get('text') or '')}</h3>"
                     f"<div>{section.get('content') or ''}</div>")
    parts += [f"<div>{job.get(name) or ''}</div>" for name in ("additional", "salaryDescription")]
    return (job["text"], None, (job.get("categories") or {}).get("location"), "".join(parts))


def read_ashby(board, posting):
    for job in board["jobs"]:
        if ashby_id(job) == posting.posting_id:
            return job["title"], None, job.get("location"), job["descriptionHtml"]
    raise not_found(ASHBY)


def ashby_id(job) -> str:
    # The id is not in Ashby's documentation, but the posting's address is.
    return (job.get("id") or (job.get("jobUrl") or "").rstrip("/").rsplit("/", 1)[-1]).lower()


READERS = {GREENHOUSE: read_greenhouse, LEVER: read_lever, ASHBY: read_ashby}


def not_found(site):
    return SiteProblem(404, f"The posting was not found on {site}; it may have been removed.")


def not_understood(site):
    return SiteProblem(502, f"The answer from {site} could not be understood.")


def fetch(site: str, address: str, problems: dict[int, SiteProblem],
          deadline: float = float("inf")) -> bytes:
    """What the site answers. Problems are what to raise for a status that has a meaning of its
    own here, such as 404 if the site has nothing at the address. The limits of requests are for
    each read, so the request runs in a thread of its own that is given up when the time for all
    of it is over. A deadline can only shorten that time."""
    result = Future()
    deadline = min(deadline, time.monotonic() + SECONDS)

    def run():
        try:
            result.set_result(download(site, address, problems, deadline))
        except Exception as exc:
            result.set_exception(exc)

    Thread(target=run, daemon=True).start()
    try:
        return result.result(timeout=max(0, deadline - time.monotonic()))
    except OutOfTime:
        raise SiteProblem(502, f"{site} took too long to answer. Try again later.") from None
    except (requests.RequestException, OSError):
        raise unreadable(site) from None


def unreadable(site):
    return SiteProblem(502, f"{site} could not be read. Try again later.")


def download(site: str, address: str, problems: dict[int, SiteProblem], deadline: float) -> bytes:
    with requests.Session() as session:
        # Without this, requests may add a password from the user's .netrc file.
        session.trust_env = False
        session.headers.clear()
        session.headers.update(HEADERS)
        request = session.prepare_request(requests.Request("GET", address))
        with session.send(request, stream=True, allow_redirects=False,
                          timeout=SECONDS) as response:
            if response.status_code != 200:
                raise problems.get(response.status_code) or unreadable(site)
            body = bytearray()
            # The chunks are decoded, so a small compressed answer cannot grow past the limit.
            for chunk in response.iter_content(16_384):
                body += chunk
                if len(body) > MAX_BYTES[site]:
                    raise SiteProblem(502, f"The answer from {site} is too large to read.")
                if time.monotonic() > deadline:
                    raise OutOfTime
            return bytes(body)


def find_saved(link: str, jobs: list[dict], parse=parse_link) -> dict | None:
    """The first of the jobs whose link names the same posting, which parse tells apart."""
    posting = parse(link)
    return next(({key: job[key] for key in ("id", "title", "company")}
                 for job in jobs if parse(job["link"]) == posting), None)
