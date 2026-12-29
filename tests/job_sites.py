"""Made-up answers of the job sites, in each site's real structure. No network: they
replace the part of requests that opens connections, so everything above it is the real code."""
import gzip
import html
import io
import json
from urllib.parse import urlencode

import requests
from urllib3 import HTTPResponse

LEVER_ID = "11111111-2222-4333-8444-555555555555"
ASHBY_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
GREENHOUSE_LINK = "https://job-boards.greenhouse.io/exampleharbour/jobs/1234567"
LEVER_LINK = f"https://jobs.lever.co/example-harbour/{LEVER_ID}"
ASHBY_LINK = f"https://jobs.ashbyhq.com/Example%20Harbour/{ASHBY_ID}"
GREENHOUSE_API = "https://boards-api.greenhouse.io/v1/boards/exampleharbour/jobs/1234567"
LEVER_API = f"https://api.lever.co/v0/postings/example-harbour/{LEVER_ID}"
ASHBY_API = "https://api.ashbyhq.com/posting-api/job-board/Example%20Harbour"


def greenhouse(content=None, **changes):
    content = content or ("<h2>About the role</h2><p>You will build reports &amp; dashboards.</p>"
                          "<ul><li>SQL</li><li>Python</li></ul>")
    return {"id": 1234567, "title": "Data Analyst", "company_name": "Example Harbour Ltd",
            "location": {"name": "Rotterdam, Netherlands"}, "content": html.escape(content),
            "language": "en", "metadata": None, "departments": [], **changes}


def lever(**changes):
    return {"id": LEVER_ID, "text": "Data Analyst",
            "categories": {"location": "Rotterdam", "allLocations": ["Rotterdam", "Remote"]},
            "opening": "<div>Example Harbour runs ferries.</div>",
            "descriptionBody": "<div><strong>The role</strong></div><div>You will build reports.</div>",
            "description": "<div>Example Harbour runs ferries.</div><div><strong>The role</strong>"
                           "</div><div>You will build reports.</div>",
            "lists": [{"text": "Skills & tools ", "content": "<li>SQL</li><li>Python</li>"},
                      {"text": "Benefits", "content": "<div>Free ferry rides</div>"}],
            "additional": "<div>We welcome everyone.</div>", **changes}


def ashby(**changes):
    other = {"id": "99999999-bbbb-4ccc-8ddd-eeeeeeeeeeee", "title": "Deckhand",
             "location": "Oslo", "descriptionHtml": "<p>Tie up the ferry at every stop.</p>"}
    return {"apiVersion": "1", "jobs": [other, {
        "id": ASHBY_ID, "title": "Data Analyst", "location": "Rotterdam", "isListed": True,
        "isRemote": None, "address": None,
        "jobUrl": f"https://jobs.ashbyhq.com/Example%20Harbour/{ASHBY_ID}",
        "descriptionHtml": '<h2>The role</h2><p style="min-height:1.5em">You will build reports.'
                           "</p><ul><li><p>SQL</p></li><li><p>Python</p></li></ul>",
        **changes}]}


TEAMTAILOR_LINK = "https://exampleharbour.teamtailor.com/jobs/7654321-data-analyst"


def teamtailor(**changes):
    """The page of one posting, as text: the posting is in it as schema.org data."""
    posting = {
        "@context": "http://schema.org/", "@type": "JobPosting", "title": "Data Analyst",
        "description": "<p><strong>The role</strong></p><p>You will build reports &amp; "
                       "dashboards.</p><ul><li><p>SQL</p></li><li><p>Python</p></li></ul>",
        "identifier": {"@type": "PropertyValue", "name": "Example Harbour", "value": "7654321"},
        "datePosted": "2026-03-02T07:00:00-05:00", "employmentType": "FULL_TIME",
        "hiringOrganization": {"@type": "Organization", "name": "Example Harbour Ltd"},
        "jobLocation": [{"@type": "Place", "address": {
            "@type": "PostalAddress", "streetAddress": "1 Example Quay",
            "addressLocality": "Rotterdam", "addressRegion": "Zuid-Holland",
            "addressCountry": "NL"}}], **changes}
    return ('<!DOCTYPE html><html><head><title>Data Analyst</title><script>var a = "{";</script>'
            '<script type="application/ld+json">{"@type": "WebSite", "name": "Example"}</script>'
            f'<script type="application/ld+json">\n{json.dumps(posting)}\n</script></head>'
            "<body><h1>Data Analyst</h1></body></html>")


class FakeSites:
    """The answers by address. An address without one is not found, as on the real sites."""

    def __init__(self, monkeypatch):
        self.answers, self.requests = {}, []
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                            lambda adapter, request, **options: self.send(request))

    def add(self, url, answer=None, status=200, headers=None, body=None):
        """An answer, an exception to raise, or a function to call first."""
        self.answers[url] = (answer, status, headers or {}, body)

    def add_page(self, url, page):
        """An answer that is not JSON."""
        self.add(url, body=io.BytesIO(page.encode()))

    def send(self, request):
        self.requests.append(request)
        answer, status, headers, body = self.answers.get(request.url, ("Not Found", 404, {}, None))
        if callable(answer):
            answer = answer()
        if isinstance(answer, Exception):
            raise answer
        if body is None:
            body = io.BytesIO(gzip.compress(json.dumps(answer).encode()))
            headers = {"Content-Encoding": "gzip", **headers}
        raw = HTTPResponse(body=body, status=status, headers=headers, preload_content=False)
        return requests.adapters.HTTPAdapter().build_response(request, raw)


