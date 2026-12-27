"""Made-up answers of the three job sites, in each site's real structure. No network: they
replace the part of requests that opens connections, so everything above it is the real code."""
import gzip
import html
import io
import json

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


class FakeSites:
    """The answers by address. An address without one is not found, as on the real sites."""

    def __init__(self, monkeypatch):
        self.answers, self.requests = {}, []
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                            lambda adapter, request, **options: self.send(request))

    def add(self, url, answer=None, status=200, headers=None, body=None):
        """An answer, an exception to raise, or a function to call first."""
        self.answers[url] = (answer, status, headers or {}, body)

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
