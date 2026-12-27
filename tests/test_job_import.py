"""Importing a posting from its link, through the HTTP API with the job sites faked."""
import io
import time

import pytest
import requests
from backend.app import job_sites as sites_module
from tests.job_sites import (
    ASHBY_API, ASHBY_ID, ASHBY_LINK, GREENHOUSE_API, GREENHOUSE_LINK, LEVER_API, LEVER_ID,
    LEVER_LINK, FakeSites, ashby, greenhouse, lever,
)

TEXT = "Paste the text of the posting"


@pytest.fixture
def sites(monkeypatch):
    fake = FakeSites(monkeypatch)
    fake.add(GREENHOUSE_API, greenhouse())
    fake.add(LEVER_API, lever())
    fake.add(ASHBY_API, ashby())
    return fake


def read(client, link):
    return client.post("/jobs/import", json={"link": link})


def described(client, sites, content):
    sites.add(GREENHOUSE_API, greenhouse(content))
    return read(client, GREENHOUSE_LINK).json()["description"]


def refusal(answer, status):
    assert answer.status_code == status
    return answer.json()["detail"]


def test_a_greenhouse_posting_is_read_and_not_stored(client, sites):
    answer = read(client, GREENHOUSE_LINK)
    assert answer.status_code == 200
    assert answer.json() == {
        "title": "Data Analyst", "company": "Example Harbour Ltd",
        "location": "Rotterdam, Netherlands", "link": GREENHOUSE_LINK,
        "description": "About the role\nYou will build reports & dashboards.\n- SQL\n- Python",
        "check_company": False, "location_shortened": False, "saved_job": None}
    assert client.get("/jobs").json() == []


def test_a_lever_posting_includes_its_separate_lists(client, sites):
    job = read(client, LEVER_LINK).json()
    assert (job["title"], job["location"]) == ("Data Analyst", "Rotterdam")
    assert (job["company"], job["check_company"]) == ("Example Harbour", True)
    assert job["description"] == (
        "Example Harbour runs ferries.\nThe role\nYou will build reports.\n\n"
        "Skills & tools\n- SQL\n- Python\n\nBenefits\nFree ferry rides\nWe welcome everyone.")


def test_an_ashby_posting_is_picked_from_its_board(client, sites):
    job = read(client, ASHBY_LINK).json()
    assert (job["title"], job["location"]) == ("Data Analyst", "Rotterdam")
    assert (job["company"], job["check_company"]) == ("Example Harbour", True)
    assert job["description"] == "The role\nYou will build reports.\n- SQL\n- Python"


@pytest.mark.parametrize("link, requested", [
    ("http://boards.greenhouse.io/exampleharbour/jobs/1234567/?gh_src=abc#app", GREENHOUSE_API),
    ("https://BOARDS.greenhouse.io:443/exampleharbour/jobs/1234567", GREENHOUSE_API),
    ("https://job-boards.eu.greenhouse.io/exampleharbour/jobs/1234567", GREENHOUSE_API),
    ("https://boards.eu.greenhouse.io/exampleharbour/jobs/1234567", GREENHOUSE_API),
    ("https://boards.greenhouse.io/embed/job_app?for=exampleharbour&token=1234567", GREENHOUSE_API),
    (f"  {LEVER_LINK.replace(LEVER_ID, LEVER_ID.upper())}/apply?lever-source=x ", LEVER_API),
    (LEVER_LINK.replace("jobs.lever", "jobs.eu.lever"), LEVER_API.replace("api.", "api.eu.")),
    (ASHBY_LINK + "/application?utm_source=x", ASHBY_API),
    (ASHBY_LINK.replace(ASHBY_ID, ASHBY_ID.upper()), ASHBY_API)])
def test_every_form_of_a_link_asks_the_sites_own_address(client, sites, link, requested):
    sites.add(LEVER_API.replace("api.", "api.eu."), lever())
    answer = read(client, link)
    assert answer.status_code == 200
    assert answer.json()["link"] == link.strip()
    assert [r.url for r in sites.requests] == [requested]


