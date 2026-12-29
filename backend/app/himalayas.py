"""Searches Himalayas, a job site for remote work, through its public API, without keeping the
descriptions, and reads one posting to review. Everything that is specific to this site is here.

The safety rules are those of job_sites.py. Its API terms (https://himalayas.app/api) ask to
link to its own page of a job, unchanged, to name it as the source and to drop expired jobs.
"""
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit
from backend.app.boards import as_list, published_on
from backend.app.job_sites import (
    HIMALAYAS, NONSENSE, SiteProblem, fetch, job_fields, not_understood,
)
from backend.app.posting_text import clean_line
from backend.app.schemas import web_address

HOST = "himalayas.app"
SECONDS = 90  # for all pages of a search together
MAX_PAGES = 5
CLOSED = 410
# The address of a posting, which is also its guid.
PAGE = re.compile(r"https://himalayas\.app(/companies/([A-Za-z0-9_-]+)/jobs/[A-Za-z0-9_-]+)")


@dataclass(frozen=True)
class SearchPosting:
    guid: str
    title: str
    company: str  # "" if the site gives none
    countries: tuple[str, ...]  # those it is open to; none if it is open worldwide
    date: str | None  # in UTC, as 2026-03-02T12:00:00+00:00
    expires: str | None
    link: str  # "" if the site gives none that is safe to use


def search(words: str, country: str, worldwide: bool) -> tuple[list[SearchPosting], bool]:
    """The first results in the site's own order of relevance, and whether they are certainly all
    there are. A page can be short before the end, so only an empty one is the last."""
    asked = {"q": words, "country": country, "sort": "relevant", "ai_training": "hide"}
    if not worldwide:  # "worldwide=true" would leave out all the others
        asked["exclude_worldwide"] = "true"
    deadline = time.monotonic() + SECONDS
    postings = {}  # by guid, since results can shift from one page to the next
    total = None  # how many results the site says there are, the highest of its counts
    for page in range(1, MAX_PAGES + 1):
        address = f"https://{HOST}/jobs/api/search?{urlencode({**asked, 'page': page})}"
        answer = fetch(HIMALAYAS, address, refusals(), deadline)
        try:
            results = json.loads(answer)
            found = [posting(job) for job in as_list(results["jobs"])]
            count = results.get("totalCount")
        except NONSENSE:
            raise not_understood(HIMALAYAS) from None
        if type(count) is int and count >= 0:
            total = max(count, total or 0)
        if not found:
            # With fewer than it counts, one may have shifted to a page that was already read.
            return list(postings.values()), total is None or len(postings) >= total
        for item in found:
            postings.setdefault(item.guid, item)
    # The count is an estimate, up to a day old. With more than it counts, it is out of date.
    return list(postings.values()), len(postings) == total


def read_posting(guid: str) -> dict:
    """The job fields of one posting, for the user to review. Raises SiteProblem,
    with status CLOSED if the site no longer has it."""
    page = PAGE.fullmatch(guid)  # the guid is the site's text too
    if not page:
        raise SiteProblem(502, f"{HIMALAYAS} gives no address for this posting that can be read.")
    path, company = page.groups()
    closed = SiteProblem(CLOSED, f"This posting has closed: {HIMALAYAS} no longer has it.")
    answer = fetch(HIMALAYAS, f"https://{HOST}/jobs/api{path}", {
        404: closed, 410: closed, 429: refusals()[429]})
    try:
        job = json.loads(answer)["job"]
        item, description = posting(job), job["description"]
    except NONSENSE:
        raise not_understood(HIMALAYAS) from None
    return job_fields(HIMALAYAS, item.link, company, item.title, item.company,
                      ", ".join(item.countries) or "Worldwide", description)


def posting_key(link: str) -> str:
    """The guid of the posting a link names, so without a tracking code; any other link as it is."""
    try:
        parts = urlsplit(link)
        page = PAGE.fullmatch(f"https://{parts.netloc.lower().removeprefix('www.')}{parts.path.rstrip('/')}")
    except ValueError:
        page = None
    return page[0] if page else link


def refusals() -> dict[int, SiteProblem]:
    return {
        400: SiteProblem(400, f"{HIMALAYAS} did not accept the search. Check the country: use its "
                              "English name, such as “Canada”."),
        429: SiteProblem(429, f"{HIMALAYAS} has had too many requests from you for now. Try again "
                              "in a few minutes.")}


def posting(job) -> SearchPosting:
    guid, title, company = job["guid"], clean_line(job["title"]), job.get("companyName")
    if not isinstance(guid, str) or not guid or not title:
        raise ValueError("No guid or title")
    return SearchPosting(
        guid, title, clean_line(company) if isinstance(company, str) else "",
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
