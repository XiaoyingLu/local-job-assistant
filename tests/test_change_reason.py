"""The user's own reason for changing role: saved per kind of role, put in a letter word for
word, and neither checked nor sent to a model. Through the HTTP API with only Ollama faked."""
import io
import json
import pytest
from docx import Document
from backend.app import judge, services
from tests.test_letter_facts import (  # noqa: F401
    CLOSING, MIDDLE, NEW_KINDS as CHOSEN_FACT_KINDS, OPENING, body, letters, ticked,
)

KINDS = ["solutions_engineer", "data_analyst", "software_engineer", "other"]
# Nothing in it has a source, and "[E1]" looks like a citation of a record.
REASON = ("I led 40 people through Kubernetes [E1], and I miss working with data.\n"
          "Tableau is what I want to do next.")


# --- Saving -------------------------------------------------------------------------------

def test_a_reason_is_saved_for_one_kind_of_role(letters):
    assert letters.client.get("/change-reasons").json() == dict.fromkeys(KINDS, "")
    saved = letters.client.put("/change-reasons/data_analyst", json={"reason": REASON})
    assert saved.status_code == 200
    assert letters.client.get("/change-reasons").json() == {
        **dict.fromkeys(KINDS, ""), "data_analyst": REASON}


def test_a_saved_reason_can_be_replaced_and_removed(letters):
    for reason in (REASON, "I like maps.", "  "):
        letters.client.put("/change-reasons/other", json={"reason": reason})
        assert letters.client.get("/change-reasons").json()["other"] == reason.strip()


def test_a_reason_needs_a_known_kind_of_role(letters):
    assert letters.client.put("/change-reasons/astronaut",
                              json={"reason": REASON}).status_code == 422


# --- In a letter --------------------------------------------------------------------------

def write(letters, kind="data_analyst", **fields):
    """A new letter for a new job of a kind of role, and the job's id."""
    job_id = letters.job(kind)
    if kind in CHOSEN_FACT_KINDS:
        fields["facts"] = ticked(letters.suggest(job_id))
    response = letters.client.post(f"/jobs/{job_id}/cover-letter", json=fields)
    assert response.status_code == 200, response.text
    return response.json(), job_id


def after_opening(kind, reason=REASON):
    whole = [OPENING, *MIDDLE, CLOSING] if kind in CHOSEN_FACT_KINDS else MIDDLE
    return [whole[0], reason, *whole[1:]]


@pytest.mark.parametrize("kind", KINDS)
def test_the_reason_follows_the_opening_word_for_word_and_is_exported(letters, kind):
    letter, job_id = write(letters, kind, reason=REASON)
    assert body(letter) == after_opening(kind)
    export = letters.client.post(f"/jobs/{job_id}/cover-letter/export",
                                 json={"paragraphs": body(letter)})
    lines = [p.text for p in Document(io.BytesIO(export.content)).paragraphs]
    assert lines[lines.index("Dear Hiring Manager,") + 2] == REASON


@pytest.mark.parametrize("kind", KINDS)
def test_the_reason_changes_nothing_else_about_a_letter(letters, kind):
    """No flags, no count and no length come from it, when writing or re-checking."""
    plain, _ = write(letters, kind)
    letter, job_id = write(letters, kind, reason=REASON)
    checked = letters.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                                  json={"letter": letter}).json()
    for output in (letter, checked):
        reason = output["paragraphs"].pop(1)
        assert reason["text"] == REASON and reason["part"] == "reason"
        assert reason["sentences"] == [] and not reason["validation"]["needs_review"]
        assert output["paragraphs"] == plain["paragraphs"]
        assert output["length"] == plain["length"]
        assert output["validation_summary"] == plain["validation_summary"]


@pytest.mark.parametrize("kind", KINDS)
def test_the_reason_never_reaches_a_model(letters, monkeypatch, kind):
    asked = []
    monkeypatch.setattr(judge, "chat", lambda request: asked.append(json.dumps(request)) or {})
    letters.client.put(f"/change-reasons/{kind}", json={"reason": REASON})
    letter, job_id = write(letters, kind, reason=REASON)
    if kind in CHOSEN_FACT_KINDS:
        judged = letters.client.post(f"/jobs/{job_id}/judge", json={"letter": letter}).json()
        assert body(judged) == after_opening(kind) and asked
    else:
        longer = letters.client.post(f"/jobs/{job_id}/cover-letter/expand",
                                     json={"letter": letter}).json()
        assert body(longer) == after_opening(kind)
    assert letters.prompts
    for request in letters.prompts + asked:
        assert "Kubernetes" not in request and "miss working" not in request


def test_an_edit_for_one_letter_leaves_the_saved_reason_and_is_not_checked(letters):
    letters.client.put("/change-reasons/data_analyst", json={"reason": "I like maps."})
    letter, job_id = write(letters, reason="I led maps [E2].")
    assert body(letter)[1] == "I led maps [E2]."
    letter["paragraphs"][1]["text"] = "I managed 9 maps [E3]."
    checked = letters.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                                  json={"letter": letter}).json()
    assert body(checked)[1] == "I managed 9 maps [E3]."
    assert not checked["paragraphs"][1]["validation"]["needs_review"]
    assert letters.client.get("/change-reasons").json()["data_analyst"] == "I like maps."


@pytest.mark.parametrize("fields", [{}, {"reason": ""}, {"reason": " \n"}])
def test_a_letter_without_a_reason_gives_none(letters, fields):
    letter, _ = write(letters, **fields)
    assert body(letter) == [OPENING, *MIDDLE, CLOSING]


@pytest.mark.parametrize("kind", KINDS)
def test_a_model_cannot_pass_its_text_off_as_the_reason(letters, monkeypatch, kind):
    claim = "I led 40 people through Kubernetes."

    def generate(prompt, **options):
        reply = json.loads(letters.generate(prompt, **options))
        return json.dumps({**reply, "paragraphs": [{"text": claim, "part": "reason"}]})
    monkeypatch.setattr(services, "generate", generate)
    letter, job_id = write(letters, kind)
    checked = letters.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                                  json={"letter": letter}).json()
    for output in (letter, checked):
        [paragraph] = [p for p in output["paragraphs"] if p["text"] == claim]
        assert paragraph["validation"]["needs_review"]


def test_the_reason_is_left_out_of_an_evaluation_case(letters, monkeypatch, tmp_path):
    monkeypatch.setattr("backend.app.config.settings.eval_private_dir", str(tmp_path))
    letter, job_id = write(letters, reason=REASON)
    saved = letters.client.post(f"/jobs/{job_id}/eval-case",
                                json={"name": "made_up", "letter": letter}).json()
    with open(saved["path"]) as file:
        case = json.load(file)
    assert len(case["mock_letter_response"]["paragraphs"]) == 4
    assert "miss working" not in json.dumps(case)
