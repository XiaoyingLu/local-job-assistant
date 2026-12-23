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


def test_save_letter_case_with_allowed_terms_and_name_from_resume(client, tmp_path):
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    job_id = client.post("/jobs", json={"title": "Platform Engineer", "company": "Hooli",
        "description": "Operate Kubernetes clusters at Hooli for our platform teams."}).json()["id"]
    letter = {"paragraphs": [{"text": "At Globex Corporation I ran Kubernetes clusters.",
                              "evidence_ids": [], "validation": {"needs_review": True}}],
              "gaps": []}
    response = client.post(f"/jobs/{job_id}/eval-case", json={
        "name": "letter-real", "letter": letter, "allowed_terms": ["Operated", "operated"]})
    assert response.status_code == 201, response.text
    warnings = " ".join(response.json()["warnings"])
    assert "first line" in warnings and "employer names were not replaced" in warnings
    case = json.loads((tmp_path / "private" / "letter-real.json").read_text())
    assert "Jordan" not in json.dumps(case) and "Hooli" not in json.dumps(case)
    assert case["job"]["company"].startswith("Company ")
    assert case["expect"]["allowed_terms"] == ["operated"]
    assert case["mock_letter_response"]["paragraphs"] == [
        {"text": "At Globex Corporation I ran Kubernetes clusters.", "evidence_ids": []}]
    assert "mock_response" not in case
    assert client.post(f"/jobs/{job_id}/eval-case", json={"name": "empty-case"}).status_code == 400


def test_resume_name_only_accepts_a_name_like_first_line():
    from backend.app.eval_capture import resume_name
    assert resume_name("\n  Sam (Lee) Park\nEngineer") == "Sam (Lee) Park"
    assert resume_name("sam@mail.test | 555 0100\nSam Park") == ""
    for line in ("Senior Software Engineer", "Curriculum Vitae", "Professional Summary",
                 "jordan lee"):
        assert resume_name(line + "\nmore") == "", line


def test_case_keeps_only_the_verified_records_the_model_was_given():
    from backend.app.eval_capture import build_eval_case

    def record(i, verified):
        return {"id": i, "category": "c", "company": "", "project": "", "role": "",
                "start_date": "", "end_date": "", "content": f"fact {i}", "skills": [],
                "evidence_note": "", "verified": verified}
    evidence = [record(1, True), record(2, True), record(3, False)]
    job = {"title": "Engineer", "description": "Build things."}
    draft = {"summary": "", "suggested_bullets": [], "evidence_index": {"1": "fact 1"}}
    case, _ = build_eval_case("c1", job, "Jordan Lee\nBuilt things.", evidence, {}, [],
                              draft=draft)
    assert [e["id"] for e in case["evidence"]] == [1, 3]
    assert case["expect"]["excluded_evidence_ids"] == [3]
    case, _ = build_eval_case("c2", job, "Jordan Lee", evidence, {}, [], draft=draft,
                              supplied_ids={2})
    assert [e["id"] for e in case["evidence"]] == [2, 3]


def test_capture_cli_generates_and_saves_private_cases(client, tmp_path, monkeypatch, capsys):
    from backend.app import services
    from evals import capture
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    job_id = client.post("/jobs", json={"title": "Platform Engineer", "company": "Hooli",
        "description": "Operate Kubernetes clusters at Hooli and manage Terraform."}).json()["id"]
    with pytest.raises(SystemExit):  # no kind of role chosen yet
        capture.main(["--job", str(job_id), "--name", "cli-case"])
    assert "no kind of role" in capsys.readouterr().err
    client.patch(f"/jobs/{job_id}", json={"kind_of_role": "software_engineer"})
    responses = {
        "draft": {"summary": "Platform engineer.", "keywords_to_consider": [], "gaps": ["Terraform"],
                  "suggested_bullets": [{"proposed_bullet": "Managed Terraform for 40 services.",
                                         "evidence_ids": []}]},
        "letter": {"paragraphs": [{"text": "I ran Kubernetes clusters for 40 services.",
                                   "evidence_ids": []}], "gaps": []},
    }
    monkeypatch.setattr(services, "generate", lambda prompt, json_mode=False, model=None: json.dumps(
        responses["letter" if "cover letter" in prompt else "draft"]))
    assert capture.main(["--job", str(job_id), "--name", "cli-case", "--repeat", "2",
                         "--forbid", "terraform", "--allow", "ran"]) == 0
    out = capsys.readouterr().out
    assert "unsupported_job_terms: managed, terraform" in out
    for name in ("cli-case-1", "cli-case-2"):
        case = json.loads((tmp_path / "private" / f"{name}.json").read_text())
        assert case["mock_response"]["suggested_bullets"][0]["proposed_bullet"]
        assert case["mock_letter_response"]["paragraphs"]
        assert case["expect"]["allowed_terms"] == ["ran"] and "Hooli" not in json.dumps(case)
    assert capture.main(["--job", str(job_id), "--name", "cli-case-1", "--task", "letter"]) == 1


def test_capture_cli_can_choose_the_rules_for_a_job_without_a_kind(client, tmp_path, monkeypatch):
    from backend.app import services
    from evals import capture
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    job_id = client.post("/jobs", json={"title": "Platform Engineer", "company": "Hooli",
        "description": "Operate Kubernetes clusters at Hooli and manage Terraform."}).json()["id"]
    monkeypatch.setattr(services, "generate", lambda *a, **k: json.dumps(
        {"paragraphs": [{"text": "I ran Kubernetes clusters.", "evidence_ids": []}], "gaps": []}))
    assert capture.main(["--job", str(job_id), "--name", "named-rules", "--task", "letter",
                         "--rules", "original"]) == 0
    assert (tmp_path / "private" / "named-rules.json").exists()
