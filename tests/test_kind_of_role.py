"""Each job has a kind of role, chosen by the user, that decides how it is drafted."""
import io
import json
import sqlite3
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.main import app
from evals import run_eval

KINDS = ["solutions_engineer", "data_analyst", "software_engineer", "other"]
JOB = {"title": "Search Engineer", "company": "Example Co",
       "description": "Design retrieval pipelines in Python and mentor engineers."}


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "t.sqlite3"
    monkeypatch.setattr(config.settings, "database_path", str(path))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    return path


@pytest.fixture
def client(database):
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("kind", KINDS)
def test_kind_is_saved_with_the_job_and_returned(client, kind):
    created = client.post("/jobs", json={**JOB, "kind_of_role": kind}).json()
    assert created["kind_of_role"] == kind
    assert client.get(f"/jobs/{created['id']}").json()["kind_of_role"] == kind
    assert client.get("/jobs").json()[0]["kind_of_role"] == kind


def test_job_saved_without_a_kind_has_none_until_the_user_picks_one(client):
    job_id = client.post("/jobs", json=JOB).json()["id"]
    assert client.get(f"/jobs/{job_id}").json()["kind_of_role"] is None

    changed = client.patch(f"/jobs/{job_id}", json={"kind_of_role": "data_analyst"})
    assert changed.status_code == 200
    assert changed.json()["kind_of_role"] == "data_analyst"
    client.patch(f"/jobs/{job_id}", json={"kind_of_role": "other"})
    job = client.get(f"/jobs/{job_id}").json()
    assert job["kind_of_role"] == "other"
    assert {key: job[key] for key in JOB} == JOB


def test_unknown_kinds_and_jobs_are_rejected(client):
    assert client.post("/jobs", json={**JOB, "kind_of_role": "chef"}).status_code == 422
    job_id = client.post("/jobs", json=JOB).json()["id"]
    assert client.patch(f"/jobs/{job_id}", json={"kind_of_role": "chef"}).status_code == 422
    assert client.patch(f"/jobs/{job_id}", json={"kind_of_role": None}).status_code == 422
    assert client.patch("/jobs/9999", json={"kind_of_role": "other"}).status_code == 404


