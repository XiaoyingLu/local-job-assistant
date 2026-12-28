"""Marking files as sent, uploading and deleting them, and the warning before a job is
deleted, on the pages with the real backend in this process."""
from datetime import date

import streamlit as st
from backend.app import main
from tests.pages import tab
from tests.test_applications_page import (  # noqa: F401
    HERE, add_job, assert_selected, backend, change, open_page, widget,
)
from tests.test_letter_facts import Letters
from tests.test_sent_files import docx, download, listed, pdf, send
from tests.test_sentence_flags import RESUME


def click(page, label):
    widget(page, "button", label).click().run()
    assert not page.exception


def shown_files(page):
    return [t.value for t in tab(page, "Applications").text]


def open_draft(backend, monkeypatch, job_id):
    """The page with a draft of one bullet and a letter of one paragraph for this job."""
    backend.post("/resume/upload", files={"file": ("r.txt", RESUME.encode())})
    backend.patch(f"/jobs/{job_id}", json={"kind_of_role": "data_analyst"})
    text = "Wrote SQL queries to check inventory records."
    draft = backend.post(f"/jobs/{job_id}/recheck", json={"draft": {
        "summary": "", "keywords_to_consider": [], "gaps": [],
        "suggested_bullets": [{"proposed_bullet": text, "evidence_ids": []}]}}).json()
    monkeypatch.setattr(main.sentence_checks, "tailor_resume", lambda *a, **k: draft)
    monkeypatch.setattr(main.settings, "ollama_judge_model", "")
    monkeypatch.setattr(main.settings, "ollama_embed_model", "")
    page = open_page()
    change(page, "selectbox", HERE, job_id)
    click(page, "Generate draft")
    return page


def built_files(monkeypatch):
    """The bytes of every DOCX the backend builds."""
    files, build = [], main.build_resume_docx

    def keep(**options):
        files.append(build(**options))
        return files[-1]
    monkeypatch.setattr(main, "build_resume_docx", keep)
    return files


def test_a_built_resume_is_kept_only_when_marked_and_for_its_own_job(backend, monkeypatch):
    built = built_files(monkeypatch)
    first, second = add_job(backend, "Analyst"), add_job(backend, "Engineer")
    page = open_draft(backend, monkeypatch, first)
    click(page, "Build DOCX")
    assert listed(backend, first) == []

    change(page, "selectbox", HERE, second)  # another job never offers this file
    assert "Mark resume as sent" not in [b.label for b in page.button]
    change(page, "selectbox", HERE, first)
    click(page, "Build DOCX")
    count = len(built)
    click(page, "Mark resume as sent")

    [file] = listed(backend, first)
    assert len(built) == count  # not built again
    assert download(backend, first, file["id"]).content == built[-1]
    assert file["filename"] == f"tailored-analyst-{first}.docx"
    assert listed(backend, second) == []
    job = backend.get(f"/jobs/{first}").json()
    assert (job["status"], job["date_applied"]) == ("applied", date.today().isoformat())
    assert backend.get(f"/jobs/{second}").json()["status"] == "saved"


def test_a_built_letter_can_be_marked_as_sent(backend, monkeypatch):
    monkeypatch.setattr(main.settings, "ollama_judge_model", "")
    monkeypatch.setattr(main.settings, "ollama_embed_model", "")
    job_id = Letters(backend, monkeypatch).job()
    built, build = [], main.build_cover_letter_docx
    monkeypatch.setattr(main, "build_cover_letter_docx",
                        lambda **options: built.append(build(**options)) or built[-1])
    page = open_page()
    for label in ("Suggest facts for the letter", "Write letter from ticked facts",
                  "Build cover letter DOCX"):
        click(page, label)
    assert listed(backend, job_id) == []
    click(page, "Mark letter as sent")
    [file] = listed(backend, job_id)
    assert file["filename"] == f"cover-letter-data-analyst-{job_id}.docx"
    assert [download(backend, job_id, file["id"]).content] == built
    assert f"Kept as sent with job #{job_id}." in [s.value for s in tab(page, "Cover letter").success]


def test_a_file_edited_elsewhere_can_be_uploaded_as_sent(backend):
    job_id = add_job(backend, "Analyst")
    page = open_page()
    content = pdf()
    page.file_uploader(key=f"sent_upload_{job_id}").upload("my_*letter*.pdf", content)
    click(page, "Keep as sent")
    [file] = listed(backend, job_id)
    assert download(backend, job_id, file["id"]).content == content
    assert shown_files(page) == ["my_*letter*.pdf"]
    assert widget(page, "selectbox", "Status").value == "applied"
    assert widget(page, "date_input", "Date applied").value == date.today()
    page.run()
    assert len(listed(backend, job_id)) == 1


def test_a_kept_file_is_fetched_for_download_unchanged(backend, monkeypatch):
    offered = []
    monkeypatch.setattr(st, "download_button", lambda label, **options: offered.append(options))
    content = docx()
    send(backend, add_job(backend, "Analyst"), content, "resume.docx")
    open_page()
    [button] = offered
    assert button["file_name"] == "resume.docx"
    assert button["data"]() == content


def test_a_refused_upload_says_why(backend):
    job_id = add_job(backend, "Analyst")
    page = open_page()
    click(page, "Keep as sent")
    assert "Choose a file first." in [e.value for e in tab(page, "Applications").error]
    page.file_uploader(key=f"sent_upload_{job_id}").upload("letter.pdf", b"plain text")
    click(page, "Keep as sent")
    assert any("not a PDF" in e.value for e in tab(page, "Applications").error)
    assert listed(backend, job_id) == []


def test_each_job_shows_its_own_sent_files_and_one_can_be_deleted(backend):
    first, second = add_job(backend, "Analyst"), add_job(backend, "Engineer")
    wrong = send(backend, first, docx("Wrong."), "wrong.docx").json()
    send(backend, first, docx("Right."), "right.docx")
    page = open_page()
    assert shown_files(page) == []
    change(page, "selectbox", HERE, first)
    assert shown_files(page) == ["wrong.docx", "right.docx"]
    page.button(key=f"delete_sent_{wrong['id']}").click().run()
    assert not page.exception
    assert shown_files(page) == ["right.docx"]
    assert [f["filename"] for f in listed(backend, first)] == ["right.docx"]
    assert_selected(page, first)


def test_deleting_a_job_with_sent_files_warns_and_asks_first(backend):
    job_id = add_job(backend, "Analyst")
    send(backend, job_id, docx("One."))
    send(backend, job_id, docx("Two."))
    page = open_page()
    click(page, "Delete selected job")
    assert (f"This deletes job #{job_id} with its link, status, dates, notes and 2 sent files. "
            "This cannot be undone.") in [w.value for w in tab(page, "Job description").warning]
    assert len(backend.get("/jobs").json()) == 1
    click(page, "Delete this job")
    assert backend.get("/jobs").json() == []
