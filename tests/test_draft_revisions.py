"""Changing one sentence of a draft or letter, or its source, through the HTTP API with
Ollama faked."""
import pytest
from backend.app.services import resume_lines
from tests.test_confirmations import ANALYZED, confirm_analyzed, earlier, upload
from tests.test_sentence_flags import RECORD, RESUME, Api, api, flags  # noqa: F401

QUERIES = "Wrote SQL queries to check inventory records after each nightly import."
TICKETS = "Answered printer tickets from 30 branch offices."
AT_FABRIKAM = ("At Fabrikam, as a Software Engineer, I wrote SQL queries to check inventory records. "
               "I answered printer tickets from 30 branch offices.")
AT_LITWARE = "At Litware, as a Support Technician, I answered printer tickets from 30 branch offices."


def revise(api, output, action, index=0, sentence=0, status=200, kind="data_analyst", **fields):
    key = "letter" if "paragraphs" in output else "draft"
    body = {key: output, "action": action, "index": index, "sentence": sentence,
            "part": "paragraph" if key == "letter" else "bullet", **fields}
    response = api.client.post(f"/jobs/{api.job(kind)}/revise", json=body)
    assert response.status_code == status, response.text
    return response.json()


def texts(result):
    return [p["text"] for p in result["letter"]["paragraphs"]]


def bullet(result, index=0):
    return result["draft"]["suggested_bullets"][index]


def shown_source(sentence):
    return {key: sentence["source"][key] for key in ("record_id", "text", "employer")}


# --- Editing a sentence -----------------------------------------------------------------

def test_editing_a_sentence_changes_and_rechecks_that_sentence_only(api):
    draft = api.resume_draft(f"{QUERIES} Built Tableau reports.", TICKETS)
    result = revise(api, draft, "replace", sentence=1, text="Reduced invoice page load time.")
    assert bullet(result)["proposed_bullet"] == f"{QUERIES} Reduced invoice page load time."
    assert [s["needs_attention"] for s in bullet(result)["sentences"]] == [False, False]
    assert bullet(result, 1)["proposed_bullet"] == TICKETS
    assert result["selected"] == {"part": "bullet", "index": 0, "sentence": 1}


def test_an_edit_before_another_sentence_does_not_run_into_it(api):
    draft = api.resume_draft(f"{QUERIES} {TICKETS}")
    result = revise(api, draft, "replace", text="Wrote SQL queries")
    assert [s["text"] for s in bullet(result)["sentences"]] == ["Wrote SQL queries.", TICKETS]


def test_an_edit_that_joins_the_sentence_before_it_stays_selected(api):
    draft = api.resume_draft(f"{QUERIES} {TICKETS} Built Tableau reports.")
    result = revise(api, draft, "replace", sentence=1, text="reduced invoice page load time.")
    assert result["selected"]["sentence"] == 0


def test_the_summary_is_edited_by_sentence_too(api):
    draft = api.resume_draft(TICKETS, summary=f"{QUERIES} {TICKETS}")
    result = revise(api, draft, "replace", part="summary", sentence=1, text="Built Tableau reports.")
    assert result["draft"]["summary"] == f"{QUERIES} Built Tableau reports."
    assert [s["needs_attention"] for s in result["draft"]["summary_sentences"]] == [False, True]


def test_an_empty_edit_removes_the_sentence_but_never_a_whole_bullet(api):
    draft = api.resume_draft(f"{QUERIES} {TICKETS}")
    result = revise(api, draft, "replace", text=" ")
    assert bullet(result)["proposed_bullet"] == TICKETS
    assert "untick" in revise(api, result["draft"], "replace", text="", status=400)["detail"].lower()
    letter = revise(api, api.letter(AT_LITWARE, "I like puzzles."), "replace", index=1, text="")
    assert texts(letter) == [AT_LITWARE] and letter["selected"] is None


def test_a_sentence_that_is_not_there_is_refused(api):
    draft = api.resume_draft(QUERIES)
    revise(api, draft, "replace", index=3, text="Text.", status=409)
    revise(api, draft, "replace", sentence=3, text="Text.", status=409)


