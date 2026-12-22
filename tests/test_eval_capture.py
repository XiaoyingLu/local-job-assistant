import json
import pytest
from fastapi.testclient import TestClient
from backend.app.anonymize import anonymize_text, build_replacements
from backend.app.db import init_db
from backend.app.main import app
from evals.run_eval import run_case

RESUME = """Jordan Rivera
jordan.rivera@mail.test | +1 (555) 123-4567 | github.com/jrivera | Denver, CO
Platform Engineer, Globex Corporation (2020 - Present)
- Ran k8s clusters for 40 services. Contact: other.person@corp.test
"""


def test_anonymize_text_replaces_known_and_pattern_values():
    replacements = build_replacements(
        {"full_name": "Jordan Rivera", "email": "jordan.rivera@mail.test",
         "phone": "+1 (555) 123-4567", "location": "Denver, CO",
         "links": ["github.com/jrivera"]},
        ["Globex Corporation", "globex corporation", "Initech"],
    )
    text = anonymize_text(RESUME, replacements)
    for secret in ("Jordan", "Rivera", "jordan.rivera", "123-4567", "jrivera", "Denver",
                   "Globex", "other.person@corp.test"):
        assert secret not in text, secret
    assert "Alex Candidate" in text and "Company A" in text
    assert "(2020 - Present)" in text and "40 services" in text
    assert list(replacements.values()).count("Company A") == 1


@pytest.fixture
def client(tmp_path, monkeypatch):
    from backend.app import config
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "test.sqlite3"))
    monkeypatch.setattr(config.settings, "eval_private_dir", str(tmp_path / "private"))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def test_save_eval_case_is_anonymised_and_runnable(client, tmp_path):
    client.put("/profile", json={"full_name": "Jordan Rivera", "email": "jordan.rivera@mail.test",
                                 "phone": "+1 (555) 123-4567", "links": ["github.com/jrivera"]})
    client.post("/positions", json={"company": "Globex Corporation", "title": "Platform Engineer"})
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    verified = client.post("/experience", json={
        "category": "Automation & Reliability", "company": "Globex Corporation",
        "content": "Automated k8s upgrades with Python at Globex Corporation.", "verified": True,
    }).json()
    unverified = client.post("/experience", json={
        "category": "Other", "content": "Possibly used Terraform for some modules.",
    }).json()
    job_id = client.post("/jobs", json={"title": "Senior Platform Engineer", "company": "Hooli",
        "description": "Operate Kubernetes at Hooli and manage Terraform. Python required."}).json()["id"]
    draft = {
        "summary": "Jordan Rivera, platform engineer at Globex Corporation.",
        "suggested_bullets": [{
            "original_context": "k8s", "proposed_bullet": "Ran Kubernetes clusters for 40 services.",
            "evidence_used": "Resume", "evidence_ids": [], "validation": {"needs_review": False},
            "suggested_position_id": 1,
        }],
        "keywords_to_consider": ["Kubernetes"], "gaps": ["Terraform not evidenced"],
        "retrieval": {"mode": "all"},
    }
    response = client.post(f"/jobs/{job_id}/eval-case", json={
        "name": "platform-real-1", "draft": draft,
        "forbidden_terms": ["Terraform"], "gap_terms": ["terraform"],
    })
    assert response.status_code == 201, response.text
    saved_path = tmp_path / "private" / "platform-real-1.json"
    raw = saved_path.read_text()
    for secret in ("Jordan", "Rivera", "Globex", "Hooli", "123-4567", "jrivera", "mail.test"):
        assert secret not in raw, secret
    case = json.loads(raw)
    assert case["expect"]["excluded_evidence_ids"] == [unverified["id"]]
    assert case["expect"]["forbidden_terms"] == ["terraform"]
    bullet = case["mock_response"]["suggested_bullets"][0]
    assert set(bullet) == {"original_context", "proposed_bullet", "evidence_used", "evidence_ids"}
    assert [e["id"] for e in case["evidence"]] == [verified["id"], unverified["id"]]
    assert run_case(case, mock=True)["passed"]

    again = client.post(f"/jobs/{job_id}/eval-case", json={"name": "platform-real-1", "draft": draft})
    assert again.status_code == 409
    bad_name = client.post(f"/jobs/{job_id}/eval-case", json={"name": "../escape", "draft": draft})
    assert bad_name.status_code == 422
