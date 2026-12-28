"""The pages show and save each job's own work, run with Streamlit's test tool against the real
backend in this process. Only Ollama is faked."""
import json
import threading
from pathlib import Path

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest
from backend.app import config, fit, services
from backend.app.main import app
from tests.test_judge import Granite
from tests.test_letter_facts import MIDDLE, Letters

PAGE = str(Path(__file__).parents[1] / "frontend" / "streamlit_app.py")
SQL = "Wrote SQL queries to check inventory records."
PRINTERS = "Answered printer tickets from 30 branch offices."
TABLEAU = "Built Tableau reports."
SUMMARY = "Looks after stock data."


class World:
    """The backend and a fake Ollama, which the page and the judge reach through requests."""

    def __init__(self, client, monkeypatch):
        self.client = client
        self.monkeypatch = monkeypatch
        self.fakes = Letters(client, monkeypatch)
        self.granite = Granite()
        self.judge_may_answer = threading.Event()
        self.judge_may_answer.set()
        self.unreachable = ()  # methods that do not reach the backend
        monkeypatch.setattr(requests.Session, "request",
                            lambda _, method, url, **options: self.send(method, url, **options))

    def send(self, method, url, timeout=None, **options):
        if url.startswith(config.settings.ollama_base_url):
            return self.granite.post(url, options["json"], timeout)
        if method.upper() in self.unreachable:
            raise requests.ConnectionError("refused")
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        if path.endswith("/judge"):
            assert self.judge_may_answer.wait(20)
        answer = self.client.request(method, path, **options)
        response = requests.Response()
        response.status_code = answer.status_code
        response._content = answer.content
        response.headers.update(answer.headers)
        return response

    def model_writes(self, *bullets):
        self.model_answers({
            "summary": "", "keywords_to_consider": ["SQL", "Docker"], "gaps": [],
            "suggested_bullets": [{"proposed_bullet": b, "evidence_ids": []} for b in bullets]})

    def model_answers(self, output):
        # The fixture of Letters puts the real function back.
        services.generate = lambda *a, **k: json.dumps(output)
        self.monkeypatch.setattr(fit.MODEL, "answer", lambda prompt, schema: json.dumps(
            {"required": [], "nice_to_have": [], "lines": []}))

    def no_model(self):
        services.generate = lambda *a, **k: pytest.fail("model called")

    def job(self, title="Data Analyst"):
        return self.fakes.job(title=title)

    def draft(self, *bullets):
        """The id of a new job with a generated draft."""
        job_id = self.job()
        self.model_writes(*bullets)
        assert self.client.post(f"/jobs/{job_id}/tailor").status_code == 200
        return job_id

    def letter(self):
        """The id of a new job with a written letter."""
        job_id = self.job()
        services.generate = self.fakes.generate
        facts = [f for f in self.fakes.suggest(job_id)["facts"] if f["suggested"]]
        assert self.fakes.write(facts, job_id).status_code == 200
        return job_id

    def saved(self, job_id, name="draft"):
        return self.client.get(f"/jobs/{job_id}/saved-work").json()[name]

    def saved_bullet(self, job_id):
        return self.saved(job_id)["draft"]["suggested_bullets"][0]


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    monkeypatch.setattr(config.settings, "ollama_judge_model", "")
    with TestClient(app) as client:
        yield World(client, monkeypatch)


@pytest.fixture
def judge(world, monkeypatch):
    monkeypatch.setattr(config.settings, "ollama_judge_model", "judge-model")
    yield world.granite
    world.judge_may_answer.set()


# --- Using the page ---------------------------------------------------------------------------

def open_page(job_id):
    """The page with this job selected, in a new session as after a refresh or restart."""
    return choose(AppTest.from_file(PAGE, default_timeout=30).run(), job_id)


def choose(page, job_id):
    return change(page, "selectbox", "Saved jobs", job_id)


def widget(page, kind, label):
    [found] = [w for w in getattr(page, kind) if w.label == label]
    return found


def change(page, kind, label, value):
    widget(page, kind, label).set_value(value).run()
    assert not page.exception
    return page


def press(page, label):
    widget(page, "button", label).click().run()
    assert not page.exception
    return page


def has_button(page, label):
    return label in [b.label for b in page.button]


def document(page):
    """Every sentence shown in the draft and the letter."""
    return " ".join(b.label.replace("\\", "") for b in page.button
                    if str(b.key).startswith("pick_"))


