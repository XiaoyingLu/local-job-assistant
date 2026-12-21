import json
import pytest
from fastapi.testclient import TestClient
from backend.app.db import init_db
from backend.app.main import app

def test_experience_crud(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    init_db()
    with TestClient(app) as client:
        payload = {
            "category": "Applied AI",
            "content": "Built a FastAPI service integrating an LLM with enterprise tools.",
            "skills": ["Python", "FastAPI", "LLM"],
            "company": "Example Co",
            "project": "Internal AI assistant",
            "role": "Software Engineer",
            "start_date": "2025",
            "end_date": "Present",
            "evidence_note": "Confirmed by project notes",
            "verified": True
        }
        created = client.post("/experience", json=payload)
        assert created.status_code == 201
        item = created.json()
        assert item["skills"] == payload["skills"]
        assert item["verified"] is True

        listed = client.get("/experience")
        assert listed.status_code == 200
        assert listed.json()[0]["id"] == item["id"]

        payload["content"] = "Built and tested a FastAPI service integrating an LLM with enterprise tools."
        updated = client.put(f"/experience/{item['id']}", json=payload)
        assert updated.status_code == 200
        assert "tested" in updated.json()["content"]

        deleted = client.delete(f"/experience/{item['id']}")
        assert deleted.status_code == 204
        assert client.get("/experience").json() == []

def test_experience_rejects_short_content(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    init_db()
    with TestClient(app) as client:
        response = client.post("/experience", json={"category": "AI", "content": "short"})
        assert response.status_code == 422
