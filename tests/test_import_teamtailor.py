"""Importing a posting from a company's page on Teamtailor, through the HTTP API with the site
faked. What all sites share is tested in test_job_import.py."""
import pytest
from tests.job_sites import TEAMTAILOR_LINK, FakeSites, teamtailor

TEXT = "Paste the text of the posting"
REMOTE = {"jobLocationType": "TELECOMMUTE"}


@pytest.fixture
def sites(monkeypatch):
    fake = FakeSites(monkeypatch)
    fake.add_page(TEAMTAILOR_LINK, teamtailor())
    return fake


def read(client, link=TEAMTAILOR_LINK):
    return client.post("/jobs/import", json={"link": link})


def read_with(client, sites, **changes):
    sites.add_page(TEAMTAILOR_LINK, teamtailor(**changes))
    answer = read(client)
    assert answer.status_code == 200, answer.json()
    return answer.json()


def refusal(answer, status):
    assert answer.status_code == status
    assert TEXT in answer.json()["detail"]
    return answer.json()["detail"]


def test_a_posting_is_read_and_not_stored(client, sites):
    answer = read(client)
    assert answer.status_code == 200
    assert answer.json() == {
        "title": "Data Analyst", "company": "Example Harbour Ltd", "location": "Rotterdam",
        "link": TEAMTAILOR_LINK,
        "description": "The role\nYou will build reports & dashboards.\n- SQL\n- Python",
        "check_company": False, "location_shortened": False, "saved_job": None}
    assert client.get("/jobs").json() == []


@pytest.mark.parametrize("link, requested", [
    (TEAMTAILOR_LINK + "?utm_source=x&name=me#apply", TEAMTAILOR_LINK),
    (f" {TEAMTAILOR_LINK}/ ", TEAMTAILOR_LINK),
    (TEAMTAILOR_LINK + "/applications/new", TEAMTAILOR_LINK),
    (TEAMTAILOR_LINK.replace("https", "http"), TEAMTAILOR_LINK),
    (TEAMTAILOR_LINK.replace("exampleharbour", "ExampleHarbour"), TEAMTAILOR_LINK),
    ("https://example-harbour.na.teamtailor.com/jobs/7654321-data-analyst",) * 2,
    ("https://exampleharbour.teamtailor.com/en-GB/jobs/7654321-data-analyst",) * 2])
def test_every_form_of_a_link_asks_for_the_postings_page(client, sites, link, requested):
    sites.add_page(requested, teamtailor())
    answer = read(client, link)
    assert answer.status_code == 200
    assert answer.json()["link"] == link.strip()
    assert [request.url for request in sites.requests] == [requested]


@pytest.mark.parametrize("link", [
    "https://exampleharbour.teamtailor.com", "https://exampleharbour.teamtailor.com/jobs",
    "https://exampleharbour.teamtailor.com/jobs/data-analyst",
    "https://exampleharbour.teamtailor.com/jobs/１２３-data-analyst",
    "https://exampleharbour.teamtailor.com/jobs/internal/7654321-data-analyst",
    "https://exampleharbour.teamtailor.com/departments/7654321-data",
    "https://teamtailor.com/jobs/7654321-data-analyst",
    "https://jobs.example.com/jobs/7654321-data-analyst",
    # Attempts to reach another host or path
    "https://exampleharbour.teamtailor.com.example.com/jobs/7654321-data-analyst",
    "https://example.com/.teamtailor.com/jobs/7654321-data-analyst",
    "https://exampleharbour.teamtailor.com@example.com/jobs/7654321-data-analyst",
    "https://user:pw@exampleharbour.teamtailor.com/jobs/7654321-data-analyst",
    "https://exampleharbour.teamtailor.com:8443/jobs/7654321-data-analyst",
    "https://example.com%2f.teamtailor.com/jobs/7654321-data-analyst",
    "https://exampleharbour.teamtailor.com/jobs/7654321-a%2F..%2F..%2Fapp",
    "https://exampleharbour.teamtailor.com/../jobs/7654321-data-analyst"])
def test_any_other_link_is_refused_without_a_request(client, sites, link):
    assert "Teamtailor" in refusal(read(client, link), 400)
    assert sites.requests == []