@pytest.mark.parametrize("link", [
    "", "not a link", "jobs.lever.co/example", "file:///etc/passwd", "javascript:alert(1)",
    "https://[", "https://jobs.example.com/exampleharbour/jobs/1234567",
    "https://jobs.example.com/careers?gh_jid=1234567",
    f"https://jobs.example.com/careers?ashby_jid={ASHBY_ID}",
    "https://job-boards.greenhouse.io/exampleharbour",
    "https://job-boards.greenhouse.io/exampleharbour/jobs/12a",
    "https://job-boards.greenhouse.io/exampleharbour/jobs/１２３",
    "https://job-boards.greenhouse.io/embed/job_app?token=1234567",
    "https://boards-api.greenhouse.io/v1/boards/exampleharbour/jobs/1234567",
    "https://jobs.lever.co/example-harbour", "https://jobs.lever.co/example-harbour/12",
    # Attempts to reach another host or path
    f"https://jobs.lever.co.example.com/x/{LEVER_ID}", f"https://jobs.lever.co@example.com/x/{LEVER_ID}",
    f"https://user:pw@jobs.lever.co/x/{LEVER_ID}", f"https://jobs.lever.co:8443/x/{LEVER_ID}",
    f"https://jobs.lever.co:99999/x/{LEVER_ID}", f"https://jobs.lever.co\\@example.com/x/{LEVER_ID}",
    f"https://jobs.lever.co/%2e%2e/{LEVER_ID}", f"https://jobs.lever.co/../{LEVER_ID}",
    f"https://jobs.lever.co/a%2Fb/{LEVER_ID}", f"https://jobs.lever.co/a%5Cb/{LEVER_ID}",
    f"https://jobs.lever.co/%252e%252e/{LEVER_ID}", f"https://jobs.lever.co/a%0d%0ab/{LEVER_ID}",
    f"https://jobs.lever.co/%ff/{LEVER_ID}",
    f"https://jobs.lever.co/a\nb/{LEVER_ID}", f"https://jobs.lever.co/x/{LEVER_ID}%2F..",
    "https://boards.greenhouse.io/embed/job_app?for=../../x&token=1234567"])
def test_any_other_link_is_refused_without_a_request(client, sites, link):
    assert TEXT in refusal(read(client, link), 400)
    assert sites.requests == []


def test_a_board_name_cannot_change_the_address(client, sites):
    read(client, f"https://jobs.ashbyhq.com/a%3Fb%23c%40d/{ASHBY_ID}")
    assert [r.url for r in sites.requests] == [
        "https://api.ashbyhq.com/posting-api/job-board/a%3Fb%23c%40d"]


def test_a_request_says_nothing_about_the_user(client, sites, tmp_path, monkeypatch):
    # requests would send a password from this file by itself.
    netrc = tmp_path / "netrc"
    netrc.write_text("default login me password secret\n")
    monkeypatch.setenv("NETRC", str(netrc))
    read(client, GREENHOUSE_LINK + "?gh_src=my-name")
    headers = dict(sites.requests[0].headers)
    assert headers.pop("User-Agent") == "job-posting-reader"
    assert headers == {"Accept": "application/json", "Accept-Encoding": "gzip"}
    assert sites.requests[0].body is None


def test_a_redirect_is_not_followed(client, sites):
    sites.add(GREENHOUSE_API, status=302, headers={"Location": LEVER_API})
    message = refusal(read(client, GREENHOUSE_LINK), 502)
    assert "could not be read" in message and TEXT in message
    assert len(sites.requests) == 1


@pytest.mark.parametrize("link", [GREENHOUSE_LINK, LEVER_LINK, ASHBY_LINK])
def test_a_removed_posting_is_said_to_be_gone(client, sites, link):
    sites.answers.clear()
    message = refusal(read(client, link), 404)
    assert "may have been removed" in message and TEXT in message


def test_a_posting_missing_from_its_ashby_board_is_said_to_be_gone(client, sites):
    sites.add(ASHBY_API, {"jobs": ashby()["jobs"][:1]})
    assert "may have been removed" in refusal(read(client, ASHBY_LINK), 404)


@pytest.mark.parametrize("problem", [
    requests.ConnectionError("dns: secret detail"), requests.Timeout("slow")])
def test_an_unreachable_site_is_reported(client, sites, problem):
    sites.add(LEVER_API, problem)
    message = refusal(read(client, LEVER_LINK), 502)
    assert "Lever could not be read" in message and TEXT in message
    assert "secret" not in message


@pytest.mark.parametrize("status", [401, 429, 500, 503])
def test_a_site_that_answers_with_an_error_is_reported(client, sites, status):
    sites.add(LEVER_API, "Sorry", status=status)
    assert "Lever could not be read" in refusal(read(client, LEVER_LINK), 502)


def test_the_size_limit_is_on_the_decoded_answer(client, sites):
    # 3 MB that gzip makes about a thousand times smaller
    sites.add(GREENHOUSE_API, greenhouse("<p>" + "a" * 3_000_000))
    assert "too large" in refusal(read(client, GREENHOUSE_LINK), 502)


def test_reading_stops_at_the_size_limit(client, sites):
    class Endless(io.RawIOBase):
        given = 0

        def read(self, amount=-1):
            assert 0 < amount
            self.given += amount
            return b" " * amount

    body = Endless()
    sites.add(GREENHOUSE_API, body=body)
    assert "too large" in refusal(read(client, GREENHOUSE_LINK), 502)
    assert body.given < 3_000_000


