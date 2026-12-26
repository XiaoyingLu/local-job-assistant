"""Granite as a judge of sentences, through the HTTP API with Ollama faked."""
import math
import pytest
import requests
from backend.app import ollama_client
from backend.app.config import settings
from tests.test_sentence_flags import (  # noqa: F401
    RECORD, RESUME, SENTENCE_KINDS, SIDE_PROJECTS, api, flags,
)

CLEAN = "Wrote SQL queries to check inventory records."
RAISED = "Led the nightly import of inventory records."
ALSO_CLEAN = "Answered printer tickets from 30 branch offices."


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.text = body, status, str(body)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self):
        return self.body


class Granite:
    """Ollama answering as the judge, with a probability of "yes" per sentence."""

    def __init__(self):
        self.yes = {}  # sentence -> probability; others get 0.001
        self.requests = []
        self.failure = None  # an exception to raise or a Reply to give instead

    @property
    def asked(self):
        return [r["messages"][-1]["content"] for r in self.requests]

    def document(self, sentence):
        [found] = [r["messages"][1]["content"] for r in self.requests
                   if r["messages"][-1]["content"] == sentence]
        return found

    def post(self, url, json, timeout):
        self.requests.append(json)
        if isinstance(self.failure, Exception):
            raise self.failure
        if self.failure:
            return self.failure
        p = self.yes.get(json["messages"][-1]["content"], 0.001)
        if callable(p):  # it depends on the source
            p = p(json["messages"][1]["content"])
        top = sorted(({"token": f" {word}", "logprob": math.log(q)}
                      for word, q in (("yes", p), ("no", 1 - p))), key=lambda t: -t["logprob"])
        said = top[0]
        return Reply({"message": {"content": f"\n<score>{said['token']} </score>"}, "logprobs": [
            {"token": "\n", "logprob": 0, "top_logprobs": [{"token": "\n", "logprob": 0}]},
            {**said, "top_logprobs": top}]})


@pytest.fixture
def granite(monkeypatch):
    fake = Granite()
    monkeypatch.setattr(ollama_client.requests, "post", fake.post)
    monkeypatch.setattr(settings, "ollama_judge_model", "judge-model")
    return fake


def judged(api, output, job_id=None):
    key = "letter" if "paragraphs" in output else "draft"
    response = api.client.post(f"/jobs/{job_id or api.job()}/judge", json={key: output})
    assert response.status_code == 200, response.text
    return response.json()


def rechecked(api, output):
    path = "cover-letter/recheck" if "paragraphs" in output else "recheck"
    key = "letter" if "paragraphs" in output else "draft"
    response = api.client.post(f"/jobs/{api.job()}/{path}", json={key: output})
    assert response.status_code == 200, response.text
    return response.json()


def statuses(output):
    """The judge status of every sentence of a draft or letter."""
    passages = [p["sentences"] for p in output.get("suggested_bullets", output.get("paragraphs"))]
    passages.append(output.get("summary_sentences", []))
    return {s["text"]: s["judge"] for passage in passages for s in passage}


@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_a_draft_comes_back_before_the_judge_is_asked(api, granite, kind):
    draft = api.resume_draft(CLEAN, summary="Software Engineer at Fabrikam.", kind=kind)
    assert statuses(draft) == {CLEAN: "checking", "Software Engineer at Fabrikam.": "checking"}
    assert statuses(api.letter(CLEAN, kind=kind)) == {CLEAN: "checking"}
    assert granite.requests == []


def test_judging_flags_a_sentence_from_a_probability_of_two_percent(api, granite):
    granite.yes = {CLEAN: 0.0199, RAISED: 0.0201, ALSO_CLEAN: 0.97}
    draft = judged(api, api.resume_draft(CLEAN, RAISED, summary=ALSO_CLEAN))
    assert statuses(draft) == {CLEAN: "not_flagged", RAISED: "flagged", ALSO_CLEAN: "flagged"}
    assert {(r["model"], r["options"]["temperature"]) for r in granite.requests} == {
        ("judge-model", 0)}


