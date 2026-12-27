"""The files the user says they sent, kept with the job, through the HTTP API."""
import io
import sqlite3
import zipfile
from datetime import date
from json import dumps

import pymupdf
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app import config, ollama_client, services
from backend.app.main import app
from tests.test_judge import Granite
from tests.test_letter_facts import Letters, ticked

JOB = {"title": "Search Engineer", "company": "Example Co",
       "description": "Design retrieval pipelines in Python and mentor engineers."}
TODAY = date.today().isoformat()
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MB = 1024 * 1024
CLAIM = "Ran 40 Kubernetes clusters for Example Hosting."  # in no source


@pytest.fixture
def database(tmp_path, monkeypatch):
    path = tmp_path / "t.sqlite3"
    monkeypatch.setattr(config.settings, "database_path", str(path))
    return path


@pytest.fixture
def client(database):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def job_id(client):
    return client.post("/jobs", json=JOB).json()["id"]


def build(client, job_id):
    response = client.post(f"/jobs/{job_id}/export", json={
        "summary": "Search engineer.", "bullets": ["Built a search index."],
        "template": "classic"})
    assert response.status_code == 200
    return response.content


def docx(text="A made-up resume."):
    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def pdf(size=0, **options):
    """A PDF of one page, filled up to a size in bytes."""
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "A made-up letter.")
    data = document.tobytes(**options)
    return data + b"\n" * (size - len(data))


def send(client, job_id, content, name="resume.docx"):
    return client.post(f"/jobs/{job_id}/sent-files", files={"file": (name, content)})


def listed(client, job_id):
    return client.get(f"/jobs/{job_id}/sent-files").json()


def download(client, job_id, file_id):
    return client.get(f"/jobs/{job_id}/sent-files/{file_id}")


def test_only_a_file_marked_as_sent_is_kept_and_byte_for_byte(client, job_id):
    built = build(client, job_id)
    assert listed(client, job_id) == []

    kept = send(client, job_id, built, "tailored-search-engineer.docx")

    assert kept.status_code == 201
    [file] = listed(client, job_id)
    assert file == kept.json() == {
        "id": file["id"], "job_id": job_id, "filename": "tailored-search-engineer.docx",
        "size": len(built), "added_on": TODAY}
    response = download(client, job_id, file["id"])
    assert response.content == built
    assert response.headers["content-type"] == DOCX_TYPE
    assert 'filename="tailored-search-engineer.docx"' in response.headers["content-disposition"]


def test_a_sent_file_stays_the_same_when_the_profile_and_sources_change(client, database):
    client.put("/profile", json={"full_name": "Robin Example", "email": "robin@example.com"})
    client.post("/resume/upload", files={"file": ("old.txt", b"Built a search index.")})
    job_id = client.post("/jobs", json=JOB).json()["id"]
    built = build(client, job_id)
    file_id = send(client, job_id, built).json()["id"]

    client.put("/profile", json={"full_name": "Robin Changed", "email": "new@example.com"})
    client.post("/resume/upload", files={"file": ("new.txt", b"Wrote a different resume.")})
    assert build(client, job_id) != built

    with TestClient(app) as restarted:
        assert download(restarted, job_id, file_id).content == built


def test_a_pdf_can_be_kept_too(client, job_id):
    content = pdf()
    file_id = send(client, job_id, content, "Letter.PDF").json()["id"]
    response = download(client, job_id, file_id)
    assert response.content == content
    assert response.headers["content-type"] == "application/pdf"
    protected = pdf(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="made-up", owner_pw="other")
    assert send(client, job_id, protected, "protected.pdf").status_code == 201


def zip_file(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name.replace("__", "/"), text)
    return buffer.getvalue()


