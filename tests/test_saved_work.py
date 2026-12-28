"""Each job keeps its own analysis, resume draft and letter, through the HTTP API with Ollama
faked."""
import json
import sqlite3
import pytest
from fastapi.testclient import TestClient
from backend.app import config, fit, saved_work, services
from backend.app.main import app
from tests.test_letter_facts import (  # noqa: F401
    POSTING, RESUME, letters, ticked,
)
from tests.test_sentence_flags import RESUME as API_RESUME, api  # noqa: F401

BULLET = "Wrote SQL queries to check inventory records."
FLAGGED = "Built Tableau reports."
MODEL_ANALYSIS = {"role_summary": "Looks after stock data.", "keywords": ["SQL"], "requirements": [
    {"requirement": "SQL", "importance": "must-have", "keywords": ["sql"]}]}


def saved(client, job_id):
    response = client.get(f"/jobs/{job_id}/saved-work")
    assert response.status_code == 200, response.text
    return response.json()


def drafted(api, *bullets):  # noqa: F811
    """A new job with a generated draft: its id and the draft."""
    job_id = api.job()
    api.model_writes({"summary": "", "keywords_to_consider": ["SQL"], "gaps": [], "suggested_bullets": [
        {"proposed_bullet": b, "evidence_ids": []} for b in bullets]})
    response = api.client.post(f"/jobs/{job_id}/tailor")
    assert response.status_code == 200, response.text
    return job_id, response.json()


def written(letters, job_id=None, **fields):  # noqa: F811
    job_id = job_id or letters.job()
    response = letters.client.post(f"/jobs/{job_id}/cover-letter", json={
        "facts": ticked(letters.suggest(job_id)), **fields})
    assert response.status_code == 200, response.text
    return job_id, response.json()


def no_model(monkeypatch):
    monkeypatch.setattr(services, "generate", lambda *a, **k: pytest.fail("model called"))


# --- Saved by the backend -------------------------------------------------------------------

def test_a_job_starts_without_saved_work(api):  # noqa: F811
    assert saved(api.client, api.job()) == {"analysis": None, "draft": None, "letter": None}
    assert api.client.get("/jobs/9999/saved-work").status_code == 404


def test_a_generated_draft_is_there_after_a_restart(api):  # noqa: F811
    job_id, draft = drafted(api, BULLET, FLAGGED)
    with TestClient(app) as restarted:
        assert saved(restarted, job_id)["draft"] == {"draft": draft, "choices": None, "version": 1}


def test_a_generated_letter_is_saved_with_its_reason_and_gaps(letters):  # noqa: F811
    job_id, letter = written(letters, reason="I miss working with data.", gaps=["Tableau"])
    assert letter["gaps"] == ["Tableau"]
    assert "I miss working with data." in [p["text"] for p in letter["paragraphs"]]
    with TestClient(app) as restarted:
        assert saved(restarted, job_id)["letter"] == {
            "letter": letter, "choices": None, "version": 1}


def test_each_job_has_its_own_work(api):  # noqa: F811
    first, _ = drafted(api, BULLET)
    second, _ = drafted(api, FLAGGED)
    texts = [saved(api.client, job)["draft"]["draft"]["suggested_bullets"][0]["proposed_bullet"]
             for job in (first, second)]
    assert texts == [BULLET, FLAGGED]


def test_a_job_deleted_during_generation_gets_no_draft(api):  # noqa: F811
    job_id = api.job()

    def generate(prompt, json_mode=False, model=None):
        api.client.delete(f"/jobs/{job_id}")
        return json.dumps({"summary": "", "keywords_to_consider": [], "gaps": [],
                           "suggested_bullets": [{"proposed_bullet": BULLET, "evidence_ids": []}]})
    api.monkeypatch.setattr(services, "generate", generate)
    assert api.client.post(f"/jobs/{job_id}/tailor").status_code == 404


# --- Saved by the page ------------------------------------------------------------------------

def put_draft(client, job_id, draft, version, choices=None):
    return client.put(f"/jobs/{job_id}/draft", json={
        "draft": draft, "choices": choices, "version": version})


def test_edits_and_choices_are_saved(api):  # noqa: F811
    job_id, draft = drafted(api, BULLET)
    choices = {"bullets": [{"keep": False, "position_id": 3}], "keywords": ["SQL"]}
    draft["suggested_bullets"][0]["proposed_bullet"] = "Wrote SQL queries."
    response = put_draft(api.client, job_id, draft, 1, choices)
    assert (response.status_code, response.json()) == (200, {"version": 2})
    assert saved(api.client, job_id)["draft"] == {"draft": draft, "choices": choices, "version": 2}