def test_a_large_ashby_board_is_read(client, sites):
    board = ashby()
    board["jobs"][0]["descriptionHtml"] = "<p>" + "a" * 15_000_000
    sites.add(ASHBY_API, board)
    assert read(client, ASHBY_LINK).json()["title"] == "Data Analyst"


class Dripping(io.RawIOBase):
    """A body that never pauses long enough for a limit on each read."""

    def read(self, amount=-1):
        time.sleep(0.02)
        return b" "


@pytest.mark.parametrize("answer", [
    {"answer": lambda: time.sleep(1) or greenhouse()}, {"body": Dripping()}])
def test_the_time_limit_is_on_the_whole_request(client, sites, monkeypatch, answer):
    monkeypatch.setattr(sites_module, "SECONDS", 0.2)
    sites.add(GREENHOUSE_API, **answer)
    started = time.monotonic()
    assert "too long" in refusal(read(client, GREENHOUSE_LINK), 502)
    assert time.monotonic() - started < 0.9


@pytest.mark.parametrize("body", [
    b"<html>Sorry</html>", b"\xff\xfe\x00", b"[]", b"null", b"{}", b"[" * 200_000,
    b'{"title": 5, "content": "x"}', b'{"title": "Data Analyst", "content": null}',
    b'{"title": "Data Analyst", "content": "&lt;p&gt; &lt;/p&gt;"}'])
def test_an_answer_that_makes_no_sense_is_reported(client, sites, body):
    sites.add(GREENHOUSE_API, body=io.BytesIO(body))
    message = refusal(read(client, GREENHOUSE_LINK), 502)
    assert "could not be understood" in message and TEXT in message


@pytest.mark.parametrize("board", [
    {}, {"jobs": None}, {"jobs": [None, 5]}, {"jobs": [{"id": ASHBY_ID}]}])
def test_an_ashby_board_that_makes_no_sense_is_reported(client, sites, board):
    sites.add(ASHBY_API, board)
    assert read(client, ASHBY_LINK).status_code in (404, 502)


def test_a_posting_with_too_little_text_to_save_is_reported(client, sites):
    sites.add(GREENHOUSE_API, greenhouse("<p>Apply now</p>"))
    message = refusal(read(client, GREENHOUSE_LINK), 502)
    assert "too little text" in message and TEXT in message


def test_missing_details_are_left_empty(client, sites):
    sites.add(LEVER_API, lever(categories=None, lists=None, additional=None))
    job = read(client, LEVER_LINK).json()
    assert job["location"] == ""
    assert job["description"].endswith("You will build reports.")


def test_a_greenhouse_posting_without_a_company_needs_a_check(client, sites):
    sites.add(GREENHOUSE_API, greenhouse(company_name=None))
    job = read(client, GREENHOUSE_LINK).json()
    assert (job["company"], job["check_company"]) == ("Exampleharbour", True)


def test_a_long_location_is_shortened_to_fit_and_reported(client, sites):
    sites.add(GREENHOUSE_API, greenhouse(location={"name": "Rotterdam; " * 30}))
    job = read(client, GREENHOUSE_LINK).json()
    assert job["location_shortened"] and job["location"].startswith("Rotterdam; Rotterdam")
    saved = client.post("/jobs", json={k: job[k] for k in (
        "title", "company", "location", "link", "description")})
    assert saved.status_code == 200


@pytest.mark.parametrize("content, text", [
    ("<p>One<br>two</p><div>three</div>four and a <b>bo</b>ld word",
     "One\ntwo\nthree\nfour and a bold word"),
    ("<p>We are hiring for the ferry.</p><h3>You</h3><p>Know SQL</p>",
     "We are hiring for the ferry.\n\nYou\nKnow SQL"),
    ("Intro to the whole role<ul><li><p>First</p><p>more</p></li><li> </li><li>Second"
     "<ul><li>Nested</li></ul></li></ul>After", "Intro to the whole role\n- First\nmore\n- Second\n- Nested\nAfter"),
    ("<p>Spread\n  over&nbsp;&nbsp;lines and zero\u200bwidth</p>", "Spread over lines and zerowidth"),
    ("<style>p {}</style><script>alert(1)</script><p>Only this text of the posting is <a href='https://x.example'>"
     "kept</a><img src=x onerror=alert(1)></p><iframe>no</iframe>", "Only this text of the posting is kept"),
    ("<p>Pay is &amp;lt;b&amp;gt; and x &lt; y in this example</p>",
     "Pay is &lt;b&gt; and x < y in this example"),
    ("<table><tr><td>Pay per month</td><td>4000 euro before tax</td></tr><tr><td>Hours</td></tr></table>",
     "Pay per month 4000 euro before tax\nHours")])