@pytest.mark.parametrize("name, content, reason", [
    ("resume.txt", b"plain text", "DOCX or PDF"),
    ("resume", docx(), "DOCX or PDF"),
    ("resume.docm", docx(), "DOCX or PDF"),
    ("resume.docx", pdf(), "not a DOCX"),
    ("resume.pdf", docx(), "not a PDF"),
    ("resume.docx", b"plain text", "not a DOCX"),
    ("resume.docx", zip_file(notes="hello"), "not a DOCX"),
    ("resume.docx", docx()[:-200], "not a DOCX"),
    ("resume.pdf", b"plain text", "not a PDF"),
    ("resume.pdf", b"%PDF-1.7\n", "not a PDF"),
    ("resume.pdf", b"", "empty"),
])
def test_other_files_are_refused_with_a_reason(client, job_id, name, content, reason):
    refused = send(client, job_id, content, name)
    assert refused.status_code == 400
    assert reason in refused.json()["detail"]
    assert listed(client, job_id) == []
    assert client.get(f"/jobs/{job_id}").json()["status"] == "saved"


def test_a_file_of_10_mb_is_kept_and_a_larger_one_refused(client, job_id):
    assert send(client, job_id, pdf(10 * MB), "a.pdf").status_code == 201
    refused = send(client, job_id, pdf(10 * MB + 1), "b.pdf")
    assert refused.status_code == 413
    assert "10 MB" in refused.json()["detail"]
    assert [f["filename"] for f in listed(client, job_id)] == ["a.pdf"]


@pytest.mark.parametrize("before, after", [
    ({}, ("applied", TODAY)),
    ({"date_applied": "2026-04-01"}, ("applied", "2026-04-01")),
    ({"status": "applied"}, ("applied", None)),
    ({"status": "interviewing", "date_applied": "2026-04-01"}, ("interviewing", "2026-04-01")),
    ({"status": "offer"}, ("offer", None)),
    ({"status": "rejected"}, ("rejected", None)),
    ({"status": "withdrawn"}, ("withdrawn", None)),
])
def test_what_marking_as_sent_does_to_the_application(client, job_id, before, after):
    if before:
        client.patch(f"/jobs/{job_id}", json=before)
    send(client, job_id, docx())
    job = client.get(f"/jobs/{job_id}").json()
    assert (job["status"], job["date_applied"]) == after


def test_marking_the_same_file_twice_keeps_it_once(client, job_id):
    content = docx()
    first = send(client, job_id, content).json()
    assert send(client, job_id, content).json() == first
    send(client, job_id, content, "other-name.docx")
    send(client, job_id, docx("Another text."))
    assert len(listed(client, job_id)) == 3


def test_a_file_added_by_mistake_can_be_deleted(client, job_id):
    mistake = send(client, job_id, docx("Wrong file.")).json()["id"]
    right = send(client, job_id, docx("Right file.")).json()["id"]
    assert client.delete(f"/jobs/{job_id}/sent-files/{mistake}").status_code == 204
    assert [f["id"] for f in listed(client, job_id)] == [right]
    assert download(client, job_id, mistake).status_code == 404
    assert client.delete(f"/jobs/{job_id}/sent-files/{mistake}").status_code == 404


def test_a_sent_file_belongs_to_one_job(client, job_id):
    other = client.post("/jobs", json=JOB).json()["id"]
    file_id = send(client, job_id, docx()).json()["id"]
    assert listed(client, other) == []
    assert download(client, other, file_id).status_code == 404
    assert client.delete(f"/jobs/{other}/sent-files/{file_id}").status_code == 404
    assert client.get(f"/jobs/{other}").json()["status"] == "saved"
    assert len(listed(client, job_id)) == 1


def test_a_missing_job_has_no_sent_files(client):
    assert send(client, 99, docx()).status_code == 404
    assert client.get("/jobs/99/sent-files").status_code == 404


def test_deleting_a_job_deletes_its_sent_files_only(client, database, job_id):
    other = client.post("/jobs", json=JOB).json()["id"]
    send(client, job_id, docx("Goes away."))
    kept = send(client, other, docx("Stays.")).json()
    assert client.delete(f"/jobs/{job_id}").status_code == 204
    assert client.get(f"/jobs/{job_id}/sent-files").status_code == 404
    assert listed(client, other) == [kept]
    with sqlite3.connect(database) as conn:  # the API cannot show the files of a deleted job
        assert conn.execute("SELECT job_id FROM sent_files").fetchall() == [(other,)]


