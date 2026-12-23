import json
import pytest
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.db import init_db
from backend.app.main import app
from backend.app.services import apply_accepted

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


def test_apply_accepted_moves_confirmed_words_and_keeps_others():
    validation = {
        "invalid_evidence_ids": [], "unsupported_numbers": [],
        "unsupported_job_terms": ["designed", "pipelines"], "mixed_source_terms": ["35"],
        "needs_review": True,
    }
    result = apply_accepted(validation, {"unsupported_job_terms": {"design"}})
    assert result["unsupported_job_terms"] == ["pipelines"]
    assert result["accepted_terms"] == ["designed"]
    assert result["needs_review"] is True
    result = apply_accepted(result, {"unsupported_job_terms": {"pipelin"},
                                     "mixed_source_terms": {"35"}})
    assert result["needs_review"] is False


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


def test_accepted_words_are_not_flagged_in_later_drafts(client):
    job_id = client.post("/jobs", json={"title": "AI", "description": JOB,
                                          "kind_of_role": "software_engineer"}).json()["id"]
    first = client.post(f"/jobs/{job_id}/tailor").json()
    assert flags(first) == [True, True, True]
    assert first["suggested_bullets"][0]["validation"]["unsupported_job_terms"] == ["designed"]

    response = client.post("/accepted-terms", json={
        "words": ["designed", "Pipelines"], "kind": "unsupported_job_terms", "note": "I led design",
    })
    assert response.status_code == 201
    assert {t["word"] for t in response.json()} == {"designed", "Pipelines"}

    second = client.post(f"/jobs/{job_id}/tailor").json()
    bullet = second["suggested_bullets"][0]["validation"]
    assert bullet["needs_review"] is False and bullet["accepted_terms"] == ["designed"]
    # Mixed-source and number flags on the other bullets are unaffected.
    assert second["suggested_bullets"][1]["validation"]["mixed_source_terms"]
    assert second["suggested_bullets"][2]["validation"]["unsupported_numbers"] == ["50"]


def test_numbers_cannot_be_accepted(client):
    response = client.post("/accepted-terms", json={"words": ["50"], "kind": "unsupported_numbers"})
    assert response.status_code == 422


def test_delete_accepted_term(client):
    term = client.post("/accepted-terms", json={
        "words": ["designed"], "kind": "unsupported_job_terms"}).json()[0]
    assert client.delete(f"/accepted-terms/{term['id']}").status_code == 204
    assert client.get("/accepted-terms").json() == []
    assert client.delete(f"/accepted-terms/{term['id']}").status_code == 404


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
