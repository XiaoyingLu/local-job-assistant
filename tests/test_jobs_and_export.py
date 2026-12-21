import io
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app.db import init_db
from backend.app.exporter import build_resume_docx
from backend.app.main import app

JOB = {
    "title": "Applied AI Engineer",
    "company": "Example Co",
    "description": "Build LLM services with Python, FastAPI and retrieval pipelines.",
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def docx_text(data: bytes) -> list[str]:
    return [p.text for p in Document(io.BytesIO(data)).paragraphs]


def test_get_and_delete_job(client):
    job_id = client.post("/jobs", json=JOB).json()["id"]

    fetched = client.get(f"/jobs/{job_id}")
    assert fetched.status_code == 200
    assert fetched.json()["description"] == JOB["description"]

    assert client.delete(f"/jobs/{job_id}").status_code == 204
    assert client.get(f"/jobs/{job_id}").status_code == 404
    assert client.delete(f"/jobs/{job_id}").status_code == 404
    assert client.get("/jobs").json() == []


def test_get_single_experience(client):
    created = client.post("/experience", json={
        "category": "Applied AI",
        "content": "Built a retrieval pipeline for internal documentation search.",
        "skills": ["Python"],
    }).json()
    fetched = client.get(f"/experience/{created['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == created
    assert client.get("/experience/9999").status_code == 404


def test_export_docx(client):
    job_id = client.post("/jobs", json=JOB).json()["id"]
    response = client.post(f"/jobs/{job_id}/export", json={
        "summary": "Engineer focused on reliable LLM services.",
        "bullets": ["Built a FastAPI service.", "  ", "Shipped a retrieval pipeline."],
        "keywords": ["Python", "FastAPI"],
    })
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert f"tailored-applied-ai-engineer-{job_id}.docx" in response.headers["content-disposition"]
    text = docx_text(response.content)
    assert "Target role: Applied AI Engineer at Example Co" in text
    assert "Engineer focused on reliable LLM services." in text
    assert "Built a FastAPI service." in text
    assert "Shipped a retrieval pipeline." in text
    assert "Python, FastAPI" in text
    bullets = [
        p.text for p in Document(io.BytesIO(response.content)).paragraphs
        if p.style.name == "List Bullet"
    ]
    assert bullets == ["Built a FastAPI service.", "Shipped a retrieval pipeline."]


def test_export_rejects_empty_and_missing_job(client):
    job_id = client.post("/jobs", json=JOB).json()["id"]
    empty = client.post(f"/jobs/{job_id}/export", json={"summary": "", "bullets": ["  "]})
    assert empty.status_code == 400
    missing = client.post("/jobs/9999/export", json={"summary": "Something"})
    assert missing.status_code == 404


def test_build_resume_docx_uses_single_column_without_tables():
    doc = Document(io.BytesIO(build_resume_docx("Summary text", ["One", "Two"])))
    assert doc.tables == []
    bullet_paragraphs = [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]
    assert bullet_paragraphs == ["One", "Two"]