def test_every_sentence_of_a_letter_is_judged(api, granite):
    granite.yes = {RAISED: 0.5}
    letter = judged(api, api.letter(f"{CLEAN} {RAISED}", ALSO_CLEAN))
    assert statuses(letter) == {CLEAN: "not_flagged", RAISED: "flagged", ALSO_CLEAN: "not_flagged"}


# --- What the judge is shown -----------------------------------------------------------

def test_a_bullet_is_judged_by_its_resume_line_and_cited_records(api, granite):
    judged(api, api.resume_draft(CLEAN, summary=ALSO_CLEAN))
    assert "check inventory records after each nightly import" in granite.document(CLEAN)
    assert "printer tickets" not in granite.document(CLEAN)
    assert RECORD["content"] not in granite.document(CLEAN)

    judged(api, api.resume_draft(RAISED, ids=[api.record_id]))
    assert RECORD["content"] in granite.document(RAISED)
    assert "Volunteer" in granite.document(RAISED)
    assert "printer tickets" not in granite.document(RAISED)


def test_summary_and_letter_sentences_are_judged_by_all_sources(api, granite):
    judged(api, api.resume_draft(CLEAN, summary=ALSO_CLEAN))
    judged(api, api.letter(RAISED))
    for sentence in (ALSO_CLEAN, RAISED):
        document = granite.document(sentence)
        assert RESUME in document and RECORD["content"] in document


def test_a_bullet_that_matches_no_source_is_judged_by_all_of_them(api, granite):
    judged(api, api.resume_draft("Enjoys solving puzzles."))
    assert RESUME in granite.document("Enjoys solving puzzles.")


def test_a_long_resume_still_fits_in_the_context_of_the_model(api, granite):
    long = RESUME + "\n" + "\n".join(f"- Answered question {n} about invoices." for n in range(2000))
    api.client.post("/resume/upload", files={"file": ("r.txt", long.encode(), "text/plain")})
    judged(api, api.letter(CLEAN))
    [request] = granite.requests
    assert request["options"]["num_ctx"] > len(long.split()) * 1.5


@pytest.mark.parametrize("line", [
    "I am writing to express my strong interest in the Data Analyst role at Contoso.",
    "I look forward to the opportunity to discuss how my experience aligns with Contoso's mission.",
    "I am writing to express my interest in the Senior Data Scientist, Analytics role at Contoso.",
    "I look forward to the opportunity to contribute to your team.",
    "I look forward to the opportunity to contribute to Contoso's Strategy & Analytics department.",
    "I look forward to the opportunity to discuss how my skills can support Contoso's mission "
    "to help people make sense of data."])
def test_stock_lines_of_a_letter_are_not_sent_to_the_model(api, granite, line):
    letter = judged(api, api.letter(line))
    assert set(statuses(letter).values()) == {"not_flagged"} and granite.requests == []


@pytest.mark.parametrize("line", [
    "I am writing to express my interest in the role, where I would build on leading ten teams.",
    "I am writing to express my interest in the Data Analyst role - an expert Tableau developer.",
    "I am writing to express my interest in the Data Analyst role, a natural step from leading "
    "enterprise migrations.",
    "I am writing to express my interest in the Data Analyst role at Contoso, an expert in Tableau.",
    "I look forward to the opportunity to discuss how my experience can help Contoso scale its "
    "platforms, built on a decade of leading migrations.",
    "I look forward to the opportunity to contribute to Contoso's mission to grow, built on a "
    "decade of leading migrations.",
    "I am writing to express my interest in this role after leading a migration.",
    "I look forward to the opportunity to discuss how my experience leading teams can help Contoso."])
def test_a_stock_line_that_goes_on_to_a_claim_is_judged(api, granite, line):
    granite.yes = {line: 0.9}
    assert statuses(judged(api, api.letter(line))) == {line: "flagged"}


# --- Stored answers ---------------------------------------------------------------------

