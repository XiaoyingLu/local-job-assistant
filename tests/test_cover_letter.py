"""Cover letter drafts: generation, checks, re-check and DOCX export."""
import io
import json
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.db import init_db
from backend.app.main import app
from backend.app.services import validate_letter

RESUME = """Jordan Lee
Software Engineer, Fabrikam (2021 - Present)
- Contributed to the migration of the payments service from Java to Go.
- Wrote integration tests for 120 checkout API endpoints."""
JOB_TITLE, COMPANY = "Staff Payments Engineer", "Contoso Pay"
JOB = ("Join Contoso Pay as a Staff Payments Engineer. Lead migrations to Go, mentor "
       "engineers and run Kafka. We value a strong testing culture and growth.")
EVIDENCE = [{"id": 3, "category": "Testing", "company": "Fabrikam", "project": "Checkout tests",
             "role": "Software Engineer", "start_date": "2022", "end_date": "2023",
             "content": "Wrote Go integration tests covering 120 checkout API endpoints.",
             "skills": ["Go"], "evidence_note": "", "verified": True}]
LETTER = {
    "paragraphs": [
        {"text": "I am excited to apply for the Staff Payments Engineer role at Contoso Pay "
                 "and would welcome the opportunity to join your team.", "evidence_ids": []},
        {"text": "At Fabrikam I contributed to the migration of the payments service from "
                 "Java to Go and wrote Go integration tests covering 120 checkout API "
                 "endpoints.", "evidence_ids": [3]},
        {"text": "I led the Go migration, mentored 8 engineers and ran Kafka.",
         "evidence_ids": [9]},
    ],
    "gaps": ["Kafka is not shown in the sources"],
}


def check(letter=LETTER):
    return validate_letter(json.loads(json.dumps(letter)), JOB, JOB_TITLE, COMPANY, RESUME,
                           EVIDENCE)


def test_naming_the_role_and_letter_phrasing_are_not_flagged():
    paragraphs = check()["paragraphs"]
    assert paragraphs[0]["validation"]["needs_review"] is False
    assert paragraphs[1]["validation"]["needs_review"] is False


def test_unsupported_scope_numbers_skills_and_ids_are_flagged():
    letter = check()
    validation = letter["paragraphs"][2]["validation"]
    assert validation["unsupported_job_terms"] == ["kafka", "led", "mentored"]
    assert validation["unsupported_numbers"] == ["8"]
    assert validation["invalid_evidence_ids"] == [9]
    assert letter["validation_summary"] == {"paragraphs": 3, "paragraphs_needing_review": 1}
    assert letter["evidence_index"] == {"3": "Checkout tests — Software Engineer"}


def test_accepted_words_apply_to_letters():
    letter = validate_letter(json.loads(json.dumps(LETTER)), JOB, JOB_TITLE, COMPANY, RESUME,
                             EVIDENCE, {"unsupported_job_terms": {"kafka"}})
    validation = letter["paragraphs"][2]["validation"]
    assert validation["accepted_terms"] == ["kafka"]
    assert "kafka" not in validation["unsupported_job_terms"]



def test_phrases_about_the_employer_are_not_claims():
    letter = {"paragraphs": [
        {"text": "This matches your emphasis on Kafka and mentoring engineers.", "evidence_ids": []},
        {"text": "Given your focus on Kafka, I ran Kafka clusters.", "evidence_ids": []},
    ], "gaps": []}
    first, second = check(letter)["paragraphs"]
    assert first["validation"]["needs_review"] is False
    # The candidate's own claim after the comma is still checked.
    assert second["validation"]["unsupported_job_terms"] == ["kafka"]


def test_own_claims_after_an_employer_phrase_are_still_checked():
    for text in ("I was drawn to your platform because I led Kafka migrations.",
                 "Your focus on payments matches my work running Kafka.",
                 "I admire your testing culture, having run Kafka for years."):
        letter = {"paragraphs": [{"text": text, "evidence_ids": []}], "gaps": []}
        validation = check(letter)["paragraphs"][0]["validation"]
        assert "kafka" in validation["unsupported_job_terms"], text


def test_agentic_matches_agent_in_the_sources():
    job = "Build agentic workflows and lead an agentic-first approach."
    resume = "Built an enterprise LLM agent backend with FastAPI."
    letter = {"paragraphs": [{"text": "I built agentic workflows with FastAPI.",
                              "evidence_ids": []}], "gaps": []}
    checked = validate_letter(letter, job, "", "", resume, [])
    assert checked["paragraphs"][0]["validation"]["needs_review"] is False


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    prompts = []

    def fake_generate(prompt, json_mode=False, model=None):
        prompts.append(prompt)
        return json.dumps(LETTER)

    monkeypatch.setattr(services, "generate", fake_generate)
    init_db()
    with TestClient(app) as test_client:
        test_client.prompts = prompts
        yield test_client


