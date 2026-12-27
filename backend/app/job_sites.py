"""Reads one posting from Greenhouse, Lever or Ashby, given its link.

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

PASTE = "Paste the text of the posting into the form instead."
GREENHOUSE, LEVER, ASHBY = "Greenhouse", "Lever", "Ashby"
# The site of each host a link may have. Greenhouse serves its EU boards from the same API.
LINK_HOSTS = {
    "boards.greenhouse.io": GREENHOUSE, "job-boards.greenhouse.io": GREENHOUSE,
    "boards.eu.greenhouse.io": GREENHOUSE, "job-boards.eu.greenhouse.io": GREENHOUSE,
    "jobs.lever.co": LEVER, "jobs.eu.lever.co": LEVER, "jobs.ashbyhq.com": ASHBY,
}
SECONDS = 30  # for the whole request
MB = 1_000_000
# Ashby gives its whole board at once; a real one of 878 jobs was 14.5 MB.
MAX_BYTES = {GREENHOUSE: 2 * MB, LEVER: 2 * MB, ASHBY: 32 * MB}
HEADERS = {"User-Agent": "job-posting-reader", "Accept": "application/json",
           "Accept-Encoding": "gzip"}
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class ImportProblem(Exception):
    """Why a posting cannot be imported, in words for the user."""

    def __init__(self, status: int, message: str):
        super().__init__(f"{message} {PASTE}")
        self.status = status


@dataclass(frozen=True)
class PostingLink:
    """Equal for two links to the same posting, however they are written."""
    site: str
    board_key: str
    posting_id: str
    board: str = field(compare=False)  # as the link writes it
    eu: bool = field(compare=False)

    @property
    def address(self) -> str:
        board = quote(self.board, safe="")
        if self.site == GREENHOUSE:
            return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{self.posting_id}"
        if self.site == LEVER:
            host = "api.eu.lever.co" if self.eu else "api.lever.co"
            return f"https://{host}/v0/postings/{board}/{self.posting_id}"
        return f"https://api.ashbyhq.com/posting-api/job-board/{board}"


def parse_link(link: str) -> PostingLink | None:
    """The posting a link names, or None if it is not a link to one posting on a known site."""
    try:
        parts = urlsplit(web_address(link))
        port = parts.port
        site = LINK_HOSTS.get(parts.hostname)
        if not site or "@" in parts.netloc or port not in (
                None, 443 if parts.scheme == "https" else 80):
            return None
        path = [unquote(part, errors="strict") for part in parts.path.split("/") if part]
        if site != GREENHOUSE:
            board, posting_id = path[:2]
        elif path == ["embed", "job_app"]:
            query = parse_qs(parts.query, errors="strict")
            board, posting_id = query["for"][0], query["token"][0]
        else:
            board, jobs, posting_id = path[:3]
            if jobs != "jobs":
                return None
    except (ValueError, KeyError):
        return None
    posting_id = posting_id.lower()
    if not (re.fullmatch("[0-9]+", posting_id) if site == GREENHOUSE else UUID.fullmatch(posting_id)):
        return None
    if board.strip() in ("", ".", "..") or not board.isprintable() or any(c in board for c in "/\\%"):
        return None
    # Lever tells boards apart by case; the others do not.
    return PostingLink(site, board if site == LEVER else board.lower(), posting_id, board,
                       eu=".eu." in parts.hostname)


def is_web_address(link: str) -> bool:
    try:
        return bool(web_address(link))
    except ValueError:
        return False


def read_posting(link: str) -> dict:
    """The job fields a posting's link gives, for the user to review. Raises ImportProblem."""
    posting = parse_link(link)
    if not posting:
        if not is_web_address(link):
            raise ImportProblem(400, "This is not a full web address: it must start with https:// "
                                     "and have no spaces.")
        raise ImportProblem(400, "Only links to one posting on Greenhouse, Lever or Ashby can be "
                                 "read, not a board or a company's own page.")
    answer = fetch(posting)
    try:
        title, company, location, description = READERS[posting.site](json.loads(answer), posting)
        title, company, location = (
            clean_line(text) if isinstance(text, str) else "" for text in (title, company, location))
        if len(description) > 2 * MB:
            raise ValueError("Description too large")
        description = plain_text(description)
        if not title or not description:
            raise ValueError("No title or description")
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ImportProblem(502, f"The answer from {posting.site} could not be understood.") from None
    if len(description) < DESCRIPTION_MIN:
        raise ImportProblem(502, "The posting has too little text to save.")
    return {
        "title": title,
        "company": company or company_guess(posting.board),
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
        # The id is not in Ashby's documentation, but the posting's address is.
        named = job.get("id") or (job.get("jobUrl") or "").rstrip("/").rsplit("/", 1)[-1]
        if named.lower() == posting.posting_id:
            return job["title"], None, job.get("location"), job["descriptionHtml"]
    raise not_found(posting.site)


READERS = {GREENHOUSE: read_greenhouse, LEVER: read_lever, ASHBY: read_ashby}


def not_found(site):
    return ImportProblem(404, f"The posting was not found on {site}; it may have been removed.")


def fetch(posting: PostingLink) -> bytes:
    """What the site answers. The limits of requests are for each read, so the request runs in
    a thread of its own that is given up when the time for all of it is over."""
    result = Future()
    deadline = time.monotonic() + SECONDS

    def run():
        try:
            result.set_result(download(posting, deadline))
        except Exception as exc:
            result.set_exception(exc)

    Thread(target=run, daemon=True).start()
    try:
        return result.result(timeout=SECONDS)
    except OutOfTime:
        raise ImportProblem(502, f"{posting.site} took too long to answer. Try again later.") from None
    except (requests.RequestException, OSError):
        raise unreadable(posting.site) from None


def unreadable(site):
    return ImportProblem(502, f"{site} could not be read. Try again later.")


def download(posting: PostingLink, deadline: float) -> bytes:
    with requests.Session() as session:
        # Without this, requests may add a password from the user's .netrc file.
        session.trust_env = False
        session.headers.clear()
        session.headers.update(HEADERS)
        request = session.prepare_request(requests.Request("GET", posting.address))
        with session.send(request, stream=True, allow_redirects=False,
                          timeout=SECONDS) as response:
            if response.status_code == 404:
                raise not_found(posting.site)
            if response.status_code != 200:
                raise unreadable(posting.site)
            body = bytearray()
            # The chunks are decoded, so a small compressed answer cannot grow past the limit.
            for chunk in response.iter_content(16_384):
                body += chunk
                if len(body) > MAX_BYTES[posting.site]:
                    raise ImportProblem(502, f"The answer from {posting.site} is too large to read.")
                if time.monotonic() > deadline:
                    raise OutOfTime
            return bytes(body)


def find_saved(link: str, jobs: list[dict]) -> dict | None:
    """The first of the jobs whose link names the same posting."""
    posting = parse_link(link)
    return next(({key: job[key] for key in ("id", "title", "company")}
                 for job in jobs if parse_link(job["link"]) == posting), None)
