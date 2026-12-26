"""Confirming a borderline rewording for one source fact, through the HTTP API with Ollama faked."""
import pytest
from backend.app.db import connect
from backend.app.matching import canonical
from tests.test_sentence_flags import RECORD, RESUME, SENTENCE_KINDS, Api, api, flags  # noqa: F401

ANALYZED = "Analyzed inventory records with SQL queries."
OTHER_FACT = "Analyzed printer tickets from 30 branch offices."
BORDERLINE = {"analyzed": ("borderline_rewording", True)}


def confirm(api, draft, text, word, job_id=None, body=None):
    """Confirm a word in one sentence of a draft or letter, as it is shown there."""
    key = "letter" if "paragraphs" in draft else "draft"
    passages = [p["sentences"] for p in draft.get("suggested_bullets", draft.get("paragraphs"))]
    [source] = [s["source"] for p in passages + [draft.get("summary_sentences", [])]
                for s in p if s["text"] == text]
    return api.client.post(f"/jobs/{job_id or api.job()}/confirmations", json={
        key: draft, "sentence": text, "word": word, "source": source, **(body or {})})


def confirm_analyzed(api):
    response = confirm(api, api.resume_draft(ANALYZED), ANALYZED, "analyzed")
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_a_confirmed_word_is_accepted_in_later_drafts_of_the_same_fact(api, kind):
    assert flags(api.sentence(ANALYZED)) == BORDERLINE
    confirm_analyzed(api)
    later = api.sentence("Analyzed inventory records after each nightly import.", kind=kind)
    assert later["flags"] == [] and later["confirmed_words"] == ["analyzed"]
    letter = api.letter("I analyzed inventory records with SQL queries.", kind=kind)
    assert letter["paragraphs"][0]["sentences"][0]["flags"] == []


def test_a_confirmed_word_is_still_flagged_for_another_fact(api):
    confirm_analyzed(api)
    assert flags(api.sentence(OTHER_FACT)) == BORDERLINE


# --- Sources that change --------------------------------------------------------------

def upload(api, resume):
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})


def earlier(sentence):
    [found] = [f.get("earlier_confirmation") for f in sentence["flags"]]
    return found


def test_editing_the_resume_line_lapses_the_confirmation_and_the_flag_says_why(api):
    confirm_analyzed(api)
    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    sentence = api.sentence(ANALYZED)
    assert flags(sentence) == BORDERLINE
    assert earlier(sentence) == {
        "reason": "source_changed", "employer": "Fabrikam",
        "source_text": "Wrote SQL queries to check inventory records after each nightly import."}
    # Another fact was never confirmed, so nothing is said about it.
    assert earlier(api.sentence(OTHER_FACT)) is None
    # Putting the confirmed text back makes the confirmation apply again.
    upload(api, RESUME)
    assert api.sentence(ANALYZED)["flags"] == []


def test_other_edits_to_the_resume_leave_the_confirmation_in_place(api):
    confirm_analyzed(api)
    upload(api, RESUME.replace("30 branch", "40 branch").replace(
        "check inventory records", "check  inventory\nrecords"))
    assert api.sentence(ANALYZED)["flags"] == []


def test_editing_a_record_lapses_its_confirmation(api):
    text = "As a volunteer, explained the returns screen to warehouse supervisors."
    description = "You explained many different things every single day."
    draft = api.resume_draft(text, description=description)
    assert confirm(api, draft, text, "explained", api.job(description=description)).status_code == 201
    assert api.sentence(text, description=description)["flags"] == []
    api.client.put(f"/experience/{api.record_id}", json={
        **RECORD, "content": "Showed two warehouse supervisors the returns screen."})
    sentence = api.sentence(text, description=description)
    assert flags(sentence) == {"explained": ("borderline_rewording", True)}
    assert earlier(sentence) == {"reason": "source_changed", "source_text": RECORD["content"],
                                 "employer": "Northwind"}


def test_a_changed_source_is_mentioned_when_the_word_can_no_longer_be_confirmed(api):
    confirm_analyzed(api)
    upload(api, RESUME.replace("Wrote SQL queries to check", "Assisted with SQL queries to check"))
    sentence = api.sentence(ANALYZED)
    assert flags(sentence) == {"analyzed": ("scope_verb", False)}
    assert earlier(sentence)["reason"] == "source_changed"