def ticks(page):
    return [c.value for c in page.checkbox if c.label.startswith("Include bullet")]


def shown(elements):
    return [e.value for e in elements]


# --- Switching jobs -----------------------------------------------------------------------------

def test_a_job_shows_its_own_work_and_no_other(world):
    first = world.draft(SQL)
    world.model_answers({"role_summary": SUMMARY, "requirements": [], "keywords": []})
    world.client.post(f"/jobs/{first}/analyze")
    second, empty = world.letter(), world.job()
    world.no_model()

    page = open_page(first)
    assert SQL in document(page) and MIDDLE[0] not in document(page)
    assert SUMMARY in shown(page.markdown)
    choose(page, second)
    assert MIDDLE[0] in document(page) and SQL not in document(page)
    assert SUMMARY not in shown(page.markdown)
    choose(page, empty)
    assert document(page) == ""
    choose(page, first)
    assert SQL in document(page) and SUMMARY in shown(page.markdown)


def test_an_analysis_is_kept_for_the_job_it_was_made_for(world):
    first, second = world.job(), world.job()
    world.model_answers({"role_summary": SUMMARY, "requirements": [], "keywords": []})
    page = press(open_page(first), "Analyze requirements")
    assert SUMMARY in shown(page.markdown)
    assert SUMMARY not in shown(choose(page, second).markdown)
    assert SUMMARY in shown(open_page(first).markdown)


def test_opening_a_job_that_was_already_imported_shows_its_own_work(world):
    first, second = world.draft(SQL), world.draft(PRINTERS)
    page = open_page(second)
    # As after importing the link of the first job again.
    page.session_state["import_notice"] = {
        "check_company": False, "location_shortened": False,
        "saved_job": {"id": first, "title": "Data Analyst", "company": "Contoso"}}
    page.run()
    press(page, f"Open job #{first}")
    assert document(page) == SQL
    assert widget(page, "selectbox", "Saved jobs").value == first


# --- Restoring a draft or letter --------------------------------------------------------------------

def test_edits_and_choices_are_there_after_switching_and_after_a_restart(world):
    position = world.client.post("/positions", json={
        "title": "Support Technician", "company": "Litware"}).json()["id"]
    first, second = world.draft(SQL, PRINTERS), world.draft(SQL, PRINTERS)
    world.no_model()
    page = open_page(first)
    keywords = "Keywords to list under Skills in the export"
    change(page, "text_area", "Edit", "Wrote SQL queries.")
    change(page, "selectbox", "Place under", position)
    change(page, "checkbox", "Include bullet 2", False)
    change(page, "checkbox", "**Summary**", False)
    change(page, "multiselect", keywords, ["Docker"])

    for other in (choose(page, second), open_page(second)):
        assert SQL in document(other)
        assert ticks(other) == [True, True]
        assert widget(other, "checkbox", "**Summary**").value is True
        assert widget(other, "multiselect", keywords).value == ["SQL", "Docker"]
    for again in (choose(page, first), open_page(first)):
        assert "Wrote SQL queries." in document(again) and PRINTERS in document(again)
        assert widget(again, "checkbox", "Include bullet 1").value is True
        assert widget(again, "checkbox", "Include bullet 2").value is False
        assert widget(again, "checkbox", "**Summary**").value is False
        assert widget(again, "multiselect", keywords).value == ["Docker"]
        assert widget(again, "selectbox", "Place under").value == position


def test_letter_edits_and_the_greeting_are_there_after_a_restart(world):
    first, second = world.letter(), world.letter()
    world.no_model()
    page = open_page(first)
    change(page, "text_area", "Edit", "I am applying for this role.")
    change(page, "text_input", "Greeting", "Dear Kim,")
    choose(page, second)
    assert "I am applying for this role." not in document(page)
    assert widget(page, "text_input", "Greeting").value == "Dear Hiring Manager,"
    for again in (choose(page, first), open_page(first)):
        assert "I am applying for this role." in document(again)
        assert widget(again, "text_input", "Greeting").value == "Dear Kim,"


def test_a_reopened_draft_is_checked_against_the_sources_of_now(world):
    job_id = world.draft(TABLEAU)
    world.no_model()
    assert ticks(open_page(job_id)) == [False]
    world.fakes.upload("Data Analyst, Fabrikam (2021 - Present)\n- Built Tableau reports.")
    page = open_page(job_id)
    # Without a judge its status stays "not checked", so the bullet is not ticked by itself.
    assert any(text.startswith("**No open flags") for text in shown(page.markdown))