def test_software_engineering_drafts_are_not_revised_by_sentence(api):
    draft = api.resume_draft(QUERIES, kind="software_engineer")
    revise(api, draft, "replace", text="Text.", status=400, kind="software_engineer")


# --- Counting ----------------------------------------------------------------------------

def test_the_checks_count_the_sentences_that_need_attention(api):
    draft = api.resume_draft(QUERIES, "Built Tableau reports.", summary=f"{TICKETS} Led discovery.")
    assert draft["validation_summary"]["sentences"] == 4
    assert draft["validation_summary"]["sentences_needing_attention"] == 2
    letter = api.letter(AT_FABRIKAM)
    assert letter["validation_summary"]["sentences_needing_attention"] == 1


# --- The source's wording ------------------------------------------------------------------

def test_a_bullet_takes_the_wording_of_its_source(api):
    draft = api.resume_draft("Led SQL queries to check inventory records.")
    source = shown_source(bullet({"draft": draft})["sentences"][0])
    result = revise(api, draft, "source_wording", source=source)
    assert bullet(result)["proposed_bullet"] == QUERIES
    assert bullet(result)["sentences"][0]["flags"] == []


def test_a_letter_takes_it_in_the_first_person_and_still_names_the_employer(api):
    letter = api.letter("At Fabrikam, as a Software Engineer, I led SQL queries to check inventory records.")
    source = shown_source(letter["paragraphs"][0]["sentences"][0])
    result = revise(api, letter, "source_wording", source=source)
    assert texts(result) == [
        "At Fabrikam, as a Software Engineer, I wrote SQL queries to check inventory records after "
        "each nightly import."]


@pytest.mark.parametrize("content", [
    "Counted bike trips per station in PySpark.",
    "Coursework: counted bike trips per station in PySpark."])
def test_the_wording_of_study_work_says_that_it_is(api, content):
    api.client.post("/experience", json={
        **RECORD, "category": "Coursework", "company": "", "role": "Student", "content": content})
    letter = api.letter("I counted bike trips per station in PySpark.")
    [sentence] = letter["paragraphs"][0]["sentences"]
    assert sentence["needs_attention"]
    result = revise(api, letter, "source_wording", source=shown_source(sentence))
    assert texts(result) == ["As coursework, I counted bike trips per station in PySpark."]
    assert result["letter"]["paragraphs"][0]["sentences"][0]["flags"] == []
    draft = api.resume_draft("Counted bike trips per station in PySpark.")
    result = revise(api, draft, "source_wording", source=shown_source(sentence))
    assert bullet(result)["sentences"][0]["flags"] == []


def test_every_sentence_of_a_record_is_in_the_first_person(api):
    api.client.post("/experience", json={
        **RECORD, "content": "Trained six clerks on barcode scanners. Wrote a barcode guide."})
    letter = api.letter("I coached six clerks on barcode scanners.")
    source = shown_source(letter["paragraphs"][0]["sentences"][0])
    result = revise(api, letter, "source_wording", source=source)
    assert "I trained six clerks on barcode scanners. I wrote a barcode guide." in texts(result)[0]


def test_the_wording_of_a_record_the_bullet_did_not_cite_is_not_flagged(api):
    api.client.post("/experience", json={
        **RECORD, "role": "Technician", "company": "Litware",
        "content": "Trained six clerks on barcode scanners and stock labels."})
    draft = api.resume_draft("Taught six clerks barcode scanners and stock labels.",
                             ids=[api.record_id])
    source = shown_source(bullet({"draft": draft})["sentences"][0])
    result = revise(api, draft, "source_wording", source=source)
    assert bullet(result)["sentences"][0]["flags"] == []
    assert bullet(result)["evidence_ids"] == [api.record_id, source["record_id"]]


def test_a_source_that_changed_is_refused(api):
    draft = api.resume_draft(QUERIES)
    source = shown_source(bullet({"draft": draft})["sentences"][0])
    upload(api, RESUME.replace("nightly", "weekly"))
    revise(api, draft, "source_wording", source=source, status=409)


# --- Moving a sentence to the right employer -------------------------------------------------

def wrong_employer(sentence):
    return [f for f in sentence["flags"] if f["kind"] == "wrong_employer"]


