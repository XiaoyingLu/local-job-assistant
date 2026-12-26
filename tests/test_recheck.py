import json
import pytest
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.db import init_db
from backend.app.main import app

RESUME = """Engineer, Example Co
- Built a retrieval support assistant in Python over 4,000 documents.
- Migrated nightly batch jobs to Airflow, cutting failures by 35%."""
JOB = "Design retrieval pipelines in Python. Experience with Airflow orchestration."
MODEL_DRAFT = {
    "summary": "Engineer building retrieval systems.",
    "suggested_bullets": [
        {"proposed_bullet": "Designed a retrieval support assistant in Python over 4,000 documents.",
         "evidence_ids": []},
        {"proposed_bullet": "Built retrieval pipelines on Airflow, cutting failures by 35%.",
         "evidence_ids": []},
        {"proposed_bullet": "Cut failures by 50% with Airflow batch jobs.", "evidence_ids": []},
    ],
    "keywords_to_consider": [], "gaps": [],
}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    monkeypatch.setattr(services, "generate",
                        lambda prompt, json_mode=False, model=None: json.dumps(MODEL_DRAFT))
    init_db()
    with TestClient(app) as test_client:
        test_client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
        yield test_client


def flags(draft):
    return [b["validation"]["needs_review"] for b in draft["suggested_bullets"]]


def test_recheck_validates_edited_text_without_the_model(client, monkeypatch):
    job_id = client.post("/jobs", json={"title": "AI", "description": JOB,
                                          "kind_of_role": "software_engineer"}).json()["id"]
    draft = client.post(f"/jobs/{job_id}/tailor").json()
    monkeypatch.setattr(services, "generate", lambda *a, **k: pytest.fail("model called"))
    draft["suggested_bullets"][0]["proposed_bullet"] = (
        "Built a retrieval support assistant in Python over 4,000 documents."
    )
    draft["suggested_bullets"][2]["proposed_bullet"] = "Cut failures by 35% with Airflow batch jobs."
    draft["suggested_bullets"][0]["suggested_position_id"] = 7
    response = client.post(f"/jobs/{job_id}/recheck", json={"draft": draft})
    assert response.status_code == 200
    rechecked = response.json()
    assert flags(rechecked) == [False, True, False]
    assert rechecked["suggested_bullets"][0]["suggested_position_id"] == 7


def test_recheck_rejects_draft_without_bullets(client):
    job_id = client.post("/jobs", json={"title": "AI", "description": JOB,
                                          "kind_of_role": "software_engineer"}).json()["id"]
    assert client.post(f"/jobs/{job_id}/recheck", json={"draft": {}}).status_code == 400