def test_existing_database_is_upgraded_without_losing_jobs(database):
    # The jobs table as created before jobs had a kind of role.
    old = sqlite3.connect(database)
    old.execute("""CREATE TABLE jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, company TEXT DEFAULT '',
        description TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    old.execute("INSERT INTO jobs VALUES (7, ?, ?, ?, '2026-01-02 03:04:05')",
                tuple(JOB.values()))
    old.commit()
    old.close()

    for _ in range(2):  # starting again on an upgraded database changes nothing
        with TestClient(app) as client:
            assert client.get("/jobs/7").json() == {
                **JOB, "id": 7, "created_at": "2026-01-02 03:04:05", "kind_of_role": None}


RESUME = """Search Engineer, Fabrikam (2021 - Present)
- Built a retrieval support assistant in Python over 4,000 documents."""
DRAFT = {
    "summary": "Engineer building retrieval systems.",
    "suggested_bullets": [
        {"proposed_bullet": "Designed a retrieval support assistant in Python over 4,000 "
                            "documents.", "evidence_ids": []},
        {"proposed_bullet": "Built a retrieval support assistant in Python over 4,000 "
                            "documents.", "evidence_ids": []},
    ],
    "keywords_to_consider": [], "gaps": ["Mentoring"],
}
LETTER = {"paragraphs": [{"text": "I built a retrieval support assistant in Python.",
                          "evidence_ids": []},
                         {"text": "I mentored 8 engineers.", "evidence_ids": []}],
          "gaps": []}


@pytest.fixture
def prompts(client, monkeypatch):
    """The prompts sent to a fake Ollama, for a client that has a resume."""
    sent = []

    def fake_generate(prompt, json_mode=False, model=None):
        sent.append(prompt)
        return json.dumps(LETTER if "cover letter" in prompt else DRAFT)

    monkeypatch.setattr(services, "generate", fake_generate)
    monkeypatch.setattr(config.settings, "letter_expand", False)
    client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    return sent


@pytest.mark.parametrize("path, body", [
    ("tailor", None), ("cover-letter", None), ("cover-letter/expand", {"letter": LETTER})])
def test_drafting_without_a_kind_asks_for_one_and_does_not_guess(client, prompts, path, body):
    job_id = client.post("/jobs", json=JOB).json()["id"]
    refused = client.post(f"/jobs/{job_id}/{path}", json=body)
    assert refused.status_code == 400
    assert "kind of role" in refused.json()["detail"]
    assert prompts == []
    assert client.get(f"/jobs/{job_id}").json()["kind_of_role"] is None

    client.patch(f"/jobs/{job_id}", json={"kind_of_role": "other"})
    assert client.post(f"/jobs/{job_id}/{path}", json=body).status_code == 200


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_flags_the_same_claims(client, prompts, kind):
    job_id = client.post("/jobs", json={**JOB, "kind_of_role": kind}).json()["id"]

    draft = client.post(f"/jobs/{job_id}/tailor").json()
    assert "Reviewing code is not mentoring" in prompts[0]
    designed, built = [b["validation"] for b in draft["suggested_bullets"]]
    assert designed["unsupported_job_terms"] == ["designed"] and designed["needs_review"]
    assert not built["needs_review"]
    summary = client.post(f"/jobs/{job_id}/recheck", json={"draft": draft}).json()[
        "validation_summary"]
    assert {key: summary[key] for key in ("bullets", "bullets_needing_review",
                                          "bullets_with_evidence")} == {
        "bullets": 2, "bullets_needing_review": 1, "bullets_with_evidence": 0}

    letter = client.post(f"/jobs/{job_id}/cover-letter/recheck", json={"letter": LETTER}).json()
    built, mentored = [p["validation"] for p in letter["paragraphs"]]
    assert not built["needs_review"]
    assert mentored["unsupported_job_terms"] == ["mentored"]
    assert mentored["unsupported_numbers"] == ["8"]
    rechecked = client.post(f"/jobs/{job_id}/cover-letter/recheck", json={"letter": letter})
    assert rechecked.json()["validation_summary"]["paragraphs_needing_review"] == 1

    export = client.post(f"/jobs/{job_id}/export", json={
        "summary": draft["summary"],
        "bullets": [b["proposed_bullet"] for b in draft["suggested_bullets"]]})
    assert export.status_code == 200
    text = [p.text for p in Document(io.BytesIO(export.content)).paragraphs]
    assert draft["summary"] in text
    assert all(b["proposed_bullet"] in text for b in draft["suggested_bullets"])
    assert "kind of role" not in " ".join(text).lower() and kind not in " ".join(text)


def drafted_job(client, kind):
    job_id = client.post("/jobs", json={**JOB, "kind_of_role": kind}).json()["id"]
    assert client.post(f"/jobs/{job_id}/tailor").status_code == 200
    return job_id


@pytest.mark.parametrize("kind, restates", [
    ("solutions_engineer", True), ("data_analyst", True),
    ("software_engineer", False), ("other", False)])
def test_only_solutions_and_data_jobs_are_asked_to_restate_source_facts(client, prompts, kind, restates):
    drafted_job(client, kind)
    [prompt] = prompts
    for rule in ("coursework", "Do not praise", "which source facts to choose",
                 '"skilled in', "Do not mention the target job"):
        assert (rule in prompt) == restates, rule
    # Today's rules on verbs, numbers, merged facts and gaps hold for every kind.
    for rule in ("Reviewing code is not mentoring", "Use only numbers that appear",
                 "combine facts from different lines", "goes in gaps"):
        assert rule in prompt


NOTE = "Ask Sam, who ran the calls."


@pytest.mark.parametrize("kind, sent", [
    ("solutions_engineer", False), ("data_analyst", False),
    ("software_engineer", True), ("other", True)])
def test_evidence_note_is_sent_only_for_software_and_other_jobs(client, prompts, kind, sent):
    client.post("/experience", json={
        "category": "Demo", "company": "Fabrikam", "content": "Joined four onboarding calls.",
        "skills": ["Python"], "evidence_note": NOTE, "verified": True})
    job_id = drafted_job(client, kind)
    if sent:  # letters for the other jobs are covered in test_letter_facts.py
        client.post(f"/jobs/{job_id}/cover-letter")
        client.post(f"/jobs/{job_id}/cover-letter/expand", json={"letter": LETTER})
    assert len(prompts) == (3 if sent else 1)
    for prompt in prompts:
        assert "Joined four onboarding calls." in prompt
        assert (NOTE in prompt) == sent
        assert ("Evidence note" in prompt) == sent


def test_draft_of_a_job_without_a_kind_can_still_be_rechecked(client, prompts):
    # A draft made before the upgrade may still be open when its job has no kind.
    job_id = client.post("/jobs", json=JOB).json()["id"]
    draft = client.post(f"/jobs/{job_id}/recheck", json={"draft": DRAFT}).json()
    assert [b["validation"]["needs_review"] for b in draft["suggested_bullets"]] == [True, False]


@pytest.mark.parametrize("task", ["resume", "letter"])
def test_evals_select_prompts_and_checks_by_name(tmp_path, monkeypatch, capsys, task):
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    options = ["--task", task, "--case", "scope_inflation", "--rules", "original"]
    assert run_eval.main(["--mock", *options]) == 0
    [report] = tmp_path.glob("*.json")
    assert json.loads(report.read_text())["rules"] == "original"
    capsys.readouterr()

    assert run_eval.main(["--recheck", str(report), "--rules", "original"]) == 0
    assert "FLAG" in capsys.readouterr().out


@pytest.mark.parametrize("rules, restates", [("original", False), ("sentence", True)])
def test_evals_can_still_draft_with_the_original_prompt(tmp_path, monkeypatch, rules, restates):
    sent = []

    def fake_generate(prompt, json_mode=False, model=None):
        sent.append(prompt)
        return json.dumps(DRAFT)

    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(services, "generate", fake_generate)
    run_eval.main(["--case", "scope_inflation", "--rules", rules])
    [prompt] = sent
    assert ("Do not mention the target job" in prompt) == restates
    assert ("Evidence note" in prompt) != restates


def test_eval_cases_do_not_include_files_in_subfolders(tmp_path, monkeypatch):
    private = tmp_path / "private"
    (private / "runs").mkdir(parents=True)
    (tmp_path / "bundled.json").write_text('{"name": "bundled"}')
    (private / "mine.json").write_text('{"name": "mine"}')
    (private / "runs" / "saved.json").write_text('{"drafts": []}')
    monkeypatch.setattr(run_eval, "CASES_DIR", tmp_path)
    monkeypatch.setattr(run_eval, "PRIVATE_DIR", private)
    assert run_eval.load_cases() == [{"name": "bundled"}, {"name": "mine", "_private": True}]


def test_evals_reject_an_unknown_set_name():
    with pytest.raises(SystemExit):
        run_eval.main(["--mock", "--rules", "no-such-set"])
