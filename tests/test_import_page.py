"""Importing a posting in the Job description tab, with Streamlit's test tool, the real
backend in this process and the job sites faked."""
import pytest
import requests

from tests.job_sites import (
    GREENHOUSE_API, GREENHOUSE_LINK, LEVER_API, LEVER_LINK, FakeSites, greenhouse, lever,
)
from tests.pages import tab
from tests.test_applications_page import (  # noqa: F401 (backend is a fixture)
    DESCRIPTION, add_job, assert_selected, backend, open_page, widget,
)

FORM = {"title": "Job title", "company": "Company (optional)", "location": "Location (optional)",
        "link": "Link (optional)"}
PASTED = "Paste the full job description"


@pytest.fixture
def sites(backend, monkeypatch):  # noqa: F811
    fake = FakeSites(monkeypatch)
    fake.add(GREENHOUSE_API, greenhouse())
    fake.add(LEVER_API, lever())
    return fake


def paste(page, link):
    widget(page, "text_input", "Link to import").set_value(link)
    widget(page, "button", "Import posting").click().run()
    assert not page.exception


def click(page, label):
    widget(page, "button", label).click().run()
    assert not page.exception


def filled_in(page):
    values = {name: widget(tab(page, "Job description"), "text_input", label).value for name, label in FORM.items()}
    return {**values, "description": widget(page, "text_area", PASTED).value}


def shown(page, kind):
    return " ".join(message.value for message in getattr(tab(page, "Job description"), kind))


def test_an_imported_posting_fills_the_form_and_is_stored_only_when_saved(backend, sites):  # noqa: F811
    page = open_page()
    assert sites.requests == []
    paste(page, GREENHOUSE_LINK)
    assert filled_in(page) == {
        "title": "Data Analyst", "company": "Example Harbour Ltd",
        "location": "Rotterdam, Netherlands", "link": GREENHOUSE_LINK,
        "description": "About the role\nYou will build reports & dashboards.\n- SQL\n- Python"}
    assert widget(tab(page, "Job description"), "selectbox", "Kind of role").value is None
    assert not tab(page, "Job description").warning
    assert backend.get("/jobs").json() == []

    widget(tab(page, "Job description"), "text_input", FORM["title"]).set_value("Senior Data Analyst")
    click(page, "Save job description")
    [job] = backend.get("/jobs").json()
    assert (job["title"], job["company"], job["location"], job["link"], job["kind_of_role"]) == (
        "Senior Data Analyst", "Example Harbour Ltd", "Rotterdam, Netherlands", GREENHOUSE_LINK, None)
    assert_selected(page, job["id"])
    # The next job must not get this one's link.
    assert filled_in(page)["link"] == filled_in(page)["description"] == ""


def test_the_page_asks_to_check_a_company_name_taken_from_the_link(sites):
    page = open_page()
    paste(page, LEVER_LINK)
    assert "Check the company name" in shown(page, "warning")
    assert filled_in(page)["company"] == "Example Harbour"
    paste(page, GREENHOUSE_LINK)
    assert not tab(page, "Job description").warning


def test_a_saved_posting_can_be_opened_instead(backend, sites):  # noqa: F811
    saved = add_job(backend, "Analyst", link=GREENHOUSE_LINK + "?gh_src=a")
    other = add_job(backend, "Engineer")
    page = open_page()
    assert_selected(page, other)
    paste(page, GREENHOUSE_LINK)
    assert f"already saved this posting as job #{saved}" in shown(page, "warning")
    click(page, f"Open job #{saved}")
    assert_selected(page, saved)
    assert not tab(page, "Job description").warning
    assert filled_in(page)["description"] == ""
    assert len(backend.get("/jobs").json()) == 2


def test_a_saved_posting_can_be_saved_anyway(backend, sites):  # noqa: F811
    first = add_job(backend, "Analyst", link=GREENHOUSE_LINK)
    page = open_page()
    paste(page, GREENHOUSE_LINK)
    click(page, "Save job description")
    assert [job["link"] for job in backend.get("/jobs").json()] == [GREENHOUSE_LINK] * 2
    assert_selected(page, first + 1)
    assert not tab(page, "Job description").warning


@pytest.mark.parametrize("link, answer, message", [
    ("https://jobs.example.com/42", {}, "Only links to one posting"),
    (GREENHOUSE_LINK, {"status": 404}, "may have been removed"),
    (GREENHOUSE_LINK, {"answer": requests.ConnectionError("refused")}, "could not be read")])
def test_after_a_failed_import_the_text_can_still_be_pasted(backend, sites, link, answer, message):  # noqa: F811
    sites.add(GREENHOUSE_API, **answer)
    page = open_page()
    paste(page, link)
    assert message in shown(page, "error") and "Paste the text" in shown(page, "error")
    widget(page, "text_area", PASTED).set_value(DESCRIPTION)
    click(page, "Save job description")
    assert [job["title"] for job in backend.get("/jobs").json()] == ["Applied AI Engineer"]


def test_a_failed_import_keeps_what_the_form_has(sites):
    page = open_page()
    paste(page, GREENHOUSE_LINK)
    paste(page, "https://jobs.example.com/42")
    assert filled_in(page)["title"] == "Data Analyst"


def test_a_job_that_cannot_be_saved_says_which_field_and_why(backend, sites):  # noqa: F811
    page = open_page()
    widget(page, "text_area", PASTED).set_value(DESCRIPTION)
    widget(page, "text_input", FORM["link"]).set_value("javascript:alert(1)")
    click(page, "Save job description")
    assert "Not saved. Link: Enter a full web address" in shown(page, "error")
    assert filled_in(page)["description"] == DESCRIPTION
    assert backend.get("/jobs").json() == []


def test_a_shortened_location_is_reported(sites):
    sites.add(GREENHOUSE_API, greenhouse(location={"name": "Rotterdam; " * 30}))
    page = open_page()
    paste(page, GREENHOUSE_LINK)
    assert "location was too long" in shown(page, "warning")


def test_an_imported_title_is_never_shown_as_markdown(backend, sites):  # noqa: F811
    title = "Analyst ![x](https://tracker.example/x.png)"
    sites.add(GREENHOUSE_API, greenhouse(title=title))
    page = open_page()
    paste(page, GREENHOUSE_LINK)
    click(page, "Save job description")
    paste(page, GREENHOUSE_LINK)  # also in the message about the saved job
    messages = [m.value for kind in ("info", "warning", "success", "markdown", "caption")
                for m in getattr(page, kind)]
    assert any("tracker" in m for m in messages)
    assert not any("![x](" in m for m in messages)
