"""Searches Himalayas, a job site for remote work, through its public API, without keeping the
descriptions. Everything that is specific to this site is here.

The safety rules are those of job_sites.py. Its API terms (https://himalayas.app/api) ask to
link to its own page of a job, unchanged, to name it as the source and to drop expired jobs.
"""
import json
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from backend.app.boards import as_list, published_on
from backend.app.job_sites import HIMALAYAS, NONSENSE, SiteProblem, fetch, not_understood
from backend.app.posting_text import clean_line
from backend.app.schemas import web_address

HOST = "himalayas.app"
SECONDS = 90  # for all pages of a search together
MAX_PAGES = 5


@dataclass(frozen=True)
class SearchPosting:
    guid: str
    title: str
    company: str
    countries: tuple[str, ...]  # those it is open to; none if it is open worldwide
    date: str | None  # in UTC, as 2026-03-02T12:00:00+00:00
    expires: str | None
    link: str  # "" if the site gives none that is safe to use


def search(words: str, country: str, worldwide: bool) -> tuple[list[SearchPosting], bool]:
    """The best matches, and whether they are all there are. A page can be short before the end,
    so only an empty one is the last."""
    asked = {"q": words, "country": country, "sort": "relevant", "ai_training": "hide"}
    if not worldwide:  # "worldwide=true" would leave out all the others
        asked["exclude_worldwide"] = "true"
    deadline = time.monotonic() + SECONDS
    postings = {}  # by guid, since results can shift from one page to the next
    for page in range(1, MAX_PAGES + 1):
        address = f"https://{HOST}/jobs/api/search?{urlencode({**asked, 'page': page})}"
        answer = fetch(HIMALAYAS, address, refusals(), deadline)
        try:
            found = [posting(job) for job in as_list(json.loads(answer)["jobs"])]
        except NONSENSE:
            raise not_understood(HIMALAYAS) from None
        if not found:
            return list(postings.values()), True
        for item in found:
            postings.setdefault(item.guid, item)
    return list(postings.values()), False


def refusals() -> dict[int, SiteProblem]:
    return {
        400: SiteProblem(400, f"{HIMALAYAS} did not accept the search. Check the country: use its "
                              "English name, such as “Canada”."),
        429: SiteProblem(429, f"{HIMALAYAS} has had too many requests from you for now. Try again "
                              "in a few minutes.")}


def posting(job) -> SearchPosting:
    guid, title = job["guid"], clean_line(job["title"])
    if not isinstance(guid, str) or not guid or not title:
        raise ValueError("No guid or title")
    return SearchPosting(
        guid, title, clean_line(job["companyName"]),
        tuple(filter(None, map(clean_line, as_list(job.get("locationRestrictions") or [])))),
        moment(job.get("pubDate")), moment(job.get("expiryDate")),
        own_link(job.get("applicationLink")))


def moment(seconds) -> str | None:
    return published_on(seconds * 1000 if isinstance(seconds, (int, float)) else None)


def own_link(link) -> str:
    """The link as the site gives it, if it leads to the site itself."""
    try:
        parts = urlsplit(web_address(link))
        # The whole address of the host, so no user name and no port.
        return link if (parts.scheme, parts.netloc) == ("https", HOST) else ""
    except NONSENSE:
        return ""