# --- Words confirmed for every source ---------------------------------------------------

def confirmed_before(*words):
    """Words confirmed for all work, as an earlier version of the app saved them."""
    with connect() as conn:
        conn.executemany("INSERT INTO accepted_terms (term_key, kind, word, note) "
                         "VALUES (?, ?, ?, '')",
                         [(canonical(word), kind, word) for word, kind in words])


def test_earlier_confirmed_words_are_listed_and_removed_but_not_added(api):
    confirmed_before(("designed", "unsupported_job_terms"))
    [term] = api.client.get("/accepted-terms").json()
    assert term["word"] == "designed"
    added = api.client.post("/accepted-terms", json={"words": ["led"], "kind": term["kind"]})
    assert added.status_code == 405
    assert api.client.delete(f"/accepted-terms/{term['id']}").status_code == 204
    assert api.client.get("/accepted-terms").json() == []
    assert api.client.delete(f"/accepted-terms/{term['id']}").status_code == 404


@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_words_confirmed_everywhere_clear_nothing_but_are_mentioned(api, kind):
    confirmed_before(*((word, check) for word in ("analyzed", "led")
                       for check in ("unsupported_job_terms", "unsupported_actions")))
    sentence = api.sentence(ANALYZED, kind=kind)
    assert flags(sentence) == BORDERLINE and sentence["confirmed_words"] == []
    assert earlier(sentence) == {"reason": "confirmed_everywhere"}
    [led] = [f for f in api.sentence("Led the nightly import of inventory records.")["flags"]
             if f["word"] == "led"]
    assert led["confirmable"] is False and "earlier_confirmation" not in led

    confirm_analyzed(api)
    assert api.sentence(ANALYZED)["flags"] == []
    assert len(api.client.get("/accepted-terms").json()) == 4


# --- Refusals ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, word", [
    ("Led the nightly import of inventory records.", "led"),
    ("Migrated billing services to Docker.", "migrated"),
    ("Reduced invoice page load time from 6 seconds to 1 second.", "1"),
    ("Wrote Tableau queries to check inventory records.", "tableau"),
    ("Wrote complex SQL queries to check inventory records.", "complex"),
    ("Wrote SQL queries to check inventory records, improving accuracy.", "accuracy"),
    ("Analyzed penguins.", "analyzed"),  # no source fact
    ("Wrote SQL queries to check inventory records.", "wrote"),  # not flagged
])
def test_a_flag_that_is_not_confirmable_is_refused(api, text, word):
    assert confirm(api, api.resume_draft(text), text, word).status_code == 400
    assert api.client.get("/confirmations").json() == []


def test_a_draft_cannot_declare_its_own_flags_confirmable(api):
    text = "Led the nightly import of inventory records."
    draft = api.resume_draft(text)
    for f in draft["suggested_bullets"][0]["sentences"][0]["flags"]:
        f.update(confirmable=True, kind="borderline_rewording")
    assert confirm(api, draft, text, "led").status_code == 400


def test_a_source_that_changed_since_the_draft_was_shown_is_refused(api):
    draft = api.resume_draft(ANALYZED)
    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    assert confirm(api, draft, ANALYZED, "analyzed").status_code == 409


def test_a_request_needs_one_draft_or_letter(api):
    draft = api.resume_draft(ANALYZED)
    assert confirm(api, draft, ANALYZED, "analyzed", body={"draft": None}).status_code == 400
    assert confirm(api, draft, ANALYZED, "analyzed",
                   body={"letter": {"paragraphs": []}}).status_code == 400


# --- Letters, summaries and the list ------------------------------------------------------

