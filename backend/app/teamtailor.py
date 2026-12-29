"""Reads one posting from a company's page on Teamtailor, given its link.

Teamtailor has no public API. Each posting's page has the posting as schema.org data, which is
there for search engines and other programs. The safety rules are those of job_sites.py: the
company, language and posting are read from the link, checked, and put into an address on
teamtailor.com. A company's own address for the same page is not known to be Teamtailor's.
"""
import html
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from backend.app.job_sites import (
    NONSENSE, TEAMTAILOR, SiteProblem, fetch, job_fields, not_found, not_understood,
)
from backend.app.schemas import web_address

# Some companies are on a regional host, such as "example.na.teamtailor.com".
HOST = re.compile(r"([a-z0-9][a-z0-9-]*)(?:\.[a-z]{2})?\.teamtailor\.com")
PATH = re.compile(r"/(?:[a-z]{2}(?:-[A-Za-z]{2})?/)?jobs/([0-9]+)(?:-[A-Za-z0-9_-]*)?(?=/|$)")
DATA = re.compile(r"<script[^>]*\bapplication/ld\+json\b[^>]*>(.*?)</script", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class PostingPage:
    """Equal for two links to the same posting, however they are written."""
    host: str
    posting_id: str
    company: str = field(compare=False)  # as the address has it
    address: str = field(compare=False)


def parse_link(link: str) -> PostingPage | None:
    """The posting a link names, or None if it is not a link to one on Teamtailor."""
    try:
        parts = urlsplit(web_address(link))
    except ValueError:
        return None
    # The whole address of the host, so no user name and no port.
    host, path = HOST.fullmatch(parts.netloc.lower()), PATH.match(parts.path)
    if not host or not path:
        return None
    return PostingPage(host[0], path[1], host[1], f"https://{host[0]}{path[0]}")


def read_posting(link: str, page: PostingPage) -> dict:
    """The job fields of the posting, for the user to review. Raises SiteProblem."""
    moved = SiteProblem(502, "The posting has moved to another address. Open the link in your "
                             "browser and import the address it ends at.")
    answer = fetch(TEAMTAILOR, page.address, {
        404: not_found(TEAMTAILOR), 410: not_found(TEAMTAILOR), 301: moved, 302: moved})
    try:
        posting = find_data(answer.decode())
        fields = (posting["title"], (posting.get("hiringOrganization") or {}).get("name"),
                  location(posting), posting["description"] + salary(posting.get("baseSalary")))
    except NONSENSE:
        raise not_understood(TEAMTAILOR) from None
    return job_fields(TEAMTAILOR, link, page.company, *fields)


def find_data(page: str) -> dict:
    for text in DATA.findall(page):
        data = json.loads(text)
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            return data
    raise ValueError("No posting on the page")


def as_list(value) -> list:
    """schema.org allows one thing where there can be several."""
    return value if isinstance(value, list) else [value] if value else []


def location(posting) -> str:
    """The places, and for a remote job the countries it is open to."""
    addresses = [place.get("address") or {} for place in as_list(posting.get("jobLocation"))]
    places = [address.get("addressLocality") or address.get("addressCountry")
              for address in addresses]
    if posting.get("jobLocationType") == "TELECOMMUTE":
        countries = ", ".join(country["name"] for country in
                              as_list(posting.get("applicantLocationRequirements")))
        places.append(f"Remote ({countries})" if countries else "Remote")
    return "; ".join(dict.fromkeys(filter(None, places)))


def salary(given) -> str:
    """The salary as a line of HTML, since the page shows it apart from the description. It is
    left out if it has another form: that is no reason to give up the posting."""
    try:
        value = given["value"]
        amounts = dict.fromkeys(str(value[name]) for name in ("minValue", "maxValue")
                                if value.get(name))
        if not amounts:
            return ""
        text = " ".join(filter(None, (" to ".join(amounts), given.get("currency"))))
        if unit := value.get("unitText"):
            text += f" per {unit.lower()}"
        return f"<p>Salary: {html.escape(text)}</p>"
    except NONSENSE:
        return ""