@pytest.mark.parametrize("changes, location", [
    (REMOTE, "Rotterdam; Remote"),
    ({**REMOTE, "applicantLocationRequirements": {"@type": "Country", "name": "Canada"}},
     "Rotterdam; Remote (Canada)"),
    ({**REMOTE, "jobLocation": [], "applicantLocationRequirements": [
        {"@type": "Country", "name": "Canada"}, {"@type": "Country", "name": "Norway"}]},
     "Remote (Canada, Norway)"),
    ({"jobLocation": {"@type": "Place", "address": {"addressLocality": "Oslo"}}}, "Oslo"),
    ({"jobLocation": [{"address": {"addressLocality": "Oslo"}}, {"address": {"addressCountry": "NL"}},
                      {"address": {"addressLocality": "Oslo"}}]}, "Oslo; NL"),
    ({"jobLocation": None}, "")])
def test_the_location_has_the_places_and_whether_it_is_remote(client, sites, changes, location):
    assert read_with(client, sites, **changes)["location"] == location


def salary(value, currency="CAD"):
    return {"@type": "MonetaryAmount", "currency": currency, "value": value}


@pytest.mark.parametrize("given, line", [
    (salary({"unitText": "YEAR", "minValue": "130000", "maxValue": "160000"}),
     "Salary: 130000 to 160000 CAD per year"),
    (salary({"unitText": "HOUR", "minValue": 40, "maxValue": 40}), "Salary: 40 CAD per hour"),
    (salary({"minValue": "130000"}, None), "Salary: 130000"),
    (salary({"minValue": "<b>1</b>"}), "Salary: <b>1</b> CAD")])
def test_a_salary_is_the_last_line_of_the_description(client, sites, given, line):
    description = read_with(client, sites, baseSalary=given)["description"]
    assert description.splitlines()[-1] == line


@pytest.mark.parametrize("given", [None, "130000", salary(None), salary({}), []])
def test_a_salary_that_is_missing_or_odd_is_left_out(client, sites, given):
    assert "Salary" not in read_with(client, sites, baseSalary=given)["description"]


def test_a_missing_company_is_guessed_and_needs_a_check(client, sites):
    job = read_with(client, sites, hiringOrganization=None)
    assert (job["company"], job["check_company"]) == ("Exampleharbour", True)


def test_a_removed_posting_is_said_to_be_gone(client, sites):
    sites.answers.clear()
    assert "may have been removed" in refusal(read(client), 404)


@pytest.mark.parametrize("status", [301, 302])
def test_a_posting_that_moved_is_not_followed(client, sites, status):
    sites.add(TEAMTAILOR_LINK, status=status, headers={"Location": "https://example.com"})
    assert "Open the link in your browser" in refusal(read(client), 502)
    assert len(sites.requests) == 1


@pytest.mark.parametrize("page", [
    "", "<html><body>No data here</body></html>",
    '<script type="application/ld+json">{"@type": "JobPosting", </script>',
    '<script type="application/ld+json">[1, null]</script>',
    '<script type="application/ld+json">{"@type": "JobPosting"}</script>',
    teamtailor(title=None), teamtailor(description=5), teamtailor(description="")])
def test_a_page_that_makes_no_sense_is_reported(client, sites, page):
    sites.add_page(TEAMTAILOR_LINK, page)
    assert "could not be understood" in refusal(read(client), 502)


@pytest.mark.parametrize("saved, same", [
    (TEAMTAILOR_LINK + "?utm_source=x", True),
    ("https://exampleharbour.teamtailor.com/en-GB/jobs/7654321-old-title", True),
    (TEAMTAILOR_LINK.replace("7654321", "7654322"), False),
    (TEAMTAILOR_LINK.replace("exampleharbour", "exampleferries"), False),
    ("https://example.com/jobs/7654321-data-analyst", False), ("", False)])
def test_a_posting_saved_before_is_reported(client, sites, saved, same):
    client.post("/jobs", json={"title": "Analyst", "company": "Example", "link": saved,
                               "description": "Build reports for the ferries of the harbour."})
    assert bool(read(client).json()["saved_job"]) is same
