"""A draft keeps the tense of its source: a job the user still has stays in the present. Tested
through the HTTP API with only Ollama faked."""
import json
import pytest
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.main import app

RESUME = """Robin Vale
EXPERIENCE
Delivery Planner, Fabrikam (2021 - Present)
- Book and check deliveries for a shop with 900 customers.
- Write the weekly van schedule in Excel and send it to four drivers.
- Log lost parcels and repair requests in the depot system.
- Raised on-time deliveries from 70% to 85% by calling customers a day before.
Stock Assistant, Litware (2018 - 2021)
- Counted garden tools in two warehouses every month."""


@pytest.fixture
def draft_of(tmp_path, monkeypatch):
    """The app's answer to a request when the model replies with the given text."""
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    with TestClient(app) as client:
        def upload(resume):
            client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
        upload(RESUME)
        job = client.post("/jobs", json={"title": "Planner", "company": "Contoso",
                                         "description": "Plan deliveries and keep records.",
                                         "kind_of_role": "other"}).json()

        def ask(path, reply, **body):
            monkeypatch.setattr(services, "generate", lambda *args, **kwargs: json.dumps(reply))
            response = client.post(f"/jobs/{job['id']}/{path}", **body)
            assert response.status_code == 200, response.text
            return response.json()
        ask.upload = upload
        yield ask


def resume_draft(draft_of, bullet, summary=""):
    return draft_of("tailor", {"summary": summary, "keywords_to_consider": [], "gaps": [],
                               "suggested_bullets": [{"proposed_bullet": bullet, "evidence_ids": []}]})


@pytest.mark.parametrize("written, kept", [
    ("Booked and checked deliveries for a shop with 900 customers.",
     "Book and check deliveries for a shop with 900 customers."),
    ("Wrote the weekly van schedule in Excel and sent it to four drivers.",
     "Write the weekly van schedule in Excel and send it to four drivers."),
])
def test_a_bullet_about_a_current_job_stays_in_the_present(draft_of, written, kept):
    [bullet] = resume_draft(draft_of, written)["suggested_bullets"]
    assert bullet["proposed_bullet"] == kept
    assert [s["text"] for s in bullet["sentences"]] == [kept] and bullet["sentences"][0]["flags"] == []


def test_a_summary_keeps_the_tense_of_its_sources(draft_of):
    draft = resume_draft(draft_of, "Counted garden tools in two warehouses every month.",
                         "Booked and checked deliveries for a shop with 900 customers. "
                         "Raised on-time deliveries from 70% to 85% by calling customers a day before.")
    assert draft["summary"] == (
        "Book and check deliveries for a shop with 900 customers. "
        "Raised on-time deliveries from 70% to 85% by calling customers a day before.")
    assert draft["summary_sentences"][0]["text"] == (
        "Book and check deliveries for a shop with 900 customers.")


def letter_text(draft_of, text):
    suggested = draft_of("cover-letter/facts", {"facts": [], "gaps": []})["facts"]
    kept = [{key: fact[key] for key in ("record_id", "text", "employer")} for fact in suggested]
    letter = draft_of("cover-letter", {"paragraphs": [{"text": text, "evidence_ids": []}]},
                      json={"facts": kept})
    return letter["paragraphs"][1]["text"]


@pytest.mark.parametrize("written, kept", [
    ("At Fabrikam, as a Delivery Planner, I booked and checked deliveries for a shop with 900 "
     "customers. I also wrote the weekly van schedule in Excel and sent it to four drivers.",
     "At Fabrikam, as a Delivery Planner, I book and check deliveries for a shop with 900 "
     "customers. I also write the weekly van schedule in Excel and send it to four drivers."),
    ("Additionally, I wrote the weekly van schedule in Excel.",
     "Additionally, I write the weekly van schedule in Excel."),
])
def test_a_letter_keeps_the_tense_of_its_sources(draft_of, written, kept):
    assert letter_text(draft_of, written) == kept


@pytest.mark.parametrize("written", [
    # Work of an earlier job, or a finished piece of work in the current one.
    "Counted garden tools in two warehouses every month.",
    "Raised on-time deliveries from 70% to 85% by calling customers a day before.",
    # Two facts in one sentence, one of them in the past.
    "Booked deliveries for a shop with 900 customers and counted garden tools.",
    # Another verb than the source's.
    "Arranged and checked deliveries for a shop with 900 customers.",
    # A verb that the source has only as a noun: the claim must stay for the checks to flag.
    "Logged lost parcels in the depot system and repaired them.",
    # Not a plain past tense.
    "Have booked and checked deliveries for a shop with 900 customers.",
    "Previously booked and checked deliveries for a shop with 900 customers.",
    # Somebody else's work.
    "Drivers booked and checked deliveries for a shop with 900 customers.",
])
def test_other_sentences_stay_as_the_model_wrote_them(draft_of, written):
    [bullet] = resume_draft(draft_of, written)["suggested_bullets"]
    assert bullet["proposed_bullet"] == written


def test_what_the_user_writes_is_not_changed(draft_of):
    draft = resume_draft(draft_of, "Book and check deliveries for a shop with 900 customers.")
    edited = "Booked and checked deliveries for a shop with 900 customers."
    draft["suggested_bullets"][0]["proposed_bullet"] = edited
    checked = draft_of("recheck", {}, json={"draft": draft})
    assert checked["suggested_bullets"][0]["proposed_bullet"] == edited


OTHER_LINES = """Robin Vale
EXPERIENCE
Office Clerk, Fabrikam (2021 - Present)
- Head office reception, post and visitor records for the depot.
- Answer customer calls and coach bookings by phone for three regions.
- Plan weekly van routes for drivers in Excel.
- Check sales reports and process customer refunds in SAP.
Stock Assistant, Litware (2018 - 2021)
- Counted garden tools in two warehouses every month."""


@pytest.mark.parametrize("written, flagged", [
    # The source has the word as a noun, so the draft's verb is made up.
    ("Headed office reception, post and visitor records for the depot.", "headed"),
    ("Answered customer calls and coached bookings by phone for three regions.", "coached"),
    # Over, by the sentence's own words.
    ("Planned weekly van routes for drivers in Excel last year.", None),
    ("Planned weekly van routes for drivers in Excel from 2018 to 2021.", None),
    # Not what the user did, or not only.
    ("Planned by a colleague, weekly van routes for drivers in Excel.", None),
    ("Planned weekly van routes for drivers in Excel, then put prices online.", None),
    ("Checked processed customer refunds and sales reports in SAP.", None),
])
def test_a_rewrite_never_hides_a_flag_or_changes_what_is_said(draft_of, written, flagged):
    draft_of.upload(OTHER_LINES)
    [bullet] = resume_draft(draft_of, written)["suggested_bullets"]
    assert bullet["proposed_bullet"] == written
    if flagged:
        assert flagged in [flag["word"] for flag in bullet["sentences"][0]["flags"]]


def test_work_placed_at_another_employer_keeps_its_tense(draft_of):
    written = "At Litware, I booked and checked deliveries for a shop with 900 customers."
    assert letter_text(draft_of, written) == written