def test_a_word_can_be_confirmed_in_a_letter_or_a_summary(api):
    text = f"I {ANALYZED.lower().replace('sql', 'SQL')}"
    letter = api.letter(text)
    assert confirm(api, letter, text, "analyzed").status_code == 201
    letter = api.client.post(f"/jobs/{api.job()}/cover-letter/recheck",
                             json={"letter": letter}).json()
    assert letter["paragraphs"][0]["sentences"][0]["flags"] == []

    [confirmation] = api.client.get("/confirmations").json()
    api.client.delete(f"/confirmations/{confirmation['id']}")
    draft = api.resume_draft("Wrote SQL queries.", summary=ANALYZED)
    assert confirm(api, draft, ANALYZED, "analyzed").status_code == 201
    draft = api.client.post(f"/jobs/{api.job()}/recheck", json={"draft": draft}).json()
    assert draft["summary_sentences"][0]["flags"] == []


def test_confirmations_are_listed_and_removed(api):
    saved = confirm_analyzed(api)
    assert confirm_analyzed(api)["id"] == saved["id"]  # confirming twice saves one
    [listed] = api.client.get("/confirmations").json()
    assert (listed["id"], listed["word"], listed["applies"]) == (saved["id"], "analyzed", True)
    assert listed["source"] == {
        "type": "resume", "record_id": None, "employer": "Fabrikam",
        "text": "Wrote SQL queries to check inventory records after each nightly import."}

    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    assert [c["applies"] for c in api.client.get("/confirmations").json()] == [False]
    upload(api, RESUME)

    assert api.client.delete(f"/confirmations/{saved['id']}").status_code == 204
    assert api.client.get("/confirmations").json() == []
    assert flags(api.sentence(ANALYZED)) == BORDERLINE
    assert api.client.delete(f"/confirmations/{saved['id']}").status_code == 404


# --- Which fact a sentence restates -------------------------------------------------------

def recheck_with(api, text, *record_ids):
    """The sentence of a draft made from only these records, as when retrieval left others out."""
    draft = {**api.resume_draft(text), "evidence_index": {str(i): "" for i in record_ids}}
    draft = api.client.post(f"/jobs/{api.job()}/recheck", json={"draft": draft}).json()
    return draft["suggested_bullets"][0]["sentences"][0]


def test_a_confirmation_does_not_spread_to_a_record_the_draft_was_not_given(api):
    confirm_analyzed(api)
    content = "Presented inventory records for a hospital audit."
    api.client.post("/experience", json={
        **RECORD, "role": "Technician", "company": "Litware", "content": content})
    sentence = recheck_with(api, "Analyzed inventory records for a hospital audit.", api.record_id)
    assert sentence["source"]["text"] == content
    assert flags(sentence)["analyzed"] == BORDERLINE["analyzed"]


def test_a_record_repeating_a_resume_line_is_the_same_fact(api):
    confirm_analyzed(api)
    record_id = api.client.post("/experience", json={
        **RECORD, "role": "Software Engineer", "company": "Fabrikam",
        "content": "Wrote SQL queries to check inventory records after each nightly import.",
    }).json()["id"]
    sentence = api.sentence(ANALYZED, ids=[record_id])
    assert sentence["source"]["record_id"] == record_id and sentence["flags"] == []


def test_the_same_text_under_another_employer_is_another_fact(api):
    confirm_analyzed(api)
    upload(api, RESUME.replace("Fabrikam", "Tailspin"))
    sentence = api.sentence(ANALYZED)
    assert flags(sentence) == BORDERLINE
    assert earlier(sentence)["employer"] == "Fabrikam"


def test_a_line_kept_under_another_employer_does_not_hide_the_change(api):
    confirm_analyzed(api)
    line = "- Wrote SQL queries to check inventory records after each nightly import."
    upload(api, RESUME.replace(line, "- Wrote SQL queries to check inventory records weekly.")
           .replace("SKILLS", f"{line}\nSKILLS"))
    sentence = api.sentence("Analyzed inventory records weekly with SQL queries.")
    assert sentence["source"]["employer"] == "Fabrikam"
    assert earlier(sentence)["reason"] == "source_changed"


def test_a_larger_edit_of_a_resume_line_is_still_recognised(api):
    confirm_analyzed(api)
    upload(api, RESUME.replace(
        "Wrote SQL queries to check inventory records after each nightly import.",
        "Queried inventory records with Python."))
    assert earlier(api.sentence("Analyzed inventory records."))["reason"] == "source_changed"