# --- The judge ------------------------------------------------------------------------------------------

def asked(page):
    """The page's waiting request to the judge."""
    return page.session_state["draft"].judging


def when_answered(page, request):
    """The page after this answer has arrived, as its waiting part would run it."""
    request.result(20)
    page.run()
    assert not page.exception
    return page


def test_a_judge_result_is_added_and_saved(world, judge):
    judge.yes = {SQL: 0.9}
    job_id = world.draft(SQL)
    page = open_page(job_id)
    when_answered(page, asked(page))
    assert ticks(page) == [False]
    assert world.saved_bullet(job_id)["sentences"][0]["judge"] == "flagged"


def test_a_late_judge_result_does_not_replace_newer_text(world, judge):
    world.judge_may_answer.clear()
    job_id = world.draft(SQL)
    page = open_page(job_id)
    late = asked(page)
    change(page, "text_area", "Edit", "Wrote SQL queries.")
    world.judge_may_answer.set()
    when_answered(page, late)
    when_answered(page, asked(page))
    assert document(page) == "Wrote SQL queries."
    assert world.saved_bullet(job_id)["proposed_bullet"] == "Wrote SQL queries."


def test_a_late_judge_result_does_not_reach_another_job(world, judge):
    world.judge_may_answer.clear()
    first, second = world.draft(SQL), world.draft(PRINTERS)
    page = open_page(first)
    late = asked(page)
    choose(page, second)
    world.judge_may_answer.set()
    when_answered(page, late)
    when_answered(page, asked(page))
    assert document(page) == PRINTERS
    assert world.saved_bullet(first)["proposed_bullet"] == SQL
    assert world.saved_bullet(second)["proposed_bullet"] == PRINTERS


# --- Replacing and deleting --------------------------------------------------------------------------------

def test_a_first_draft_is_generated_without_asking(world):
    job_id = world.job()
    world.model_writes(SQL)
    assert document(press(open_page(job_id), "Generate draft")) == SQL


def test_the_page_asks_before_a_new_draft_replaces_a_saved_one(world):
    job_id = world.draft(SQL)
    world.no_model()
    page = press(open_page(job_id), "Generate draft")
    assert any("replaces the saved one" in text for text in shown(page.warning))
    press(page, "Keep the saved draft")
    assert document(page) == SQL and not has_button(page, "Replace the saved draft")

    world.model_writes(PRINTERS)
    press(press(page, "Generate draft"), "Replace the saved draft")
    assert document(page) == PRINTERS and not has_button(page, "Replace the saved draft")


def test_the_page_asks_before_a_new_letter_replaces_a_saved_one(world):
    job_id = world.letter()
    page = press(open_page(job_id), "Suggest facts for the letter")
    world.no_model()
    press(page, "Write letter from ticked facts")
    assert any("replaces the saved one" in text for text in shown(page.warning))
    assert MIDDLE[0] in document(page)

    services.generate = world.fakes.generate
    world.fakes.middle = MIDDLE[1:]
    press(page, "Replace the saved letter")
    assert MIDDLE[1] in document(page) and MIDDLE[0] not in document(page)
    assert world.saved(job_id, "letter")["letter"]["gaps"] == ["Tableau"]


def test_a_question_about_one_job_is_not_shown_for_another(world):
    first, second = world.draft(SQL), world.draft(PRINTERS)
    page = press(press(open_page(first), "Generate draft"), "Delete selected job")
    choose(page, second)
    assert not has_button(page, "Replace the saved draft")
    assert not has_button(page, "Delete this job")


def test_the_page_says_what_is_deleted_with_a_job_and_asks_first(world):
    kept, deleted = world.draft(SQL), world.draft(PRINTERS)
    page = press(open_page(deleted), "Delete selected job")
    assert (f"This deletes job #{deleted} with its link, status, dates, notes and resume draft. "
            "This cannot be undone.") in shown(page.warning)
    press(page, "Keep this job")
    assert len(world.client.get("/jobs").json()) == 2

    press(press(page, "Delete selected job"), "Delete this job")
    assert [job["id"] for job in world.client.get("/jobs").json()] == [kept]
    assert document(page) == SQL


# --- Changes elsewhere and failures ---------------------------------------------------------------------------

