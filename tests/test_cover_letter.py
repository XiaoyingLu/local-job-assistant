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
                                      "description": JOB,
                                      "kind_of_role": "software_engineer"}).json()["id"]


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


LONG_RESUME = RESUME + """
- Added response caching to the orders API, reducing p95 latency from 800 ms to 250 ms.
- Maintained CI/CD pipelines with GitHub Actions for 15 repositories."""
SHORT_LETTER = {"paragraphs": [
    {"text": "I am applying for the Staff Payments Engineer role at Contoso Pay.",
     "evidence_ids": []},
    {"text": "At Fabrikam I contributed to the migration of the payments service from "
             "Java to Go.", "evidence_ids": []},
], "gaps": ["Kafka"]}
CACHING = ("I also added response caching to the orders API, reducing p95 latency from "
           "800 ms to 250 ms, and maintained CI/CD pipelines with GitHub Actions for 15 "
           "repositories. ")


def longer_letter(repeat=6):
    letter = json.loads(json.dumps(SHORT_LETTER))
    letter["paragraphs"].insert(2, {"text": CACHING * repeat, "evidence_ids": []})
    return letter


def sequence(monkeypatch, *responses):
    """Make generate return the responses in order and record the prompts."""
    prompts, queue = [], list(responses)

    def fake(prompt, json_mode=False, model=None):
        prompts.append(prompt)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item)

    monkeypatch.setattr(services, "generate", fake)
    return prompts


def write(expand=None):
    return services.write_cover_letter(JOB, JOB_TITLE, COMPANY, LONG_RESUME, [], expand=expand)


def test_letter_reports_its_length():
    letter = check()
    words = sum(len(p["text"].split()) for p in LETTER["paragraphs"])
    assert letter["length"] == {"words": words, "min": 250, "max": 350,
                                "short": True, "long": False}


def test_unused_source_facts_leave_out_used_lines_and_cited_records():
    facts = services.unused_source_facts(SHORT_LETTER, LONG_RESUME, EVIDENCE)
    assert any("response caching" in f for f in facts)
    assert any("GitHub Actions" in f for f in facts)
    assert not any("migration of the payments service" in f for f in facts)
    assert not any("Fabrikam (2021" in f for f in facts)  # a title and dates, no fact
    assert any(f.startswith("[E3]") for f in facts)
    cited = {**SHORT_LETTER, "paragraphs": SHORT_LETTER["paragraphs"] + [
        {"text": "I wrote tests.", "evidence_ids": [3]}]}
    assert not any(f.startswith("[E3]") for f in
                   services.unused_source_facts(cited, LONG_RESUME, EVIDENCE))


def test_short_letter_is_lengthened_with_unused_facts(monkeypatch):
    prompts = sequence(monkeypatch, SHORT_LETTER, longer_letter())
    letter = write()
    assert len(prompts) == 2
    assert "UNUSED SOURCE FACTS" in prompts[1] and "response caching" in prompts[1]
    assert "Keep the strength of each source verb" in prompts[1]
    before = sum(len(p["text"].split()) for p in SHORT_LETTER["paragraphs"])
    assert letter["length"]["expanded_from"] == before
    assert letter["length"]["words"] > before and len(letter["paragraphs"]) == 3
    # The added paragraph is checked like the rest.
    assert all("validation" in p for p in letter["paragraphs"])


def test_lengthened_letter_with_new_claims_is_flagged(monkeypatch):
    bigger = longer_letter()
    bigger["paragraphs"][2]["text"] += "I led the Kafka rollout for 40 engineers."
    sequence(monkeypatch, SHORT_LETTER, bigger)
    validation = write()["paragraphs"][2]["validation"]
    assert validation["needs_review"] and "kafka" in validation["unsupported_job_terms"]


def test_original_letter_is_kept_when_lengthening_fails_or_is_not_longer(monkeypatch):
    sequence(monkeypatch, SHORT_LETTER, RuntimeError("Ollama timed out"))
    letter = write()
    assert len(letter["paragraphs"]) == 2 and "expanded_from" not in letter["length"]
    assert "Ollama timed out" in letter["length"]["expand_note"]
    sequence(monkeypatch, SHORT_LETTER, {"paragraphs": SHORT_LETTER["paragraphs"][:1]})
    letter = write()
    assert len(letter["paragraphs"]) == 2
    assert "not longer" in letter["length"]["expand_note"]
    sequence(monkeypatch, SHORT_LETTER, "not json")
    assert len(write()["paragraphs"]) == 2