@pytest.mark.parametrize("name, shown", [
    ("Résumé Robin.docx", "Résumé Robin.docx"),
    ("../../etc/resume.docx", "resume.docx"),
    ("C:\\Users\\robin\\resume.docx", "resume.docx"),
    ("re\u202esume\x7f.docx", "resume.docx"),
    ("a" * 400 + ".docx", "a" * 145 + ".docx"),
    ("..docx", "sent-file.docx"),
])
def test_a_file_name_is_not_trusted(client, job_id, name, shown):
    file = send(client, job_id, docx(), name).json()
    assert file["filename"] == shown
    header = download(client, job_id, file["id"]).headers["content-disposition"]
    assert header.startswith('attachment; filename="')
    assert header.isascii() and header.isprintable()


def test_a_file_name_cannot_add_to_the_download_header(client, job_id):
    # Written out by hand, since clients escape these characters.
    body = (b'--x\r\nContent-Disposition: form-data; name="file"; '
            b'filename="a\\"; filename=evil.exe; b.docx"\r\n\r\n' + docx() + b"\r\n--x--\r\n")
    kept = client.post(f"/jobs/{job_id}/sent-files", content=body,
                       headers={"content-type": "multipart/form-data; boundary=x"})
    assert kept.status_code == 201, kept.text
    response = download(client, job_id, kept.json()["id"])
    header = response.headers["content-disposition"]
    assert header.count('"') == 2
    assert header.split('"')[1].endswith("b.docx")
    assert response.headers["x-content-type-options"] == "nosniff"


def test_the_job_list_and_the_job_do_not_carry_files(client, job_id):
    before = client.get("/jobs").json()[0].keys(), client.get(f"/jobs/{job_id}").json().keys()
    send(client, job_id, docx())
    after = client.get("/jobs").json()[0].keys(), client.get(f"/jobs/{job_id}").json().keys()
    assert before == after


def test_an_existing_database_gets_sent_files_without_losing_jobs(client, database, job_id):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE sent_files")
    with TestClient(app) as upgraded:
        assert upgraded.get(f"/jobs/{job_id}").json()["title"] == JOB["title"]
        assert send(upgraded, job_id, docx()).status_code == 201



def draft_and_check(path, monkeypatch, sent):
    """What the app answers about one job, and what it asks the drafting model and the judge.
    The drafts claim something that only the sent file says."""
    judge = Granite()
    monkeypatch.setattr(ollama_client.requests, "post", judge.post)
    monkeypatch.setattr(config.settings, "ollama_judge_model", "judge-model")
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    monkeypatch.setattr(config.settings, "database_path", str(path))
    with TestClient(app) as client:
        letters = Letters(client, monkeypatch)
        letters.middle = [CLAIM]
        job_id = letters.job()
        if sent:
            assert send(client, job_id, docx(CLAIM)).status_code == 201

        def ask(path, body=None):
            response = client.post(f"/jobs/{job_id}/{path}", json=body)
            assert response.status_code == 200, response.text
            return response.json()

        facts = ask("cover-letter/facts")
        letter = ask("cover-letter", {"facts": ticked(facts)})
        monkeypatch.setattr(services, "generate", lambda prompt, json_mode=False, model=None: (
            letters.prompts.append(prompt) or dumps({
                "summary": CLAIM, "keywords_to_consider": [], "gaps": [],
                "suggested_bullets": [{"proposed_bullet": CLAIM, "evidence_ids": []}]})))
        draft = ask("tailor")
        answers = [draft, letter, ask("recheck", {"draft": draft}), ask("judge", {"draft": draft}),
                   ask("cover-letter/recheck", {"letter": letter}), ask("judge", {"letter": letter})]
    return [facts, *answers], letters.prompts, judge.requests


def test_no_draft_check_or_judge_uses_a_sent_file(tmp_path, monkeypatch):
    without = draft_and_check(tmp_path / "without.sqlite3", monkeypatch, sent=False)
    with_file = draft_and_check(tmp_path / "with.sqlite3", monkeypatch, sent=True)
    assert with_file == without
    [_, *answers], prompts, judged = with_file
    assert len(prompts) == 3 and judged
    assert not any("Kubernetes" in prompt for prompt in prompts)
    assert all(a["validation_summary"]["sentences_needing_attention"] for a in answers)