def test_letter_edits_are_saved(letters):  # noqa: F811
    job_id, letter = written(letters)
    letter["paragraphs"][1]["text"] = "At Fabrikam, I wrote SQL queries."
    response = letters.client.put(f"/jobs/{job_id}/cover-letter", json={
        "letter": letter, "choices": {"greeting": "Dear Kim,"}, "version": 1})
    assert response.json() == {"version": 2}
    assert saved(letters.client, job_id)["letter"] == {
        "letter": letter, "choices": {"greeting": "Dear Kim,"}, "version": 2}


def test_a_page_with_older_text_cannot_overwrite_newer_text(api):  # noqa: F811
    job_id, draft = drafted(api, BULLET)
    newer = {**draft, "summary": "Newer."}
    put_draft(api.client, job_id, newer, 1)
    assert put_draft(api.client, job_id, draft, 1).status_code == 409
    assert saved(api.client, job_id)["draft"]["draft"] == newer


def test_a_new_draft_replaces_the_saved_one_and_its_choices(api):  # noqa: F811
    job_id, draft = drafted(api, BULLET)
    put_draft(api.client, job_id, draft, 1, {"keywords": []})
    new = api.client.post(f"/jobs/{job_id}/tailor").json()
    assert saved(api.client, job_id)["draft"] == {"draft": new, "choices": None, "version": 3}
    # A page that still shows the first draft cannot bring it back.
    assert put_draft(api.client, job_id, draft, 2).status_code == 409


def test_saving_needs_a_saved_draft_and_a_draft(api):  # noqa: F811
    job_id, draft = drafted(api, BULLET)
    assert put_draft(api.client, job_id, {}, 1).status_code == 400
    assert put_draft(api.client, api.job(), draft, 1).status_code == 404
    assert put_draft(api.client, 9999, draft, 1).status_code == 404


def test_a_reopened_draft_is_checked_against_the_sources_of_now(api):  # noqa: F811
    job_id, _ = drafted(api, "Showed warehouse supervisors the returns screen.")
    no_model(api.monkeypatch)
    [record] = api.client.get("/experience").json()
    api.client.put(f"/experience/{record['id']}", json={
        **record, "content": "Watched a demo of the packing station."})
    draft = saved(api.client, job_id)["draft"]["draft"]
    before = draft["suggested_bullets"][0]["sentences"][0]
    after = api.client.post(f"/jobs/{job_id}/recheck", json={"draft": draft}).json()
    after = after["suggested_bullets"][0]["sentences"][0]
    assert before["source"]["record_id"] == record["id"]
    assert after["source"] is None


# --- The analysis -----------------------------------------------------------------------------

SQL_LINE = "Wrote SQL queries to check inventory records after each nightly import."
ASKED = "Requirements\n- Writes SQL queries\n- Knows Tableau\n- 3 years of office work"


@pytest.fixture
def analyzed(api):  # noqa: F811
    """A job with an analysis whose checklist suggests the resume line about SQL."""
    api.job_id = api.job(description=ASKED)
    api.line = next(n for n, line in enumerate(fit.source_lines(API_RESUME, []), 1)
                    if line.fact.text == SQL_LINE)
    api.analyze = lambda: analyze(api)
    api.first = api.analyze()
    return api


def analyze(api):  # noqa: F811
    api.model_writes(MODEL_ANALYSIS)
    api.monkeypatch.setattr(fit.MODEL, "answer", lambda prompt, schema: json.dumps(
        {"required": [], "nice_to_have": [], "lines": [api.line]}))
    response = api.client.post(f"/jobs/{api.job_id}/analyze")
    assert response.status_code == 200, response.text
    return response.json()


def mark(api, words, answer):  # noqa: F811
    return api.client.put(f"/jobs/{api.job_id}/marks", json={"words": words, "mark": answer}).status_code


def marks(analysis):
    return [item["mark"] for item in analysis["checklist"]["requirements"]]


def test_the_analysis_is_kept_with_its_checklist(analyzed):
    checklist = analyzed.first["checklist"]
    assert [(item["words"], [line["text"] for line in item["lines"]], item["mark"])
            for item in checklist["requirements"]] == [
        ("Writes SQL queries", [SQL_LINE], None), ("Knows Tableau", [SQL_LINE], None),
        ("3 years of office work", [], None)]
    assert checklist["sources_changed"] is False
    assert analyzed.first["role_summary"] == "Looks after stock data."
    assert "baseline_match" not in analyzed.first
    analyzed.monkeypatch.setattr(fit.MODEL, "answer", lambda *a: pytest.fail("model called"))
    assert saved(analyzed.client, analyzed.job_id)["analysis"] == analyzed.first


def test_marks_are_kept_and_stay_after_a_new_analysis(analyzed):
    assert mark(analyzed, "Writes SQL queries", "yes") == 204
    assert mark(analyzed, "Knows Tableau", "no") == 204
    assert mark(analyzed, "Knows Tableau", "partly") == 204
    assert marks(saved(analyzed.client, analyzed.job_id)["analysis"]) == ["yes", "partly", None]
    assert marks(analyzed.analyze()) == ["yes", "partly", None]
    assert mark(analyzed, "Writes SQL queries", None) == 204
    assert marks(saved(analyzed.client, analyzed.job_id)["analysis"]) == [None, "partly", None]


