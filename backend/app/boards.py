"""Reads all open postings of a board on Greenhouse, Lever or Ashby, without their descriptions.

The safety rules are those of job_sites.py. A board is read completely or not at all: an answer
that is cut off or not understood raises SiteProblem.
"""
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from backend.app.job_sites import (
    ASHBY, GREENHOUSE, LEVER, NONSENSE, Board, SiteProblem, ashby_id, company_guess, fetch,
    is_posting_id, not_understood, parse_board, require_web_address,
)
from backend.app.posting_text import clean_line

SECONDS = 90  # for all pages of a board together
# Lever's list has the descriptions too: a real board of 315 postings was 6.2 MB.
LEVER_PAGE = 50
MAX_PAGES = 40


@dataclass(frozen=True)
class BoardPosting:
    posting_id: str
    title: str
    places: tuple[str, ...]
    remote: bool  # the site marks it remote, or a place says so
    date: str | None  # in UTC, as 2026-03-02T12:00:00+00:00


def find_board(link: str) -> Board:
    board = parse_board(link)
    if not board:
        require_web_address(link)
        raise SiteProblem(400, (
            "Only a board on Greenhouse, Lever or Ashby can be watched, given its link or the link "
            "of one of its postings. A company's own page cannot, even if it shows such a board. "
            "Visit that page yourself to follow the company."))
    return board


def read_board(board: Board) -> tuple[str, list[BoardPosting]]:
    """The company's name, or "" if the site does not give it, and the open postings."""
    deadline = time.monotonic() + SECONDS
    try:
        name, items = READERS[board.site](board, deadline)
        # By id, since a posting is given twice when the board changes between two pages.
        postings = {item.posting_id: item for item in items}
    except NONSENSE:
        raise not_understood(board.site) from None
    if not all(is_posting_id(board.site, item.posting_id) and item.title
               for item in postings.values()):
        raise not_understood(board.site)
    return name, list(postings.values())


def ask(board: Board, address: str, deadline: float):
    missing = SiteProblem(404, f"The board was not found on {board.site}. The link may be wrong, "
                               "or the board was removed.")
    return json.loads(fetch(board.site, address, {404: missing}, deadline))


def as_list(value) -> list:
    """An answer that has something else here is not an empty board."""
    if not isinstance(value, list):
        raise ValueError("Not a list of postings")
    return value


def read_greenhouse(board, deadline):
    jobs = as_list(ask(board, board.address, deadline)["jobs"])
    name = next((job["company_name"] for job in jobs if job.get("company_name")), "")
    return clean_line(name), [
        posting(str(job["id"]), job["title"], [(job.get("location") or {}).get("name")],
                False, job.get("first_published")) for job in jobs]


def read_lever(board, deadline):
    jobs = read_lever_pages(board, deadline)
    if jobs is None:
        jobs = read_lever_pages(board, deadline)
    if jobs is None:
        raise SiteProblem(502, "The board kept changing while it was read. Try again later.")
    items = []
    for job in jobs:
        places = job.get("categories") or {}
        items.append(posting(
            job["id"], job["text"], [places.get("location"), *(places.get("allLocations") or [])],
            job.get("workplaceType") == "remote", job.get("createdAt")))
    return "", items


def read_lever_pages(board, deadline) -> list | None:
    """All postings, or None if the board changed in between. One that closes moves those after
    it up, past the start of the next page. So each page starts with the last posting of the
    page before it, and another one there shows that the list has moved."""
    jobs = []
    for _ in range(MAX_PAGES):
        skip = max(0, len(jobs) - 1)
        page = as_list(ask(board, f"{board.address}?limit={LEVER_PAGE}&skip={skip}", deadline))
        if jobs and (not page or page[0]["id"] != jobs[-1]["id"]):
            return None
        jobs[skip:] = page
        if len(page) < LEVER_PAGE:
            return jobs
    raise SiteProblem(502, f"The board has too many postings to read: {len(jobs)} or more.")


def read_ashby(board, deadline):
    items = []
    for job in as_list(ask(board, board.address, deadline)["jobs"]):
        if job.get("isListed") is False:
            continue
        # isRemote is also true for most hybrid postings, so it only counts by itself.
        kind = job.get("workplaceType")
        items.append(posting(
            ashby_id(job), job["title"],
            [job.get("location"), *(p.get("location") for p in job.get("secondaryLocations") or [])],
            kind == "Remote" if kind else job.get("isRemote") is True, job.get("publishedAt")))
    return "", items


READERS = {GREENHOUSE: read_greenhouse, LEVER: read_lever, ASHBY: read_ashby}


def posting(posting_id, title, places, remote, published) -> BoardPosting:
    places = tuple(dict.fromkeys(filter(None, (clean_line(place or "") for place in places))))
    return BoardPosting(
        posting_id.lower(), clean_line(title), places,
        remote or any(re.search(r"\bremote\b", place, re.IGNORECASE) for place in places),
        published_on(published))


def published_on(published) -> str | None:
    """Lever gives milliseconds, the others text with a time zone. A date that is missing or
    not understood is no reason to give up the board."""
    try:
        moment = (datetime.fromisoformat(published) if isinstance(published, str)
                  else datetime.fromtimestamp(published / 1000, timezone.utc))
        moment = moment.astimezone(timezone.utc)
        # The page shows it in the user's time zone, where the first and last day a date can
        # have may be out of range.
        moment - timedelta(days=1), moment + timedelta(days=1)
        return moment.isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def name_of(board: Board, given: str) -> str:
    return given or company_guess(board.name)
