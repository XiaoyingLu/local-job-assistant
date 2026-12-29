"""Pasting a posting in the Job description tab, with Streamlit's test tool, the real backend and
a faked model."""
import json

import pytest
from backend.app import pasted_posting
from tests.test_import_page import (  # noqa: F401
    FORM, PASTED, click, filled_in, paste, shown, sites, tab, widget,
)
from tests.job_sites import GREENHOUSE_LINK
from tests.test_applications_page import add_job, assert_selected, backend, open_page  # noqa: F401
from tests.test_pasted_posting import FOUND, TEXT, VIEW

FILL = "Fill in from the text"


@pytest.fixture
def model(sites, monkeypatch):  # noqa: F811
    def answers(output):
        def generate(prompt, **options):
            if isinstance(output, Exception):
                raise output
            return json.dumps(output)
        monkeypatch.setattr(pasted_posting, "generate", generate)
    answers(FOUND)
    return answers


def fill(page, text=TEXT):
    widget(page, "text_area", PASTED).set_value(text)
    click(page, FILL)


def type_in(page, name, value):
    widget(tab(page, "Job description"), "text_input", FORM[name]).set_value(value)


def test_the_text_fills_in_the_form_and_nothing_is_saved(backend, model):  # noqa: F811
    page = open_page()
    type_in(page, "link", "https://example.com/1")
    fill(page)
    assert filled_in(page) == {**FOUND, "link": "https://example.com/1", "description": TEXT}
    assert widget(tab(page, "Job description"), "selectbox", "Kind of role").value is None
    assert "Check them" in shown(page, "info")
    assert backend.get("/jobs").json() == []


def test_what_is_not_in_the_text_is_left_for_the_user(model):
    model({**FOUND, "title": "Chief Analyst", "location": None})
    page = open_page()
    fill(page)
    # Not even the example title the form starts with.
    assert (filled_in(page)["title"], filled_in(page)["location"]) == ("", "")
    assert "job title and location" in shown(page, "warning")


def test_what_the_user_typed_is_kept(model):
    page = open_page()
    type_in(page, "company", "Harbour Group")
    fill(page)
    assert filled_in(page)["company"] == "Harbour Group"
    assert filled_in(page)["title"] == FOUND["title"]
    assert "Kept what you entered: company" in shown(page, "info")


def test_a_second_text_replaces_what_the_first_filled_in_but_not_corrections(model):
    page = open_page()
    fill(page)
    type_in(page, "title", "Senior Data Analyst")
    model({"title": "Deckhand", "company": "Example Ferries", "location": ""})
    fill(page, "Deckhand at Example Ferries. Tie up the ferry at every stop.")
    form = filled_in(page)
    assert (form["title"], form["company"], form["location"]) == (
        "Senior Data Analyst", "Example Ferries", "")


def test_a_failure_changes_nothing_in_the_form(model):
    model(RuntimeError("Cannot reach Ollama"))
    page = open_page()
    before = filled_in(page)
    fill(page)
    assert "Cannot reach Ollama" in shown(page, "error")
    assert filled_in(page) == {**before, "description": TEXT}


def test_without_text_the_page_asks_for_it(model):
    page = open_page()
    fill(page, "Too short")
    assert "at least 30 characters" in shown(page, "error")


def test_a_linkedin_link_is_kept_and_the_text_is_asked_for(backend, model):  # noqa: F811
    page = open_page()
    paste(page, VIEW)
    assert "LinkedIn does not allow" in shown(page, "warning")
    assert filled_in(page)["link"] == VIEW
    fill(page)
    assert filled_in(page) == {**FOUND, "link": VIEW, "description": TEXT}
    click(page, "Save job description")
    [job] = backend.get("/jobs").json()
    assert (job["link"], job["title"]) == (VIEW, "Data Analyst")
    assert "LinkedIn" not in shown(page, "warning")


def test_a_second_linkedin_link_replaces_the_first_but_not_one_the_user_typed(model):
    page = open_page()
    paste(page, VIEW)
    paste(page, VIEW + "1")
    assert filled_in(page)["link"] == VIEW + "1"
    type_in(page, "link", "https://example.com/1")
    fill(page)  # the page only gets what is typed into a form with one of its buttons
    paste(page, VIEW)
    assert filled_in(page)["link"] == "https://example.com/1"


def test_a_linkedin_posting_saved_before_can_be_opened(backend, model):  # noqa: F811
    saved = add_job(backend, "Analyst", link=VIEW + "/?trk=x")
    add_job(backend, "Engineer")
    page = open_page()
    paste(page, VIEW)
    assert f"already saved this posting as job #{saved}" in shown(page, "warning")
    click(page, f"Open job #{saved}")
    assert_selected(page, saved)
    assert filled_in(page)["link"] == "" and not shown(page, "warning")


def test_an_import_after_a_linkedin_link_replaces_all(model):
    page = open_page()
    paste(page, VIEW)
    paste(page, GREENHOUSE_LINK)
    assert filled_in(page)["link"] == GREENHOUSE_LINK
    assert "LinkedIn" not in shown(page, "warning")