def all_wrong(result):
    return [f for p in result["letter"]["paragraphs"] for s in p["sentences"] for f in wrong_employer(s)]


def test_a_sentence_moves_to_the_paragraph_of_its_employer(api):
    letter = api.letter(AT_FABRIKAM, "At Litware, I liked the team.")
    [flag] = wrong_employer(letter["paragraphs"][0]["sentences"][1])
    assert flag["movable"] is True
    result = revise(api, letter, "move", sentence=1)
    assert texts(result) == [
        "At Fabrikam, as a Software Engineer, I wrote SQL queries to check inventory records.",
        "At Litware, I liked the team. I answered printer tickets from 30 branch offices."]
    assert all_wrong(result) == []
    assert result["selected"] == {"part": "paragraph", "index": 1, "sentence": 1}


def test_it_gets_a_paragraph_of_its_own_when_the_employer_has_none(api):
    result = revise(api, api.letter(AT_FABRIKAM, "I like puzzles."), "move", sentence=1)
    assert texts(result) == [AT_FABRIKAM.split(". ")[0] + ".", AT_LITWARE, "I like puzzles."]
    assert all_wrong(result) == []
    assert result["selected"] == {"part": "paragraph", "index": 1, "sentence": 0}


@pytest.mark.parametrize("sentence,moved", [
    ("There, I answered printer tickets from 30 branch offices.", AT_LITWARE),
    ("My work included printer tickets from 30 branch offices.",
     "At Litware, my work included printer tickets from 30 branch offices.")])
def test_a_new_paragraph_always_names_the_employer(api, sentence, moved):
    letter = api.letter(f"At Fabrikam, I wrote SQL queries to check inventory records. {sentence}")
    result = revise(api, letter, "move", sentence=1)
    assert texts(result)[1] == moved and all_wrong(result) == []


def test_moving_the_first_sentence_leaves_the_employer_with_the_rest(api):
    letter = api.letter("At Fabrikam, as a Software Engineer, I answered printer tickets from 30 "
                        "branch offices. I wrote SQL queries to check inventory records.")
    result = revise(api, letter, "move")
    assert texts(result) == [
        "At Fabrikam, as a Software Engineer, I wrote SQL queries to check inventory records.",
        AT_LITWARE]


def test_a_paragraph_that_only_held_the_moved_sentence_goes(api):
    letter = api.letter("At Fabrikam, I answered printer tickets from 30 branch offices.", AT_LITWARE)
    result = revise(api, letter, "move")
    assert texts(result) == [f"{AT_LITWARE} I answered printer tickets from 30 branch offices."]
    assert all_wrong(result) == []


def test_a_moved_sentence_keeps_the_record_it_restates(api):
    letter = api.letter("At Fabrikam, I showed warehouse supervisors the returns screen as a demo.")
    letter["paragraphs"][0]["evidence_ids"] = [api.record_id]
    result = revise(api, letter, "move")
    [paragraph] = result["letter"]["paragraphs"]
    assert paragraph["text"].startswith("At Northwind") and paragraph["evidence_ids"] == [api.record_id]


def test_no_move_when_the_sentence_itself_names_the_wrong_employer(api):
    letter = api.letter("I answered printer tickets from 30 branch offices at Fabrikam.")
    [flag] = wrong_employer(letter["paragraphs"][0]["sentences"][0])
    assert flag["movable"] is False
    revise(api, letter, "move", status=400)
    revise(api, api.letter(AT_LITWARE), "move", status=400)


# --- The user's own sentences ------------------------------------------------------------------

def test_the_user_adds_a_sentence_or_a_paragraph_to_a_letter(api):
    letter = api.letter(AT_LITWARE, "I like puzzles.")
    result = revise(api, letter, "add", text="Those years taught me patience")
    assert texts(result) == [f"{AT_LITWARE} Those years taught me patience", "I like puzzles."]
    assert result["selected"] == {"part": "paragraph", "index": 0, "sentence": 1}
    result = revise(api, letter, "add", sentence=None, text="I built Tableau reports.")
    assert texts(result) == [AT_LITWARE, "I built Tableau reports.", "I like puzzles."]
    assert result["letter"]["paragraphs"][1]["sentences"][0]["needs_attention"] is True
    revise(api, letter, "add", text="  ", status=400)


