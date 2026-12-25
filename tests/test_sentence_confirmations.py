"""Confirming a sentence that the judge flagged, and asking why it did, through the HTTP API
with Ollama faked."""
import pytest
import requests
from backend.app.config import settings
from tests.test_confirmations import ANALYZED, confirm, upload
from tests.test_judge import ALSO_CLEAN, CLEAN, RAISED, Reply, granite, judged, rechecked  # noqa: F401
from tests.test_sentence_flags import RESUME, SENTENCE_KINDS, api, flags  # noqa: F401

NO_SOURCE = "Enjoys solving puzzles."


def sentences(output):
    passages = [p["sentences"] for p in output.get("suggested_bullets", output.get("paragraphs"))]
    return [s for p in passages + [output.get("summary_sentences", [])] for s in p]


def shown(output, text):
    return next(s for s in sentences(output) if s["text"] == text)


def ask(api, output, text, path="sentence-confirmations", job_id=None, **body):
    """Send a request about one sentence of a draft or letter, as it is shown there."""
    key = "letter" if "paragraphs" in output else "draft"
    return api.client.post(f"/jobs/{job_id or api.job()}/{path}", json={
        key: output, "sentence": text, "source": shown(output, text)["source"], **body})


def confirmed(api, output, text):
    response = ask(api, output, text)
    assert response.status_code == 201, response.text
    return response.json()


def state(sentence):
    return sentence["judge"], sentence["needs_attention"]


# --- What a confirmation clears ----------------------------------------------------------

@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_a_confirmed_sentence_needs_no_attention_in_any_draft_that_repeats_it(api, granite, kind):
    granite.yes = {CLEAN: 0.9, ALSO_CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN, ALSO_CLEAN))
    assert state(shown(draft, CLEAN)) == ("flagged", True)
    confirmed(api, draft, CLEAN)
    draft = rechecked(api, draft)
    assert state(shown(draft, CLEAN)) == ("confirmed", False)
    assert state(shown(draft, ALSO_CLEAN)) == ("flagged", True)
    assert draft["validation_summary"]["sentences_needing_attention"] == 1
    letter = judged(api, api.letter(CLEAN, kind=kind), api.job(kind))
    assert state(shown(letter, CLEAN)) == ("confirmed", False)


def test_the_word_flags_of_a_confirmed_sentence_stay(api, granite):
    granite.yes = {RAISED: 0.9}
    draft = judged(api, api.resume_draft(RAISED))
    before = shown(draft, RAISED)["flags"]
    confirmed(api, draft, RAISED)
    after = shown(rechecked(api, draft), RAISED)
    assert state(after) == ("confirmed", True) and after["flags"] == before != []


def test_confirming_a_word_leaves_the_flag_of_the_judge(api, granite):
    granite.yes = {ANALYZED: 0.9}
    draft = judged(api, api.resume_draft(ANALYZED))
    assert confirm(api, draft, ANALYZED, "analyzed").status_code == 201
    after = shown(rechecked(api, draft), ANALYZED)
    assert after["flags"] == [] and state(after) == ("flagged", True)


# --- When it lapses ------------------------------------------------------------------------

def test_an_edited_sentence_is_checked_and_flagged_again(api, granite):
    edited = "Wrote SQL queries to check inventory records daily."
    granite.yes = {CLEAN: 0.9, edited: 0.9}
    draft = judged(api, api.resume_draft(CLEAN, ALSO_CLEAN))
    confirmed(api, draft, CLEAN)
    draft["suggested_bullets"][0]["proposed_bullet"] = edited
    draft = rechecked(api, draft)
    assert [s["judge"] for s in sentences(draft)] == ["checking", "not_flagged"]
    assert state(shown(judged(api, draft), edited)) == ("flagged", True)


def test_editing_the_source_lapses_it_and_says_why_and_undoing_restores_it(api, granite):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    source = shown(draft, CLEAN)["source"]
    confirmed(api, draft, CLEAN)
    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    after = shown(judged(api, draft), CLEAN)
    assert state(after) == ("flagged", True)
    assert after["judge_earlier_confirmation"] == {
        "reason": "source_changed", "source_text": source["text"], "employer": "Fabrikam"}
    upload(api, RESUME)
    after = shown(rechecked(api, draft), CLEAN)
    assert state(after) == ("confirmed", False) and "judge_earlier_confirmation" not in after


def test_an_edit_of_another_source_leaves_it_in_place(api, granite):
    granite.yes = {CLEAN: 0.9}
    letter = judged(api, api.letter(CLEAN))
    confirmed(api, letter, CLEAN)
    upload(api, RESUME.replace("30 branch", "40 branch"))
    # The judge reads all sources for a letter, so it is asked again.
    assert shown(rechecked(api, letter), CLEAN)["judge"] == "checking"
    assert state(shown(judged(api, letter), CLEAN)) == ("confirmed", False)


def test_a_sentence_without_a_source_can_be_confirmed_until_it_gets_one(api, granite):
    granite.yes = {NO_SOURCE: 0.9}
    draft = judged(api, api.resume_draft(NO_SOURCE))
    assert shown(draft, NO_SOURCE)["source"] is None
    confirmed(api, draft, NO_SOURCE)
    assert state(shown(rechecked(api, draft), NO_SOURCE)) == ("confirmed", False)
    upload(api, f"{RESUME}\n- Solving puzzles for the club.")
    after = shown(judged(api, draft), NO_SOURCE)
    assert state(after) == ("flagged", True)
    assert after["judge_earlier_confirmation"]["reason"] == "source_changed"