def test_after_an_edit_only_the_changed_sentence_is_judged_again(api, granite):
    granite.yes = {RAISED: 0.5}
    letter = judged(api, api.letter(f"{CLEAN} {RAISED}", ALSO_CLEAN))
    granite.requests.clear()
    edited = "Ran the nightly import of inventory records."
    letter["paragraphs"][0]["text"] = f"{CLEAN} {edited}"
    letter = rechecked(api, letter)
    assert statuses(letter) == {CLEAN: "not_flagged", edited: "checking", ALSO_CLEAN: "not_flagged"}
    assert granite.requests == []
    assert statuses(judged(api, letter))[edited] == "not_flagged"
    assert granite.asked == [edited]


def test_after_a_source_changes_only_the_sentences_it_backs_are_judged_again(api, granite):
    draft = judged(api, api.resume_draft(CLEAN, ALSO_CLEAN))
    granite.requests.clear()
    changed = RESUME.replace("each nightly import", "each weekly import")
    api.client.post("/resume/upload", files={"file": ("r.txt", changed.encode(), "text/plain")})
    draft = rechecked(api, draft)
    assert statuses(draft) == {CLEAN: "checking", ALSO_CLEAN: "not_flagged"}
    judged(api, draft)
    assert granite.asked == [CLEAN]


def test_another_model_judges_again(api, granite, monkeypatch):
    draft = judged(api, api.resume_draft(CLEAN))
    monkeypatch.setattr(settings, "ollama_judge_model", "other-model")
    judged(api, draft)
    assert [r["model"] for r in granite.requests] == ["judge-model", "other-model"]


# --- When the judge cannot answer --------------------------------------------------------

@pytest.mark.parametrize("failure", [
    requests.ConnectionError(), requests.Timeout(), Reply({"error": "model not found"}, 404)])
def test_without_the_model_sentences_are_not_fully_checked_and_the_draft_is_usable(
        api, granite, failure):
    stored = judged(api, api.resume_draft(CLEAN))
    granite.requests.clear()
    granite.failure = failure
    draft = judged(api, api.resume_draft(CLEAN, "Built Tableau reports.", ALSO_CLEAN))
    assert statuses(stored) == {CLEAN: "not_flagged"}
    assert statuses(draft) == {CLEAN: "not_flagged", "Built Tableau reports.": "not_checked",
                               ALSO_CLEAN: "not_checked"}
    assert len(granite.requests) == 1  # it does not wait for every sentence to fail
    assert flags(draft["suggested_bullets"][1]["sentences"][0]) == {
        "tableau": ("unsupported_term", False)}
    exported = api.client.post(f"/jobs/{api.job()}/export", json={
        "bullets": [b["proposed_bullet"] for b in draft["suggested_bullets"]]})
    assert exported.status_code == 200

    granite.failure = None
    assert set(statuses(judged(api, draft)).values()) == {"not_flagged"}


@pytest.mark.parametrize("body", [
    {"message": {"content": "<score> no </score>"}},  # Ollama too old to give probabilities
    {"message": {"content": "Hm"}, "logprobs": [{"token": "Hm", "logprob": -0.1}]}])
def test_a_reply_without_a_probability_is_not_an_answer(api, granite, body):
    granite.failure = Reply(body)
    draft = judged(api, api.resume_draft(CLEAN))
    assert statuses(draft) == {CLEAN: "not_checked"}
    granite.failure = None
    assert statuses(judged(api, draft)) == {CLEAN: "not_flagged"}


def test_without_a_judge_setting_no_sentence_looks_clean(api, granite, monkeypatch):
    monkeypatch.setattr(settings, "ollama_judge_model", "")
    draft = api.resume_draft(CLEAN)
    assert statuses(draft) == statuses(judged(api, draft)) == {CLEAN: "not_checked"}
    assert granite.requests == []


# --- Beside the word checks ----------------------------------------------------------------

@pytest.mark.parametrize("probability", [0.0001, 0.9])
def test_the_judge_leaves_the_word_flags_as_they_are(api, granite, probability):
    texts = (RAISED, "Analyzed inventory records with SQL queries.", "Built Tableau reports.", CLEAN)
    granite.yes = dict.fromkeys(texts, probability)
    draft = api.resume_draft(*texts, summary="Adept at SQL.")
    found = [s["flags"] for b in draft["suggested_bullets"] for s in b["sentences"]]
    after = judged(api, draft)
    assert [s["flags"] for b in after["suggested_bullets"] for s in b["sentences"]] == found
    assert [len(f) > 0 for f in found] == [True, True, True, False]
    assert after["summary_sentences"][0]["flags"] == draft["summary_sentences"][0]["flags"] != []