def create_job(client):
    return client.post("/jobs", json={"title": JOB_TITLE, "company": COMPANY,
                                      "description": JOB}).json()["id"]


def test_cover_letter_requires_a_resume(client):
    assert client.post(f"/jobs/{create_job(client)}/cover-letter").status_code == 400


def test_cover_letter_endpoint_uses_only_verified_evidence(client):
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    record = {k: v for k, v in EVIDENCE[0].items() if k != "id"}
    verified_id = client.post("/experience", json=record).json()["id"]
    unverified = {**record, "content": "Ran Kafka clusters.", "verified": False}
    unverified_id = client.post("/experience", json=unverified).json()["id"]
    job_id = create_job(client)
    letter = client.post(f"/jobs/{job_id}/cover-letter").json()
    prompt = client.prompts[0]
    assert f"[E{verified_id}] Company:" in prompt and f"[E{unverified_id}] Company:" not in prompt
    assert "Reviewing code is not mentoring" in prompt and JOB_TITLE in prompt
    # The recorded letter cites E3, which is not the id the record got here.
    assert [p["validation"]["needs_review"] for p in letter["paragraphs"]] == [False, True, True]
    assert letter["paragraphs"][1]["validation"]["invalid_evidence_ids"] == [3]
    assert letter["retrieval"]["mode"] == "all"


def test_invalid_model_output_is_a_502(client, monkeypatch):
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    monkeypatch.setattr(services, "generate",
                        lambda prompt, json_mode=False, model=None: '{"paragraphs": []}')
    assert client.post(f"/jobs/{create_job(client)}/cover-letter").status_code == 502


def test_recheck_validates_edited_paragraphs_without_the_model(client, monkeypatch):
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    job_id = create_job(client)
    letter = client.post(f"/jobs/{job_id}/cover-letter").json()
    # No evidence records exist here, so the cited E3 is invalid until removed.
    assert letter["paragraphs"][1]["validation"]["invalid_evidence_ids"] == [3]
    letter["paragraphs"][1]["evidence_ids"] = []
    letter["paragraphs"][2]["text"] = "I contributed to the Go migration."
    letter["paragraphs"][2]["evidence_ids"] = []
    monkeypatch.setattr(services, "generate", lambda *a, **k: pytest.fail("model called"))
    checked = client.post(f"/jobs/{job_id}/cover-letter/recheck", json={"letter": letter}).json()
    assert [p["validation"]["needs_review"] for p in checked["paragraphs"]] == [False, False, False]
    bad = client.post(f"/jobs/{job_id}/cover-letter/recheck", json={"letter": {}})
    assert bad.status_code == 400


def test_export_builds_a_letter_with_contact_and_signature(client):
    client.put("/profile", json={"full_name": "Jordan Lee", "email": "jordan@example.com"})
    job_id = create_job(client)
    response = client.post(f"/jobs/{job_id}/cover-letter/export", json={
        "paragraphs": ["First paragraph.", " ", "Second paragraph."],
        "greeting": "Dear Payments Team,",
    })
    assert response.status_code == 200
    assert "cover-letter-staff-payments-engineer" in response.headers["content-disposition"]
    lines = [p.text for p in Document(io.BytesIO(response.content)).paragraphs]
    assert lines[0] == "Jordan Lee" and "jordan@example.com" in lines[1]
    assert f"Re: {JOB_TITLE} at {COMPANY}" in lines
    body = lines[lines.index("Dear Payments Team,") + 1:]
    assert body == ["First paragraph.", "Second paragraph.", "Sincerely,", "Jordan Lee"]


def test_export_without_contact_or_text(client):
    client.put("/profile", json={"full_name": "Jordan Lee"})
    job_id = create_job(client)
    response = client.post(f"/jobs/{job_id}/cover-letter/export",
                           json={"paragraphs": ["Body."], "include_contact": False})
    lines = [p.text for p in Document(io.BytesIO(response.content)).paragraphs]
    assert "Jordan Lee" not in lines and "Body." in lines
    empty = client.post(f"/jobs/{job_id}/cover-letter/export", json={"paragraphs": [" "]})
    assert empty.status_code == 400