# --- Refusals --------------------------------------------------------------------------------

def test_only_a_sentence_the_judge_flagged_can_be_confirmed(api, granite):
    draft = api.resume_draft(CLEAN, RAISED)
    assert ask(api, draft, RAISED).status_code == 400  # not judged yet
    draft = judged(api, draft)
    for sentence in sentences(draft):
        sentence["judge"] = "flagged"  # a draft cannot declare its own flags
    assert ask(api, draft, CLEAN).status_code == ask(api, draft, RAISED).status_code == 400
    assert api.client.get("/sentence-confirmations").json() == []


def test_a_sentence_or_source_that_changed_since_is_refused(api, granite):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    assert ask(api, draft, CLEAN, sentence="Another sentence.").status_code == 409
    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    assert ask(api, draft, CLEAN).status_code == 409


def test_sentences_are_not_confirmed_for_software_engineering_jobs(api, granite):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    assert ask(api, draft, CLEAN, job_id=api.job("software_engineer")).status_code == 400


# --- The list ----------------------------------------------------------------------------------

def test_confirmed_sentences_are_listed_and_removed(api, granite):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    saved = confirmed(api, draft, CLEAN)
    assert confirmed(api, draft, CLEAN)["id"] == saved["id"]  # confirming twice saves one
    [listed] = api.client.get("/sentence-confirmations").json()
    assert (listed["sentence"], listed["source"], listed["applies"]) == (
        CLEAN, shown(draft, CLEAN)["source"], True)
    upload(api, RESUME.replace("each nightly import", "each weekly import"))
    assert [c["applies"] for c in api.client.get("/sentence-confirmations").json()] == [False]
    upload(api, RESUME)
    path = f"/sentence-confirmations/{saved['id']}"
    assert api.client.delete(path).status_code == 204
    assert state(shown(rechecked(api, draft), CLEAN)) == ("flagged", True)
    assert api.client.delete(path).status_code == 404


# --- Explain -----------------------------------------------------------------------------------

@pytest.fixture
def explainer(granite, monkeypatch):
    """Ollama with a second model that explains. Its reply can be replaced by a failure."""
    class Explainer:
        reply = Reply({"message": {"content": " The source does not mention this. "}})
        requests = []

    def post(url, json, timeout):
        if json["model"] == "judge-model":
            return granite.post(url, json, timeout)
        Explainer.requests.append(json)
        if isinstance(Explainer.reply, Exception):
            raise Explainer.reply
        return Explainer.reply
    monkeypatch.setattr("backend.app.ollama_client.requests.post", post)
    monkeypatch.setattr(settings, "ollama_model", "explain-model")
    return Explainer


def test_an_explanation_is_asked_for_one_sentence_and_only_on_request(api, granite, explainer):
    granite.yes = {CLEAN: 0.9, ALSO_CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN, ALSO_CLEAN))
    assert explainer.requests == []
    judge_requests = len(granite.requests)
    response = ask(api, draft, CLEAN, "explain")
    assert response.json() == {"explanation": "The source does not mention this."}
    [request] = explainer.requests
    prompt = request["messages"][-1]["content"]
    # It gets the sentence and what the judge read for it, and nothing of the rest.
    assert request["model"] == "explain-model" and CLEAN in prompt
    assert "check inventory records after each nightly import" in prompt
    assert "printer tickets" not in prompt
    assert len(granite.requests) == judge_requests


@pytest.mark.parametrize("answer", ["It is fully backed, so there is no problem.", None])
def test_an_explanation_or_its_failure_changes_no_flag(api, granite, explainer, answer):
    granite.yes = {RAISED: 0.9}
    letter = judged(api, api.letter(RAISED))
    before = shown(letter, RAISED)
    explainer.reply = (Reply({"message": {"content": answer}}) if answer
                       else requests.ConnectionError())
    assert ask(api, letter, RAISED, "explain").status_code == (200 if answer else 502)
    assert shown(rechecked(api, letter), RAISED) == before


def test_an_empty_explanation_is_a_failure(api, granite, explainer):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    explainer.reply = Reply({"message": {"content": " "}})
    assert ask(api, draft, CLEAN, "explain").status_code == 502


def test_only_a_flag_of_the_judge_is_explained(api, granite, explainer):
    draft = judged(api, api.resume_draft(RAISED))
    assert ask(api, draft, RAISED, "explain").status_code == 400
    assert ask(api, draft, RAISED, "explain", job_id=api.job("other")).status_code == 400
    assert ask(api, draft, RAISED, "explain", sentence="Another.").status_code == 409
    assert explainer.requests == []


def test_a_source_that_matches_better_lapses_it_and_says_so(api, granite):
    granite.yes = {CLEAN: 0.9}
    draft = judged(api, api.resume_draft(CLEAN))
    source = shown(draft, CLEAN)["source"]
    confirmed(api, draft, CLEAN)
    upload(api, RESUME.replace("SKILLS", f"- {CLEAN}\nSKILLS"))
    after = shown(judged(api, draft), CLEAN)
    assert state(after) == ("flagged", True) and after["source"]["text"] == CLEAN
    assert after["judge_earlier_confirmation"] == {
        "reason": "other_source", "source_text": source["text"], "employer": "Fabrikam"}