@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_every_kind_of_role_is_judged(api, granite, kind):
    draft = api.resume_draft(CLEAN, kind=kind)
    judged(api, draft, api.job(kind))
    assert CLEAN in granite.asked


def test_a_judge_request_needs_one_draft_or_letter(api, granite):
    draft, letter = api.resume_draft(CLEAN), api.letter(CLEAN)
    for body in ({}, {"draft": draft, "letter": letter}, {"draft": {}}, {"letter": {}}):
        assert api.client.post(f"/jobs/{api.job()}/judge", json=body).status_code == 400


def test_the_judge_sees_the_label_that_stands_in_the_heading(api, granite):
    api.client.post("/resume/upload", files={"file": ("r.txt", SIDE_PROJECTS.encode(), "text/plain")})
    labelled = "As a side project, programmed a greenhouse thermostat in Rust with a humidity sensor."
    judged(api, api.resume_draft(labelled, CLEAN))
    assert granite.document(labelled).endswith("in Rust with a humidity sensor. (side project)")
    assert granite.document(CLEAN).endswith("after each nightly import.")


# --- A second look at the closest source ------------------------------------------------

def flagged_by_all(closest=0.001):
    """Flagged by all sources together, and with this probability by the closest one alone."""
    return lambda document: 0.9 if RESUME in document else closest


def documents(granite, sentence):
    return [r["messages"][1]["content"] for r in granite.requests
            if r["messages"][-1]["content"] == sentence]


@pytest.mark.parametrize("closest, status", [(0.0199, "not_flagged"), (0.0201, "flagged")])
def test_a_summary_or_letter_sentence_is_flagged_only_if_its_closest_source_does_not_back_it(
        api, granite, closest, status):
    granite.yes = dict.fromkeys((CLEAN, ALSO_CLEAN), flagged_by_all(closest))
    assert statuses(judged(api, api.letter(CLEAN))) == {CLEAN: status}
    assert statuses(judged(api, api.resume_draft(summary=ALSO_CLEAN))) == {ALSO_CLEAN: status}
    everything, line = documents(granite, CLEAN)
    assert RESUME in everything and RECORD["content"] in everything
    # Without its job: a misread heading would back a wrong employer.
    assert line == ("Resume line: Wrote SQL queries to check inventory records after each "
                    "nightly import.")


# The judge does not notice that a label is missing when it reads only the labelled source.
@pytest.mark.parametrize("text, status", [
    ("I showed warehouse supervisors the returns screen.", "flagged"),
    ("As a volunteer, I showed warehouse supervisors the returns screen.", "not_flagged")])
def test_a_sentence_without_its_label_gets_no_second_look(api, granite, text, status):
    granite.yes = {text: flagged_by_all()}
    assert statuses(judged(api, api.letter(text))) == {text: status}
    assert len(documents(granite, text)) == (1 if status == "flagged" else 2)


def test_study_under_a_degree_gets_no_second_look(api, granite):
    resume = f"{RESUME}\nEDUCATION\nBSc Computer Science, Fabrikam College\n2015 - 2018\n" \
             "- Built a compiler for a small teaching language in Haskell with parser tests."
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    text = "I built a compiler for a small teaching language in Haskell."
    granite.yes = {text: flagged_by_all()}
    assert statuses(judged(api, api.letter(text))) == {text: "flagged"}


# --- A bullet whose original_context is a heading ---------------------------------------

TWO_JOBS = """Robin Vale
Night Auditor, Contoso Inn (2020 - 2023)
- Balanced the till every night.
- Sorted guest letters for the front desk.
Post Room Assistant, Litware (2018 - 2020)
- Sorted staff letters for the front desk.
PROJECTS
Greenhouse Monitor, Python (2022)
- Logged soil moisture readings from six sensors.
EDUCATION
BSc Computer Science, Fabrikam College (2012 - 2016)"""
AUDITOR = "Night Auditor, Contoso Inn (2020 - 2023)"


