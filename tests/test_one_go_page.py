"""Saving a job, making its checklist and drafting with one button, with Streamlit's test tool, the
real backend and a faked Ollama."""
import pytest
import requests
from streamlit.testing.v1 import AppTest
from backend.app import services
from backend.app.db import connect
from tests.pages import tab
from tests.test_saved_work_page import PAGE, SQL, SUMMARY, document, shown, world  # noqa: F401

BUTTON = "Save, analyze and draft"
POSTING = "Requirements\n- Writes SQL queries\n- 3 years of office work"
RESUME = f"Robin Vale\nEXPERIENCE\nData Analyst, Contoso (2020 - Present)\n- {SQL}"
STEPS = ("/jobs", "/analyze", "/tailor")


@pytest.fixture
def steps(world):  # noqa: F811
    """The requests of the three steps, in order. broken has the ends of those that fail."""
    world.fakes.upload(RESUME)
    model(world)
    world.steps, world.broken = [], ()
    send = world.send

    def watched(method, url, **options):
        end = "/" + url.rsplit("/", 1)[1]
        if method.upper() == "POST" and end in STEPS:
            world.steps.append(end)
            if end in world.broken:
                raise requests.ConnectionError(f"{end} is broken")
        return send(method, url, **options)

    world.monkeypatch.setattr(requests.Session, "request",
                              lambda _, method, url, **options: watched(method, url, **options))
    return world


def model(world):  # noqa: F811
    world.model_answers({
        "role_summary": SUMMARY, "summary": "", "keywords_to_consider": [], "gaps": [],
        "suggested_bullets": [{"proposed_bullet": SQL, "evidence_ids": []}]})


def job_tab(page):
    return tab(page, "Job description")


def go(description=POSTING, kind="data_analyst", page=None):
    page = page or AppTest.from_file(PAGE, default_timeout=60).run()
    form = job_tab(page)
    next(w for w in form.text_input if w.label == "Job title").set_value("Stock Analyst")
    next(w for w in form.text_area if w.label.startswith("Paste")).set_value(description)
    next(w for w in form.selectbox if w.key == "new_job_kind").set_value(kind)
    next(b for b in form.button if b.label == BUTTON).click().run()
    assert not page.exception
    return page


def text(page, kind):
    return " ".join(shown(getattr(job_tab(page), kind)))


def jobs(world):  # noqa: F811
    return world.client.get("/jobs").json()


def test_one_button_saves_analyzes_and_drafts(steps):
    page = go()
    [job] = jobs(steps)
    assert (job["title"], job["kind_of_role"]) == ("Stock Analyst", "data_analyst")
    assert steps.steps == list(STEPS)
    assert page.session_state["job_id"] == job["id"]
    assert "Writes SQL queries" in text(page, "markdown")
    assert SQL in document(page)
    assert f"job #{job['id']}" in text(page, "success")
    assert "Tailored draft" in text(page, "success")
    assert not job_tab(page).error
    # The form is ready for the next job.
    assert next(w for w in job_tab(page).text_area if w.label.startswith("Paste")).value == ""


def test_nothing_runs_again_on_a_later_page_run(steps):
    page = go().run()
    assert steps.steps == list(STEPS)
    assert "Tailored draft" in text(page, "success")  # until another job is chosen


def test_the_message_goes_when_another_job_is_chosen(steps):
    other = steps.job()
    page = go()
    next(w for w in page.selectbox if w.label == "Saved jobs").set_value(other).run()
    assert not page.exception and not job_tab(page).success


def test_a_kind_of_role_is_needed_before_anything_is_saved(steps):
    page = go(kind=None)
    assert "Choose the kind of role" in text(page, "error")
    assert jobs(steps) == [] and steps.steps == []


def test_a_resume_is_needed_before_anything_is_saved(steps):
    with connect() as conn:
        conn.execute("DELETE FROM resumes")
    page = go()
    assert "Import your resume" in text(page, "error")
    assert jobs(steps) == [] and steps.steps == []


def test_when_saving_fails_nothing_else_runs_and_the_form_stays(steps):
    page = go(description="Too short")
    assert "Not saved. Description" in text(page, "error")
    assert steps.steps == ["/jobs"]
    assert next(w for w in job_tab(page).text_area if w.label.startswith("Paste")).value == "Too short"


def test_the_draft_is_still_made_when_the_analysis_fails(steps):
    steps.broken = ("/analyze",)
    page = go()
    assert steps.steps == list(STEPS)
    assert "No checklist was made" in text(page, "error")
    assert "/analyze is broken" in text(page, "error")
    assert "“Analyze requirements”" in text(page, "error")
    assert "draft" in text(page, "success") and "checklist" not in text(page, "success")
    assert SQL in document(page)


def test_the_checklist_is_kept_when_the_draft_fails(steps):
    steps.broken = ("/tailor",)
    page = go()
    assert "No draft was made" in text(page, "error") and "/tailor is broken" in text(page, "error")
    assert "Writes SQL queries" in text(page, "markdown")
    assert document(page) == ""


def test_an_error_goes_once_the_missing_part_is_made(steps):
    steps.broken = ("/analyze",)
    page = go()
    steps.broken = ()
    next(b for b in job_tab(page).button if b.label == "Analyze requirements").click().run()
    assert not page.exception and not job_tab(page).error


def test_a_model_error_is_shown_in_the_backends_words(steps):
    def fail(*args, **options):
        raise RuntimeError("Cannot reach Ollama")
    services.generate = fail
    page = go()
    assert text(page, "error").count("Cannot reach Ollama") == 2
    assert len(jobs(steps)) == 1


def test_no_score_is_shown(steps):
    page = go()
    everything = " ".join(text(page, kind) for kind in ("markdown", "success", "info", "caption"))
    assert "%" not in everything and "score" not in everything.lower()


def test_saving_alone_runs_nothing_else(steps):
    page = AppTest.from_file(PAGE, default_timeout=60).run()
    form = job_tab(page)
    next(w for w in form.text_area if w.label.startswith("Paste")).set_value(POSTING)
    next(b for b in form.button if b.label == "Save job description").click().run()
    assert steps.steps == ["/jobs"] and len(jobs(steps)) == 1