# --- Whole boards -----------------------------------------------------------------------------

GREENHOUSE_BOARD = "https://job-boards.greenhouse.io/exampleharbour"
LEVER_BOARD = "https://jobs.lever.co/example-harbour"
ASHBY_BOARD = "https://jobs.ashbyhq.com/Example%20Harbour"
GREENHOUSE_LIST = "https://boards-api.greenhouse.io/v1/boards/exampleharbour/jobs"


def lever_page(skip):
    return f"https://api.lever.co/v0/postings/example-harbour?limit=50&skip={skip}"


def add_lever_board(sites, items, after_page=lambda: None):
    """Serve these postings in pages, as Lever does: from the list as it is at each request.
    after_page is called once a page is cut, and may change the list."""
    def page(skip):
        cut = items[skip:skip + 50]
        after_page()
        return cut
    for skip in range(len(items) + 1):
        sites.add(lever_page(skip), lambda skip=skip: page(skip))


def uuid(number):
    return f"00000000-0000-4000-8000-{number:012}"


def greenhouse_item(number=1234567, title="Data Analyst", **changes):
    """One posting of a Greenhouse board's list, which has no descriptions."""
    return {"absolute_url": f"https://careers.example.com/jobs?gh_jid={number}", "id": number,
            "internal_job_id": 1, "title": title, "company_name": "Example Harbour Ltd",
            "location": {"name": "Rotterdam, Netherlands"}, "metadata": None, "language": "en",
            "updated_at": "2026-03-09T12:00:00-05:00",
            "first_published": "2026-03-02T07:00:00-05:00", **changes}


def greenhouse_board(*items):
    return {"jobs": list(items), "meta": {"total": len(items)}}


def lever_item(number=1, title="Data Analyst", **changes):
    return lever(id=uuid(number), text=title, createdAt=1772452800000,  # 2026-03-02, 12:00 UTC
                 country="NL", workplaceType="hybrid",
                 hostedUrl="https://careers.example.com/lever", **changes)


def ashby_item(number=1, title="Data Analyst", **changes):
    return {"id": uuid(number), "title": title, "location": "Rotterdam",
            "secondaryLocations": [{"location": "Oslo", "address": {}}], "isListed": True,
            "publishedAt": "2026-03-02T12:00:00.123+00:00", "isRemote": True,
            "workplaceType": "Hybrid", "jobUrl": "https://careers.example.com/ashby",
            "descriptionHtml": "<p>Secret of the description</p>", **changes}


def ashby_board(*items):
    return {"apiVersion": "1", "jobs": list(items)}


# --- Himalayas, which is searched -------------------------------------------------------------

def search_page(page=1, words="data analyst", country="Canada", worldwide=True):
    """The address of one page of a search's results."""
    return ("https://himalayas.app/jobs/api/search?"
            + urlencode({"q": words, "country": country, "sort": "relevant", "ai_training": "hide",
                         **({} if worldwide else {"exclude_worldwide": "true"}), "page": page}))


def himalayas_guid(number=1):
    return f"https://himalayas.app/companies/example-harbour/jobs/data-analyst-{number}"


def himalayas_item(number=1, title="Data Analyst", **changes):
    guid = himalayas_guid(number)
    return {"title": title, "excerpt": "Secret of the excerpt", "companyName": "Example Harbour Ltd",
            "companySlug": "example-harbour", "companyLogo": "https://cdn.example.com/logo",
            "employmentType": "Full Time", "minSalary": None, "maxSalary": None,
            "salaryPeriod": "annual", "seniority": ["Mid-level"], "currency": None,
            "locationRestrictions": ["Canada"], "timezoneRestrictions": [-8, -5],
            "categories": ["Data-Analyst"], "parentCategories": ["Data Science"],
            "description": "<p>Secret of the description</p>", "pubDate": 1772452800,  # 2026-03-02, 12:00 UTC
            "expiryDate": 4102444800, "applicationLink": f"{guid}?utm_source=api", "guid": guid,
            **changes}


def add_search(sites, *pages, total=None, **search):
    """Serve a search's results in these pages, and an empty one after them. The total is what
    the site says it has, by default as many as the pages have."""
    if total is None:
        total = len({item["guid"] for items in pages for item in items})
    for number, items in enumerate([*pages, []], start=1):
        sites.add(search_page(number, **search), {
            "comments": "Search results come 20 to a page.", "updatedAt": 1772452800, "offset": 0,
            "limit": 20, "totalCount": total, "jobs": list(items)})


def himalayas_address(number=1):
    """Where the API gives one job."""
    return f"https://himalayas.app/jobs/api/companies/example-harbour/jobs/data-analyst-{number}"


def himalayas_job(number=1, **changes):
    """The answer for one job, with the fields of a search result."""
    return {"job": himalayas_item(number, **{
        "description": "<p>Example Harbour runs ferries.</p><h3>The role</h3><p>You will build "
                       "reports &amp; dashboards.</p><ul><li>SQL</li><li>Python</li></ul>", **changes})}