def judged_by(api, granite, bullet, original_context, resume=TWO_JOBS):
    """What the judge reads for a bullet of a draft."""
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    draft = api.resume_draft(bullet)
    draft["suggested_bullets"][0]["original_context"] = original_context
    judged(api, draft)
    return granite.document(bullet)


@pytest.mark.parametrize("bullet, heading, line", [
    ("Balanced the till every night.", AUDITOR, "Balanced the till every night."),
    ("Balanced the till every night.", "Contoso Inn (2020 - 2023)", "Balanced the till every night."),
    ("Balanced the till every night.", f"{AUDITOR} - Balanced the till every night.",
     "Balanced the till every night."),
    ("Logged moisture readings from sensors.", "Greenhouse Monitor, Python (2022)",
     "Logged soil moisture readings from six sensors."),
    # The line of another job, when the draft names the wrong heading.
    ("Balanced the till every night.", "Post Room Assistant, Litware (2018 - 2020)",
     "Balanced the till every night."),
])
def test_a_bullet_that_names_a_heading_is_judged_by_the_line_it_rewrites(
        api, granite, bullet, heading, line):
    assert judged_by(api, granite, bullet, heading) == f"Resume line: {line}"


@pytest.mark.parametrize("heading, line", [
    (AUDITOR, "Sorted guest letters for the front desk."),
    ("Post Room Assistant, Litware (2018 - 2020)", "Sorted staff letters for the front desk.")])
def test_of_equally_close_lines_the_one_under_the_named_heading_is_read(api, granite, heading, line):
    assert judged_by(api, granite, "Sorted letters for the front desk.", heading) == (
        f"Resume line: {line}")


def test_a_bullet_that_matches_no_line_is_not_judged_by_the_heading_it_names(api, granite):
    assert TWO_JOBS in judged_by(api, granite, "Kept things tidy.", AUDITOR)


def test_a_bullet_about_a_degree_is_judged_by_the_line_of_the_degree(api, granite):
    degree = "BSc Computer Science, Fabrikam College (2012 - 2016)"
    assert judged_by(api, granite, "Completed a BSc in Computer Science.", degree) == (
        f"Resume line: {degree}")


def test_a_skills_line_is_a_source_and_no_heading(api, granite):
    skills = "Skills: Python, SQL"
    assert judged_by(api, granite, "Sorted guest letters for the front desk.", skills,
                     f"{TWO_JOBS}\n{skills}") == f"Resume line: {skills}"


# Without a bullet mark, a period or a verb, a line of work looks like one of a job's heading.
UNMARKED = f"""Robin Vale
{AUDITOR}
Nightly till reconciliation and guest billing
"""


@pytest.mark.parametrize("named", [AUDITOR, "Nightly till reconciliation and guest billing"])
@pytest.mark.parametrize("rest", [
    "Reconciliation of guest billing disputes with the nightly manager.\nGreeted guests.",
    "Front desk cover on weekends\nSKILLS\nPython"])
def test_a_line_of_work_that_looks_like_a_heading_is_still_read(api, granite, named, rest):
    assert judged_by(api, granite, "Handled nightly till reconciliation and guest billing.", named,
                     UNMARKED + rest) == "Resume line: Nightly till reconciliation and guest billing"


def test_the_named_heading_may_have_no_lines(api, granite):
    resume = f"""Robin Vale
Clerk, Litware (2018 - 2020)
- Balanced the till every night.
{AUDITOR}
EDUCATION
BSc Computer Science, Fabrikam College (2012 - 2016)"""
    assert judged_by(api, granite, "Balanced the till every night.", AUDITOR, resume) == (
        "Resume line: Balanced the till every night.")


def test_a_bullet_that_repeats_its_job_is_judged_by_its_line(api, granite):
    assert judged_by(api, granite, "Balanced the till as Night Auditor at Contoso Inn.", AUDITOR) == (
        "Resume line: Balanced the till every night.")