def with_reason(api):
    letter = api.letter("I am applying.", AT_LITWARE)
    letter["paragraphs"].insert(1, {"text": "I like data.", "part": "reason", "evidence_ids": []})
    return letter


def test_the_reason_for_changing_role_is_edited_word_for_word(api):
    result = revise(api, with_reason(api), "replace", index=1, sentence=None,
                    text="Led by curiosity.  It is my reason.")
    reason = result["letter"]["paragraphs"][1]
    assert (reason["part"], reason["text"]) == ("reason", "Led by curiosity.  It is my reason.")
    assert reason["sentences"] == []


def test_the_place_of_a_new_paragraph_counts_the_reason(api):
    result = revise(api, with_reason(api), "add", index=0, sentence=None, text="I like puzzles.")
    index = result["selected"]["index"]
    assert result["letter"]["paragraphs"][index]["text"] == "I like puzzles."


# --- Editing a resume line ------------------------------------------------------------------------

def edit_line(api, new_text, text=QUERIES, employer="Fabrikam", status=200):
    response = api.client.put("/resume/latest/line", json={
        "source": {"text": text, "employer": employer}, "new_text": new_text})
    assert response.status_code == status, response.text
    return response.json()


def test_editing_a_resume_line_saves_a_new_version_and_lapses_its_confirmation(api):
    confirm_analyzed(api)
    before = api.client.get("/resume/latest").json()
    weekly = QUERIES.replace("nightly", "weekly")
    after = edit_line(api, weekly)
    assert after["id"] > before["id"] and after["filename"] == before["filename"]
    assert after["raw_text"] == RESUME.replace(QUERIES, weekly)
    assert api.client.get("/resume/latest").json() == after
    assert earlier(api.sentence(ANALYZED))["reason"] == "source_changed"


def test_saving_the_same_text_makes_no_version(api):
    before = api.client.get("/resume/latest").json()
    assert edit_line(api, f" {QUERIES} ") == before


def test_a_line_wrapped_by_text_extraction_is_replaced_whole(api):
    upload(api, RESUME.replace("- " + QUERIES, "•\nWrote SQL queries to check inventory\nrecords after each nightly import."))
    after = edit_line(api, "Wrote SQL queries\nand reports.")
    assert after["raw_text"] == RESUME.replace("- " + QUERIES, "•\nWrote SQL queries and reports.")


def test_the_new_text_stays_a_line_of_its_own(api):
    resume = "EXPERIENCE\nEngineer, Fabrikam (2021)\nWrote SQL queries for stock.\nTested the billing exports."
    upload(api, resume)
    after = edit_line(api, "tested billing, and", text="Tested the billing exports.")
    assert resume_lines(after["raw_text"])[-2:] == ["Wrote SQL queries for stock.", "tested billing, and"]


def test_the_line_under_the_right_employer_is_edited(api):
    upload(api, RESUME.replace("- " + TICKETS, f"- {QUERIES}"))
    after = edit_line(api, "Wrote reports.", employer="Litware")
    assert after["raw_text"] == RESUME.replace(TICKETS, "Wrote reports.")


def test_a_line_that_is_gone_or_an_empty_text_is_refused(api):
    edit_line(api, "Text.", text="Never on the resume.", status=409)
    edit_line(api, " - ", status=400)


def test_the_wording_of_a_side_project_uses_the_label_of_the_source(api):
    api.client.post("/experience", json={
        **RECORD, "category": "Side project", "company": "", "role": "",
        "content": "Programmed a greenhouse thermostat in Rust."})
    draft = api.resume_draft("Programmed a greenhouse thermostat in Rust.")
    [sentence] = bullet({"draft": draft})["sentences"]
    result = revise(api, draft, "source_wording", source=shown_source(sentence))
    assert bullet(result)["proposed_bullet"] == (
        "As a side project, programmed a greenhouse thermostat in Rust.")
    assert bullet(result)["sentences"][0]["flags"] == []