def test_only_a_listed_requirement_can_be_marked_with_a_known_answer(analyzed):
    assert mark(analyzed, "Speaks Dutch", "yes") == 404
    assert mark(analyzed, "Knows Tableau", "maybe") == 422
    analyzed.job_id = analyzed.job()
    assert mark(analyzed, "Knows Tableau", "yes") == 404


def test_a_suggested_line_that_is_gone_from_the_sources_is_not_shown(analyzed):
    analyzed.client.post("/resume/upload", files={"file": (
        "r.txt", API_RESUME.replace(SQL_LINE, "Wrote reports.").encode(), "text/plain")})
    checklist = saved(analyzed.client, analyzed.job_id)["analysis"]["checklist"]
    assert checklist["sources_changed"] is True
    assert [item["lines"] for item in checklist["requirements"]] == [[], [], []]


def test_a_new_verified_record_changes_the_sources_and_an_unverified_one_does_not(analyzed):
    def changed():
        return saved(analyzed.client, analyzed.job_id)["analysis"]["checklist"]["sources_changed"]

    record = {"category": "Work", "content": "Counted stock.", "skills": [], "verified": False}
    assert analyzed.client.post("/experience", json=record).status_code in (200, 201)
    assert changed() is False
    analyzed.client.post("/experience", json={**record, "verified": True,
                                              "evidence_note": "Stock count in May"})
    assert changed() is True


def test_an_analysis_of_an_earlier_version_still_opens(api):  # noqa: F811
    job_id = api.job()
    saved_work.keep_new(job_id, saved_work.ANALYSIS, MODEL_ANALYSIS)
    assert saved(api.client, job_id)["analysis"] == MODEL_ANALYSIS
    assert api.client.put(f"/jobs/{job_id}/marks", json={"words": "SQL", "mark": "yes"}).status_code == 404


def test_deleting_a_job_deletes_its_marks(analyzed):
    mark(analyzed, "Knows Tableau", "yes")
    analyzed.client.delete(f"/jobs/{analyzed.job_id}")
    assert saved_work.load_marks(analyzed.job_id) == {}


# --- Deleting and upgrading ---------------------------------------------------------------------

def test_deleting_a_job_deletes_its_saved_work_only(api):  # noqa: F811
    deleted, draft = drafted(api, BULLET)
    kept, _ = drafted(api, BULLET)
    assert api.client.delete(f"/jobs/{deleted}").status_code == 204
    assert api.client.get(f"/jobs/{deleted}/saved-work").status_code == 404
    assert put_draft(api.client, deleted, draft, 1).status_code == 404
    assert saved(api.client, kept)["draft"]
    with sqlite3.connect(config.settings.database_path) as conn:
        # No endpoint shows the work of a deleted job, so look in the file itself.
        assert conn.execute("SELECT DISTINCT job_id FROM saved_work").fetchall() == [(kept,)]


def test_a_database_from_an_earlier_version_keeps_its_data(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    monkeypatch.setattr(config.settings, "database_path", str(path))
    with sqlite3.connect(path) as conn:
        conn.executescript(f"""
        CREATE TABLE resumes (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT NOT NULL,
            raw_text TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            company TEXT DEFAULT '', description TEXT NOT NULL, kind_of_role TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE headline_focus (job_id INTEGER PRIMARY KEY REFERENCES jobs(id)
            ON DELETE CASCADE, title TEXT NOT NULL, terms TEXT NOT NULL);
        INSERT INTO resumes (filename, raw_text) VALUES ('r.txt', '{RESUME}');
        INSERT INTO jobs (id, title, company, description, kind_of_role)
            VALUES (7, 'Data Analyst', 'Contoso', '{POSTING}', 'data_analyst');
        INSERT INTO headline_focus VALUES (7, 'Software Engineer', '["SQL"]');
        """)
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    monkeypatch.setattr(services, "generate", lambda *a, **k: json.dumps({
        "summary": "", "keywords_to_consider": [], "gaps": [],
        "suggested_bullets": [{"proposed_bullet": BULLET, "evidence_ids": []}]}))
    for _ in range(2):  # upgrading again changes nothing
        with TestClient(app) as client:
            job = client.get("/jobs/7").json()
            assert (job["title"], job["kind_of_role"]) == ("Data Analyst", "data_analyst")
            assert client.get("/resume/latest").json()["raw_text"] == RESUME
            assert client.get("/jobs/7/headline").json()["lapsed"] is True  # still there
            assert saved(client, 7)["analysis"] is None
    with TestClient(app) as client:
        client.post("/jobs/7/tailor")
        assert saved(client, 7)["draft"]["version"] == 1