def test_a_description_becomes_plain_text_line_by_line(client, sites, content, text):
    assert described(client, sites, content) == text


def test_markup_the_parser_refuses_is_reported(client, sites):
    sites.add(GREENHOUSE_API, greenhouse("<p>A posting whose markup <![foo[ is broken</p>" * 2))
    answer = read(client, GREENHOUSE_LINK)
    # Some Python versions skip it instead.
    assert answer.status_code == 200 or "understood" in refusal(answer, 502)


def test_characters_that_cannot_be_seen_or_saved_are_removed(client, sites):
    sites.add(LEVER_API, lever(text="Data\ud800 \u202eAnalyst\x00\n"))
    assert read(client, LEVER_LINK).json()["title"] == "Data Analyst"


def save(client, link):
    return client.post("/jobs", json={"title": "Analyst", "company": "Harbour", "link": link,
                                      "location": "Oslo", "description": "d" * 40}).json()["id"]


def test_the_link_and_location_are_kept_with_a_job(client):
    job = client.get(f"/jobs/{save(client, GREENHOUSE_LINK)}").json()
    assert (job["link"], job["location"]) == (GREENHOUSE_LINK, "Oslo")


@pytest.mark.parametrize("change", [
    {"link": "javascript:alert(1)"}, {"link": "https://x.example/" + "a" * 2000},
    {"location": "a" * 161}])
def test_a_job_with_an_unusable_link_or_location_is_refused(client, change):
    job = {"title": "Analyst", "description": "d" * 40, **change}
    assert client.post("/jobs", json=job).status_code == 422


@pytest.mark.parametrize("saved, pasted", [
    ("https://boards.greenhouse.io/ExampleHarbour/jobs/1234567?gh_src=a", GREENHOUSE_LINK),
    ("https://boards.greenhouse.io/embed/job_app?for=exampleharbour&token=1234567", GREENHOUSE_LINK),
    (LEVER_LINK + "/apply", LEVER_LINK), (LEVER_LINK.replace(LEVER_ID, LEVER_ID.upper()), LEVER_LINK),
    (ASHBY_LINK.lower() + "/application", ASHBY_LINK)])
def test_a_posting_saved_before_is_reported_however_its_link_is_written(client, sites, saved, pasted):
    job_id = save(client, "")
    client.patch(f"/jobs/{job_id}", json={"link": saved})  # typed in the Applications tab
    save(client, "https://jobs.example.com/42")
    found = read(client, pasted).json()["saved_job"]
    assert found == {"id": job_id, "title": "Analyst", "company": "Harbour"}


@pytest.mark.parametrize("saved, pasted", [
    (GREENHOUSE_LINK.replace("1234567", "7654321"), GREENHOUSE_LINK),
    (GREENHOUSE_LINK.replace("exampleharbour", "other"), GREENHOUSE_LINK),
    (LEVER_LINK.replace("example-harbour", "Example-Harbour"), LEVER_LINK)])
def test_another_posting_is_not_a_duplicate(client, sites, saved, pasted):
    save(client, saved)
    assert read(client, pasted).json()["saved_job"] is None


@pytest.mark.parametrize("content, text", [
    ("<dl><dt>Requirements</dt><dd>SQL</dd><dd>Python</dd></dl>", "Requirements\nSQL\nPython"),
    ("<header>About us</header><main>The role</main><aside>Benefits</aside><footer>Apply</footer>",
     "About us\nThe role\nBenefits\nApply"),
    ("<figure>Our harbour<figcaption>In spring</figcaption></figure><address>Quay 1</address>",
     "Our harbour\nIn spring\nQuay 1"),
    ("<p>Needs</p><pre>- SQL\n- Python\r\n\n<b>Nice</b> to have</pre>and\nmore",
     "Needs\n- SQL\n- Python\nNice to have\nand more")])
def test_every_block_of_a_description_is_on_lines_of_its_own(client, sites, content, text):
    opening = "We look after ferries and their timetables."
    assert described(client, sites, f"<p>{opening}</p>{content}") == f"{opening}\n{text}"


@pytest.mark.parametrize("link", [
    GREENHOUSE_LINK.removeprefix("https://"), "ftp" + GREENHOUSE_LINK.removeprefix("https"),
    GREENHOUSE_LINK.replace("jobs/", "jobs /")])
def test_a_link_that_is_no_full_web_address_is_refused_for_that_reason(client, sites, link):
    message = refusal(read(client, link), 400)
    assert "must start with https://" in message and "own page" not in message
    assert TEXT in message