def test_no_second_request_when_disabled_long_enough_or_nothing_unused(monkeypatch):
    prompts = sequence(monkeypatch, SHORT_LETTER)
    assert write(expand=False)["length"]["short"] and len(prompts) == 1
    monkeypatch.setattr(config.settings, "letter_expand", False)
    prompts = sequence(monkeypatch, SHORT_LETTER)
    write()
    assert len(prompts) == 1
    monkeypatch.setattr(config.settings, "letter_expand", True)
    prompts = sequence(monkeypatch, longer_letter(repeat=8))
    assert write()["length"]["words"] >= services.LETTER_EXPAND_BELOW and len(prompts) == 1
    prompts = sequence(monkeypatch, SHORT_LETTER)
    used_only = "- Contributed to the migration of the payments service from Java to Go."
    letter = services.write_cover_letter(JOB, JOB_TITLE, COMPANY, used_only, [])
    assert len(prompts) == 1 and letter["length"]["expand_note"].startswith("No unused")


def test_expand_endpoint_lengthens_an_edited_letter(client, monkeypatch):
    client.post("/resume/upload", files={"file": ("r.txt", LONG_RESUME.encode(), "text/plain")})
    job_id = create_job(client)
    edited = json.loads(json.dumps(SHORT_LETTER))
    edited["paragraphs"][1]["text"] += " I enjoyed it."
    prompts = sequence(monkeypatch, longer_letter())
    letter = client.post(f"/jobs/{job_id}/cover-letter/expand", json={"letter": edited}).json()
    assert len(prompts) == 1 and "I enjoyed it." in prompts[0]
    assert letter["length"]["expanded_from"] == sum(
        len(p["text"].split()) for p in edited["paragraphs"])
    assert client.post(f"/jobs/{job_id}/cover-letter/expand",
                       json={"letter": {"paragraphs": []}}).status_code == 400


NOISE_JOB = ("Write clearly and work closely with others at the intersection of identity and "
             "logging. Build the control plane that coordinates every network. Kafka, "
             "background jobs, writing documentation. Your background makes you further us well.")


def flagged_terms(text, company="Acme", job=NOISE_JOB):
    letter = {"paragraphs": [{"text": text, "evidence_ids": []}], "gaps": []}
    checked = validate_letter(letter, job, "", company, "Built Python services.", [])
    return checked["paragraphs"][0]["validation"]["unsupported_job_terms"]


def test_ordinary_letter_wording_is_not_a_claim():
    assert flagged_terms("I am writing to apply. My background aligns closely and well with "
                         "this role, and makes me a fit.") == []
    # The same words about real work are still claims.
    assert flagged_terms("I ran background jobs.") == ["background", "jobs"]
    assert flagged_terms("My background jobs ran daily.") == ["background", "jobs"]
    assert "writing" in flagged_terms("I enjoy writing documentation.")


def test_what_the_employer_does_is_not_a_claim():
    for text in ("I am interested in contributing to the control plane that coordinates every network.",
                 "This would allow me to contribute effectively to Acme\u2019s Kafka platform.",
                 "I admire Acme's mission of running Kafka."):
        assert flagged_terms(text) == [], text


def test_own_claims_near_an_employer_description_are_still_checked():
    for text in ("I contributed to Kafka migrations.",
                 "My experience contributing to Kafka platforms is relevant.",
                 "I am eager to contribute to the platform with my Kafka skills.",
                 "I look forward to contributing to the team by running Kafka.",
                 "I am drawn to Acme's mission, having run Kafka.",
                 "I admire Acme's mission. I ran Kafka."):
        assert "kafka" in flagged_terms(text), text


def test_self_praise_is_flagged_even_when_the_job_does_not_use_the_word():
    assert flagged_terms("I built robust Python services.") == ["robust"]
    assert flagged_terms("I have proven expertise and proficiency in Python.") == [
        "expertise", "proficiency"]
    letter = {"paragraphs": [{"text": "I built robust services.", "evidence_ids": []}], "gaps": []}
    checked = validate_letter(letter, NOISE_JOB, "", "", "Built robust services.", [])
    assert checked["paragraphs"][0]["validation"]["needs_review"] is False
