"""The Applications tab and the job selection it shares with the other tabs, run with
Streamlit's test tool against the real backend in this process."""
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from backend.app import config
from backend.app.main import app
from tests.pages import tab

PAGE = str(Path(__file__).parents[1] / "frontend" / "streamlit_app.py")
DESCRIPTION = "Design retrieval pipelines in Python and mentor engineers."
HERE, THERE = "Selected job", "Saved jobs"  # the job pickers of the two tabs


@pytest.fixture
def backend(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    with TestClient(app) as client:
        def send(method, url, timeout=None, **kwargs):
            path = "/" + url.split("://", 1)[1].split("/", 1)[1]
            answer = client.request(method, path, **kwargs)
            response = requests.Response()
            response.status_code = answer.status_code
            response._content = answer.content
            response.headers.update(answer.headers)
            return response

        monkeypatch.setattr(requests.Session, "request",
                            lambda self, method, url, **kwargs: send(method, url, **kwargs))
        yield client


def add_job(backend, title, **details):
    job_id = backend.post("/jobs", json={
        "title": title, "company": "Example Co", "description": DESCRIPTION}).json()["id"]
    if details:
        assert backend.patch(f"/jobs/{job_id}", json=details).status_code == 200
    return job_id


def open_page():
    page = AppTest.from_file(PAGE, default_timeout=60).run()
    assert not page.exception
    return page


def widget(page, kind, label):
    return next(w for w in getattr(page, kind) if w.label == label)


def change(page, kind, label, value):
    widget(page, kind, label).set_value(value).run()
    assert not page.exception


def listed(page):
    return tab(page, "Applications").dataframe[0].value


def assert_selected(page, job_id):
    assert page.session_state["job_id"] == job_id
    for label in (HERE, THERE):
        assert widget(page, "selectbox", label).value == job_id


def test_the_newest_job_is_selected_at_first(backend):
    add_job(backend, "Data Analyst")
    newest = add_job(backend, "Search Engineer")
    page = open_page()
    assert_selected(page, newest)


def test_the_two_tabs_share_one_selection_in_both_directions(backend):
    first, second, third = (add_job(backend, t) for t in ("Analyst", "Engineer", "Writer"))
    page = open_page()
    for label, job_id in ((HERE, first), (THERE, second), (HERE, third), (THERE, first)):
        change(page, "selectbox", label, job_id)
        assert_selected(page, job_id)
        page.run()  # nothing changes on a rerun
        assert_selected(page, job_id)


def test_a_job_just_saved_is_selected_and_listed(backend):
    old = add_job(backend, "Analyst")
    page = open_page()
    widget(tab(page, "Job description"), "text_input", "Job title").set_value("Search Engineer")
    widget(page, "text_area", "Paste the full job description").set_value(DESCRIPTION)
    widget(page, "button", "Save job description").click().run()
    assert not page.exception
    assert_selected(page, old + 1)
    assert list(listed(page)["Title"]) == ["Search Engineer", "Analyst"]
    assert f"Saved job #{old + 1}" in [s.value for s in page.success]


def test_deleting_the_selected_job_selects_another(backend):
    first, second = add_job(backend, "Analyst"), add_job(backend, "Engineer")
    page = open_page()
    change(page, "selectbox", HERE, first)
    widget(page, "button", "Delete selected job").click().run()
    widget(page, "button", "Delete this job").click().run()
    assert not page.exception
    assert_selected(page, second)


def test_the_list_is_filtered_by_status_without_changing_the_selection(backend):
    add_job(backend, "Analyst", status="applied")
    add_job(backend, "Engineer", status="offer")
    saved = add_job(backend, "Writer")
    page = open_page()
    assert len(listed(page)) == 3
    change(page, "pills", "Show only", ["applied", "offer"])
    assert list(listed(page)["Title"]) == ["Engineer", "Analyst"]
    assert_selected(page, saved)
    change(page, "pills", "Show only", ["rejected"])
    assert not tab(page, "Applications").dataframe
    assert_selected(page, saved)


def test_due_follow_ups_are_marked_in_the_list(backend):
    today = date.today()
    add_job(backend, "Later", status="applied",
            follow_up_date=(today + timedelta(days=1)).isoformat())
    add_job(backend, "Closed", status="rejected", follow_up_date=today.isoformat())
    add_job(backend, "Due", status="applied", follow_up_date=today.isoformat())
    marks = listed(open_page()).set_index("Title")["Follow-up"].to_dict()
    assert marks["Due"] == f"Due: {today.isoformat()}"
    assert marks["Closed"] == today.isoformat()
    assert not marks["Later"].startswith("Due")


def test_changes_are_saved_with_the_selected_job_only(backend):
    first, second = add_job(backend, "Analyst"), add_job(backend, "Engineer", notes="Own notes")
    page = open_page()
    change(page, "selectbox", HERE, first)
    change(page, "selectbox", "Status", "applied")
    change(page, "text_input", "Link to the posting", "https://jobs.example.com/42")
    change(page, "text_input", "Location", "Oslo")
    change(page, "text_area", "Notes", "Spoke to the recruiter.")
    change(page, "date_input", "Date applied", date(2026, 4, 1))
    change(page, "date_input", "Follow-up date", date(2026, 4, 15))
    change(page, "date_input", "Date applied", None)

    job = backend.get(f"/jobs/{first}").json()
    assert (job["status"], job["link"], job["location"], job["notes"]) == (
        "applied", "https://jobs.example.com/42", "Oslo", "Spoke to the recruiter.")
    assert (job["date_applied"], job["follow_up_date"]) == (None, "2026-04-15")
    assert [b.url for b in page.link_button] == ["https://jobs.example.com/42"]

    change(page, "selectbox", THERE, second)
    assert widget(page, "text_area", "Notes").value == "Own notes"
    assert not page.link_button
    assert backend.get(f"/jobs/{second}").json()["status"] == "saved"


def test_a_refused_link_is_said_to_be_unsaved_and_stays_in_the_field(backend):
    job_id = add_job(backend, "Analyst", link="https://jobs.example.com/42")
    page = open_page()
    change(page, "text_input", "Link to the posting", "javascript:alert(1)")
    for _ in range(2):
        assert backend.get(f"/jobs/{job_id}").json()["link"] == "https://jobs.example.com/42"
        assert widget(page, "text_input", "Link to the posting").value == "javascript:alert(1)"
        assert ["http://" in e.value.replace("\\", "") for e in tab(page, "Applications").error] == [True]
        assert [b.url for b in page.link_button] == ["https://jobs.example.com/42"]
        page.run()
    change(page, "text_input", "Link to the posting", "https://jobs.example.com/43")
    assert not page.error
    assert backend.get(f"/jobs/{job_id}").json()["link"] == "https://jobs.example.com/43"


def test_a_job_shows_its_saved_link_again_after_a_refused_one(backend):
    first = add_job(backend, "Analyst", link="https://jobs.example.com/42")
    second = add_job(backend, "Engineer")
    page = open_page()
    change(page, "selectbox", HERE, first)
    change(page, "text_input", "Link to the posting", "jobs.example.com")
    change(page, "selectbox", HERE, second)
    assert not page.error
    change(page, "selectbox", HERE, first)
    assert widget(page, "text_input", "Link to the posting").value == "https://jobs.example.com/42"
    assert not page.error


def test_the_page_opens_without_jobs_and_without_a_backend(backend, monkeypatch):
    page = open_page()
    assert not tab(page, "Applications").dataframe

    def refuse(*args, **kwargs):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(requests.Session, "request", refuse)
    assert "Start the backend to load saved jobs." in [i.value for i in tab(open_page(), "Applications").info]
