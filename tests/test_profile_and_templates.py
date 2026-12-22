import io
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app.db import init_db
from backend.app.exporter import build_resume_docx
from backend.app.main import app
from backend.app.services import suggest_positions

PROFILE = {
    "full_name": "Jane Doe", "headline": "Software Engineer",
    "email": "jane@example.com", "phone": "555-0100", "location": "Austin, TX",
    "links": ["github.com/janedoe", ""], "education": "BSc Computer Science, 2020\n\n",
}
JOB = {"title": "Applied AI Engineer", "company": "Acme",
       "description": "Build LLM services with Python, FastAPI and retrieval pipelines."}


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def paragraphs(data: bytes):
    return [(p.style.name, p.text) for p in Document(io.BytesIO(data)).paragraphs]


def test_profile_defaults_then_upsert(client):
    empty = client.get("/profile").json()
    assert empty["full_name"] == "" and empty["links"] == []
    saved = client.put("/profile", json=PROFILE).json()
    assert saved["links"] == ["github.com/janedoe"]
    PROFILE_2 = {**PROFILE, "phone": "555-0199"}
    assert client.put("/profile", json=PROFILE_2).json()["phone"] == "555-0199"
    assert client.get("/profile").json()["full_name"] == "Jane Doe"


def test_positions_crud_and_order(client):
    first = client.post("/positions", json={"company": "Old Co", "title": "Analyst",
                                            "sort_order": 2}).json()
    second = client.post("/positions", json={"company": "Example Co", "title": "Engineer",
                                             "start_date": "2021", "end_date": "Present",
                                             "sort_order": 1}).json()
    assert [p["id"] for p in client.get("/positions").json()] == [second["id"], first["id"]]
    updated = client.put(f"/positions/{first['id']}", json={"company": "Old Co",
                                                             "title": "Senior Analyst"})
    assert updated.json()["title"] == "Senior Analyst"
    assert client.delete(f"/positions/{first['id']}").status_code == 204
    assert client.delete(f"/positions/{first['id']}").status_code == 404
    assert client.post("/positions", json={"company": "", "title": "X"}).status_code == 422


def test_classic_export_has_contact_work_history_and_education(client):
    client.put("/profile", json=PROFILE)
    current = client.post("/positions", json={"company": "Example Co", "title": "Engineer",
                                              "location": "Remote", "start_date": "2021",
                                              "end_date": "Present", "sort_order": 1}).json()
    client.post("/positions", json={"company": "Old Co", "title": "Analyst",
                                    "start_date": "2018", "end_date": "2021", "sort_order": 2})
    job_id = client.post("/jobs", json=JOB).json()["id"]
    response = client.post(f"/jobs/{job_id}/export", json={
        "template": "classic",
        "summary": "Engineer building LLM services.",
        "bullets": [{"text": "Built a FastAPI service.", "position_id": current["id"]},
                    {"text": "Spoke at a meetup.", "position_id": None},
                    "Plain string bullet."],
        "keywords": ["Python"],
    })
    assert response.status_code == 200, response.text
    texts = [t for _, t in paragraphs(response.content)]
    assert texts[0] == "Jane Doe"
    assert "jane@example.com | 555-0100 | Austin, TX | github.com/janedoe" in texts
    order = [texts.index(t) for t in (
        "Professional Summary", "Professional Experience", "Engineer, Example Co",
        "Remote | 2021 – Present", "Built a FastAPI service.", "Analyst, Old Co",
        "Selected Highlights", "Spoke at a meetup.", "Plain string bullet.",
        "Skills", "Education", "BSc Computer Science, 2020",
    )]
    assert order == sorted(order)
    assert "Tailored Resume Draft" not in texts


def test_export_without_contact_and_compact_order(client):
    client.put("/profile", json=PROFILE)
    job_id = client.post("/jobs", json=JOB).json()["id"]
    response = client.post(f"/jobs/{job_id}/export", json={
        "template": "compact", "include_contact": False,
        "summary": "Summary.", "bullets": ["One."], "keywords": ["Python"],
    })
    texts = [t for _, t in paragraphs(response.content)]
    assert "Jane Doe" not in texts and "Tailored Resume Draft" in texts
    assert texts.index("Skills") < texts.index("Selected Highlights")


def test_export_rejects_unknown_template(client):
    job_id = client.post("/jobs", json=JOB).json()["id"]
    response = client.post(f"/jobs/{job_id}/export", json={"template": "fancy", "summary": "x"})
    assert response.status_code == 422


def test_highlights_template_ignores_positions_and_has_no_tables():
    data = build_resume_docx(
        "Summary", [{"text": "Bullet", "position_id": 1}], template="highlights",
        positions=[{"id": 1, "company": "Example Co", "title": "Engineer"}],
    )
    doc = Document(io.BytesIO(data))
    assert doc.tables == []
    texts = [p.text for p in doc.paragraphs]
    assert "Engineer, Example Co" not in texts and "Bullet" in texts


def test_suggest_positions_by_evidence_company_role_and_context():
    positions = [
        {"id": 10, "company": "Example Co", "title": "Engineer"},
        {"id": 11, "company": "Example Co", "title": "Senior Engineer"},
        {"id": 12, "company": "Northwind", "title": "Analyst"},
    ]
    evidence = [{"id": 1, "company": "example co", "role": "Senior Engineer"},
                {"id": 2, "company": "Unknown Ltd", "role": ""}]
    draft = {"suggested_bullets": [
        {"proposed_bullet": "A", "evidence_ids": [1]},
        {"proposed_bullet": "B", "evidence_ids": [], "original_context": "At Northwind I built X"},
        {"proposed_bullet": "C", "evidence_ids": [2]},
        {"proposed_bullet": "D", "evidence_ids": [], "original_context": "Northwindy"},
    ]}
    suggest_positions(draft, evidence, positions)
    assert [b["suggested_position_id"] for b in draft["suggested_bullets"]] == [11, 12, None, None]
