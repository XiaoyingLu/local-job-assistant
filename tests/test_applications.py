"""The status, dates, notes and link kept with each job."""
import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from backend.app import config
from backend.app.main import app

JOB = {"title": "Search Engineer", "company": "Example Co",
       "description": "Design retrieval pipelines in Python and mentor engineers."}
STATUSES = ["saved", "applied", "interviewing", "offer", "rejected", "withdrawn"]
NEW = {"status": "saved", "link": "", "location": "", "notes": "", "date_applied": None,
       "follow_up_date": None, "follow_up_due": False}


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "t.sqlite3"
    monkeypatch.setattr(config.settings, "database_path", str(path))
    return path


@pytest.fixture
def client(database):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def job_id(client):
    return client.post("/jobs", json=JOB).json()["id"]


def shown(job, keys):
    return {key: job[key] for key in keys}


def test_a_new_job_is_saved_and_has_nothing_else_filled_in(client, job_id):
    assert shown(client.get(f"/jobs/{job_id}").json(), NEW) == NEW
    assert shown(client.get("/jobs").json()[0], NEW) == NEW


def test_any_status_can_follow_any_other(client, job_id):
    for before in STATUSES:
        for after in STATUSES:
            for status in (before, after):
                changed = client.patch(f"/jobs/{job_id}", json={"status": status})
                assert changed.status_code == 200
                assert changed.json()["status"] == status
    assert client.patch(f"/jobs/{job_id}", json={"status": "ghosted"}).status_code == 422


def test_a_change_keeps_every_field_that_was_left_out(client, job_id):
    details = {"link": "https://jobs.example.com/42?ref=a", "location": "Oslo",
               "notes": "Spoke to the recruiter.\nCall back in May.",
               "date_applied": "2026-04-01", "follow_up_date": "2026-04-15"}
    client.patch(f"/jobs/{job_id}", json={"kind_of_role": "other", **details})

    client.patch(f"/jobs/{job_id}", json={"status": "interviewing"})
    client.patch(f"/jobs/{job_id}", json={"kind_of_role": "data_analyst"})

    expected = {**JOB, **details, "status": "interviewing", "kind_of_role": "data_analyst"}
    assert shown(client.get(f"/jobs/{job_id}").json(), expected) == expected


@pytest.mark.parametrize("field, value, cleared", [
    ("link", "https://jobs.example.com/42", ""), ("location", "Oslo", ""),
    ("notes", "Ask about travel", ""), ("date_applied", "2026-04-01", None),
    ("follow_up_date", "2026-04-15", None)])
def test_a_field_can_be_cleared(client, job_id, field, value, cleared):
    client.patch(f"/jobs/{job_id}", json={field: value})
    assert client.patch(f"/jobs/{job_id}", json={field: cleared}).json()[field] == cleared
    assert client.get(f"/jobs/{job_id}").json()[field] == cleared


@pytest.mark.parametrize("change", [
    {}, {"statsu": "applied"}, {"status": None}, {"notes": None}, {"date_applied": "soon"}])
def test_a_change_that_says_nothing_valid_is_refused(client, job_id, change):
    assert client.patch(f"/jobs/{job_id}", json=change).status_code == 422
    assert shown(client.get(f"/jobs/{job_id}").json(), NEW) == NEW


@pytest.mark.parametrize("link", [
    "javascript:alert(1)", "data:text/html,hello", "file:///etc/hosts", "jobs.example.com/42",
    "https://", "https:jobs.example.com", "https://[bad", "https://jobs.example.com/a b",
    "java\nscript:alert(1)"])
def test_only_a_full_web_address_is_kept_as_the_link(client, job_id, link):
    client.patch(f"/jobs/{job_id}", json={"link": "http://jobs.example.com/1"})
    assert client.patch(f"/jobs/{job_id}", json={"link": link}).status_code == 422
    assert client.get(f"/jobs/{job_id}").json()["link"] == "http://jobs.example.com/1"


@pytest.mark.parametrize("status, days, due", [
    ("applied", 0, True), ("applied", -3, True), ("applied", 1, False),
    ("interviewing", 0, True), ("interviewing", 1, False),
    ("saved", -3, False), ("offer", -3, False), ("rejected", -3, False),
    ("withdrawn", -3, False)])
def test_when_a_follow_up_is_due(client, job_id, status, days, due):
    follow_up = (date.today() + timedelta(days=days)).isoformat()
    client.patch(f"/jobs/{job_id}", json={"status": status, "follow_up_date": follow_up})
    assert client.get("/jobs").json()[0]["follow_up_due"] is due
    assert client.get(f"/jobs/{job_id}").json()["follow_up_due"] is due


def test_an_application_without_a_follow_up_date_is_never_due(client, job_id):
    client.patch(f"/jobs/{job_id}", json={"status": "applied"})
    assert client.get("/jobs").json()[0]["follow_up_due"] is False


def test_existing_jobs_become_saved_and_keep_their_data(database):
    # The jobs table as it was before applications.
    old = sqlite3.connect(database)
    old.execute("""CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, company TEXT DEFAULT '',
        description TEXT NOT NULL, kind_of_role TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    old.execute("INSERT INTO jobs VALUES (7, ?, ?, ?, 'other', '2026-01-02 03:04:05')",
                tuple(JOB.values()))
    old.commit()
    old.close()
    before = {**JOB, "id": 7, "kind_of_role": "other", "created_at": "2026-01-02 03:04:05"}

    with TestClient(app) as client:
        assert client.get("/jobs/7").json() == {**before, **NEW}
        client.patch("/jobs/7", json={"status": "applied", "date_applied": "2026-01-03"})
    with TestClient(app) as client:  # starting again changes nothing
        assert client.get("/jobs/7").json() == {
            **before, **NEW, "status": "applied", "date_applied": "2026-01-03"}