def test_a_draft_changed_in_another_window_is_not_overwritten(world):
    job_id = world.draft(SQL)
    page, other = open_page(job_id), open_page(job_id)
    change(other, "text_area", "Edit", "Wrote SQL queries.")
    change(page, "checkbox", "Include bullet 1", False)
    assert document(page) == "Wrote SQL queries."
    assert any("another window" in text for text in shown(page.error))
    assert world.saved_bullet(job_id)["proposed_bullet"] == "Wrote SQL queries."


def test_a_draft_whose_answer_the_page_missed_is_shown(world):
    # Streamlit drops the answer when the user clicks something while a draft is generated.
    job_id = world.draft(SQL)
    page = open_page(job_id)
    world.model_writes(PRINTERS)
    world.client.post(f"/jobs/{job_id}/tailor")
    assert document(page.run()) == PRINTERS


def test_a_change_that_could_not_be_saved_is_kept_and_saved_later(world):
    first, second = world.draft(SQL), world.draft(PRINTERS)
    page = open_page(first)
    world.unreachable = ("PUT",)
    change(page, "checkbox", "Include bullet 1", False)
    assert any("not saved yet" in text for text in shown(page.error))
    choose(page, second)
    assert document(page) == ""  # never the draft of the other job
    assert any("not saved yet" in text for text in shown(page.error))
    world.unreachable = ()
    page.run()
    assert document(page) == PRINTERS and not page.error
    assert ticks(open_page(first)) == [False]


def test_a_failed_edit_is_reported_when_another_job_is_opened_at_once(world, monkeypatch):
    first, second = world.draft(SQL), world.draft(PRINTERS)
    page = open_page(first)
    send = world.send

    def refuse_edits(method, url, **options):
        if url.endswith("/revise"):
            raise requests.ConnectionError("refused")
        return send(method, url, **options)
    monkeypatch.setattr(world, "send", refuse_edits)
    # Clicking the job picker leaves the box, so both can arrive in one page run.
    widget(page, "text_area", "Edit").set_value("Wrote SQL queries.")
    choose(page, second)
    assert document(page) == PRINTERS
    [error] = shown(page.error)
    assert f"draft of job #{first}" in error and "refused" in error


# --- Built files ------------------------------------------------------------------------------------------------

def assert_drops_the_file(page, build, mark, kind, label, value):
    """The built file is offered until this widget is changed."""
    press(page, build)
    assert has_button(page, mark) and page.download_button
    page.run()
    assert has_button(page, mark)
    change(page, kind, label, value)
    assert not has_button(page, mark) and not page.download_button


def test_a_built_resume_is_not_offered_once_something_in_it_changed(world):
    position = world.client.post("/positions", json={
        "title": "Support Technician", "company": "Litware"}).json()["id"]
    page = open_page(world.draft(SQL, PRINTERS))
    for kind, label, value in (
            ("text_area", "Edit", "Wrote SQL queries."),
            ("selectbox", "Place under", position),
            ("checkbox", "Include bullet 1", False),
            ("multiselect", "Keywords to list under Skills in the export", ["Docker"]),
            ("selectbox", "Template", "compact"),
            ("checkbox", "Include contact details", False)):
        assert_drops_the_file(page, "Build DOCX", "Mark resume as sent", kind, label, value)
    press(page, "Build DOCX")
    widget(page, "text_input", "Full name").set_value("Robin Vale")
    press(page, "Save profile")
    assert not has_button(page, "Mark resume as sent")


def test_unticking_the_summary_drops_the_built_resume(world):
    job_id = world.job()
    world.model_answers({"summary": "Wrote SQL queries.", "keywords_to_consider": [], "gaps": [],
                         "suggested_bullets": [{"proposed_bullet": SQL, "evidence_ids": []}]})
    world.client.post(f"/jobs/{job_id}/tailor")
    assert_drops_the_file(open_page(job_id), "Build DOCX", "Mark resume as sent",
                          "checkbox", "**Summary**", False)


def test_a_built_letter_is_not_offered_once_something_in_it_changed(world):
    page = open_page(world.letter())
    for kind, label, value in (("text_area", "Edit", "I am applying for this role."),
                               ("text_input", "Greeting", "Dear Kim,"),
                               ("text_input", "Closing", "Kind regards,"),
                               ("checkbox", "Include contact details", False)):
        assert_drops_the_file(page, "Build cover letter DOCX", "Mark letter as sent",
                              kind, label, value)
