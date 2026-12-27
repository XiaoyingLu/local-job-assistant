"""Solutions engineer and data analyst jobs are checked by sentence, through the HTTP API with Ollama faked."""
import json
import pytest
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.db import connect
from backend.app.main import app
from backend.app.matching import canonical
from backend.app.source_facts import unsaid_labels

SENTENCE_KINDS = ["solutions_engineer", "data_analyst", "software_engineer", "other"]
RESUME = """Robin Vale
Software Engineer, Fabrikam (2021 - Present)
- Wrote SQL queries to check inventory records after each nightly import.
- Assisted with the migration of billing services to Docker.
- Reduced invoice page load time from 6 seconds to 2 seconds by caching responses.
Support Technician, Litware (2018 - 2021)
- Answered printer tickets from 30 branch offices.
SKILLS
Python, SQL, Docker"""
POSTING = ("Analyze inventory records with SQL and Tableau. Lead technical discovery, present "
           "findings where needed, migrated billing services, and also improve accuracy at "
           "scale, such as A/B testing.")
RECORD = {"category": "Demo", "company": "Northwind", "project": "Returns screen",
          "role": "Volunteer", "content": "Showed warehouse supervisors the returns screen.",
          "skills": [], "verified": True}


class Api:
    """The app with a resume and one verified record; drafts come from a fake model."""

    def __init__(self, client, monkeypatch):
        self.client = client
        self.monkeypatch = monkeypatch
        client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
        self.record_id = client.post("/experience", json=RECORD).json()["id"]

    def job(self, kind="data_analyst", description=POSTING):
        return self.client.post("/jobs", json={
            "title": "Data Analyst", "company": "Contoso", "description": description,
            "kind_of_role": kind}).json()["id"]

    def model_writes(self, output):
        self.monkeypatch.setattr(
            services, "generate", lambda prompt, json_mode=False, model=None: json.dumps(output))

    def resume_draft(self, *bullets, summary="", kind="data_analyst", ids=(), description=POSTING):
        self.model_writes({
            "summary": summary, "keywords_to_consider": [], "gaps": [],
            "suggested_bullets": [{"proposed_bullet": b, "evidence_ids": list(ids)}
                                  for b in bullets]})
        response = self.client.post(f"/jobs/{self.job(kind, description)}/tailor")
        assert response.status_code == 200, response.text
        return response.json()

    def letter(self, *paragraphs, kind="data_analyst"):
        """A letter with exactly these paragraphs, checked."""
        return self.client.post(f"/jobs/{self.job(kind)}/cover-letter/recheck", json={"letter": {
            "paragraphs": [{"text": p, "evidence_ids": []} for p in paragraphs], "gaps": []}}).json()

    def sentence(self, text, **options):
        """The one sentence of a draft with a single one-sentence bullet."""
        [sentence] = self.resume_draft(text, **options)["suggested_bullets"][0]["sentences"]
        return sentence


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    with TestClient(app) as client:
        yield Api(client, monkeypatch)


def confirmed_before(*words):
    """Words confirmed for all work, as an earlier version of the app saved them."""
    with connect() as conn:
        conn.executemany("INSERT INTO accepted_terms (term_key, kind, word, note) "
                         "VALUES (?, ?, ?, '')",
                         [(canonical(word), kind, word) for word, kind in words])


def flags(sentence):
    return {f["word"]: (f["kind"], f["confirmable"]) for f in sentence["flags"]}


@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_only_the_sentence_with_the_problem_is_flagged(api, kind):
    draft = api.resume_draft(
        "Wrote SQL queries to check inventory records. Built Tableau reports.", kind=kind)
    [bullet] = draft["suggested_bullets"]
    clean, flagged = bullet["sentences"]
    assert clean["text"] == "Wrote SQL queries to check inventory records."
    assert clean["flags"] == []
    assert flagged["text"] == "Built Tableau reports."
    assert flags(flagged) == {"tableau": ("unsupported_term", False)}
    assert bullet["validation"]["needs_review"] is True


def test_a_sentence_reports_its_source_fact_and_employer(api):
    source = api.sentence("Checked inventory records with SQL queries.")["source"]
    assert source == {
        "type": "resume", "record_id": None, "employer": "Fabrikam",
        "text": "Wrote SQL queries to check inventory records after each nightly import."}
    assert api.sentence("Answered printer tickets from branch offices.")[
        "source"]["employer"] == "Litware"

    source = api.sentence("Showed the returns screen to warehouse supervisors.")["source"]
    assert source == {"type": "evidence", "record_id": api.record_id, "employer": "Northwind",
                      "text": RECORD["content"]}


def test_a_sentence_without_a_clear_match_has_no_source(api):
    assert api.sentence("Enjoys solving puzzles.")["source"] is None


def test_employer_is_found_when_the_resume_puts_it_on_its_own_line(api):
    resume = """WORK EXPERIENCE
Fabrikam
Halifax, NS, Canada
Consultant — Software Engineering
Jun 2022 – Present
Wrote SQL queries to check inventory records.
Litware
Halifax, NS, Canada
Support Technician
Jan 2020 – Aug 2020
Answered printer tickets from branch offices.
EDUCATION
Sample University
Bachelor of Science
Sep 2014 – May 2018
Wrote a thesis about tidal turbines."""
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    employers = [api.sentence(text)["source"]["employer"] for text in (
        "Wrote SQL queries to check inventory records.",
        "Answered printer tickets from branch offices.",
        "Wrote a thesis about tidal turbines.")]
    assert employers == ["Fabrikam", "Litware", ""]


def test_the_summary_and_letters_are_checked_by_sentence(api):
    draft = api.resume_draft("Wrote SQL queries.", summary=(
        "Software Engineer who wrote SQL queries to check inventory records. "
        "Led technical discovery."))
    clean, flagged = draft["summary_sentences"]
    assert clean["flags"] == [] and clean["source"]["employer"] == "Fabrikam"
    assert flags(flagged) == {"led": ("scope_verb", False),
                              "technical": ("unsupported_term", False),
                              "discovery": ("unsupported_term", False)}
    assert draft["summary_validation"]["needs_review"] is True

    letter = api.letter("I am excited to apply for the Data Analyst role at Contoso.",
                        "At Fabrikam, I wrote SQL queries to check inventory records. "
                        "I built Tableau reports, e.g. Weekly totals.")
    opening, work = [p["sentences"] for p in letter["paragraphs"]]
    assert [flags(s) for s in opening] == [{}]
    assert [flags(s) for s in work] == [{}, {"tableau": ("unsupported_term", False)}]
    assert work[0]["source"]["employer"] == "Fabrikam"
    assert letter["validation_summary"]["paragraphs_needing_review"] == 1


def test_edited_text_is_rechecked_by_sentence(api):
    draft = api.resume_draft("Built Tableau reports.", summary="Built Tableau reports.")
    job_id = api.job()
    draft["suggested_bullets"][0]["proposed_bullet"] = "Wrote SQL queries. Built Docker images."
    draft["summary"] = "Wrote SQL queries."
    draft = api.client.post(f"/jobs/{job_id}/recheck", json={"draft": draft}).json()
    assert [s["text"] for s in draft["suggested_bullets"][0]["sentences"]] == [
        "Wrote SQL queries.", "Built Docker images."]
    assert [s["flags"] for s in draft["summary_sentences"]] == [[]]
    assert draft["validation_summary"]["bullets_needing_review"] == 0

    letter = api.letter("I wrote SQL queries.")
    letter["paragraphs"][0]["text"] = "I wrote SQL queries. I built Tableau reports."
    letter = api.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                             json={"letter": letter}).json()
    assert [flags(s) for s in letter["paragraphs"][0]["sentences"]] == [
        {}, {"tableau": ("unsupported_term", False)}]


def test_words_that_claim_nothing_are_never_flagged(api):
    # The posting uses all four words and no source does.
    text = "Also wrote SQL queries at night, where such records were checked."
    assert api.sentence(text)["flags"] == []
    assert api.sentence(text, ids=[api.record_id])["source"]["employer"] == "Fabrikam"
    letter = api.letter("I also wrote SQL queries at night, where such records were checked.")
    assert letter["paragraphs"][0]["sentences"][0]["flags"] == []


HOURS = "Check inventory records with SQL. Hours: 10 am to 6 pm. Report to the AM."


@pytest.mark.parametrize("text", [
    "I am a software engineer who wrote SQL queries.",
    "I wrote SQL queries to check inventory records and am a software engineer.",
])
def test_i_am_is_not_flagged_because_of_a_time_of_day_in_the_posting(api, text):
    assert api.sentence(text, description=HOURS)["flags"] == []
    assert api.resume_draft(summary=text, description=HOURS)["summary_sentences"][0]["flags"] == []


@pytest.mark.parametrize("text", [
    "Wrote SQL queries to check inventory records before 10 am.",
    "Wrote SQL queries to check inventory records before 10am.",
    "I am the AM who wrote SQL queries to check inventory records.",
])
def test_a_time_of_day_or_a_title_taken_from_the_posting_is_still_flagged(api, text):
    assert "am" in flags(api.sentence(text, description=HOURS))


@pytest.mark.parametrize("word", ["adept", "complex", "proven"])
def test_inflating_words_are_flagged_unless_a_source_uses_them(api, word):
    text = f"Wrote {word} SQL queries to check inventory records."
    assert word not in POSTING.lower()
    assert flags(api.sentence(text)) == {word: ("inflating_word", False)}
    assert flags(api.letter(f"I {text.lower()}")["paragraphs"][0]["sentences"][0]) == {
        word: ("inflating_word", False)}

    api.client.post("/resume/upload", files={"file": (
        "r.txt", RESUME.replace("Wrote SQL", f"Wrote {word} SQL").encode(), "text/plain")})
    assert api.sentence(text)["flags"] == []


@pytest.mark.parametrize("text, word, kind, confirmable", [
    # An ordinary verb for the same activity: the only flag that can be confirmed.
    ("Analyzed inventory records with SQL queries.", "analyzed", "borderline_rewording", True),
    # The same verb where the source describes a minor part, or no source is found.
    ("Migrated billing services to Docker.", "migrated", "scope_verb", False),
    ("Analyzed penguins.", "analyzed", "unsupported_term", False),
    # The same word as a noun names a skill or practice.
    ("Wrote SQL queries to check inventory records for A/B testing.", "testing",
     "unsupported_term", False),
    ("Led the nightly import of inventory records.", "led", "scope_verb", False),
    ("Reduced invoice page load time from 6 seconds to 1 second.", "1", "changed_number", False),
    ("Wrote Tableau queries to check inventory records.", "tableau", "unsupported_term", False),
    ("Wrote SQL queries to check inventory records, improving accuracy.", "accuracy",
     "added_outcome", False),
    ("Wrote SQL queries to check inventory records, ensuring happiness.", "happiness",
     "added_outcome", False),
    # A fact from other work.
    ("Wrote SQL queries to check inventory records from printer tickets.", "printer",
     "other_source", False),
])
def test_only_an_ordinary_verb_for_the_same_activity_is_confirmable(
        api, text, word, kind, confirmable):
    assert flags(api.sentence(text))[word] == (kind, confirmable)


def test_an_unknown_record_reference_is_not_confirmable(api):
    sentence = api.sentence("Wrote SQL queries to check inventory records.", ids=[999])
    assert flags(sentence) == {"E999": ("invalid_reference", False)}


@pytest.mark.parametrize("verb", ["Documented", "Verified", "Queried", "Identified", "Discussed"])
def test_past_tense_of_an_ordinary_verb_is_confirmable(api, verb):
    sentence = api.sentence(f"{verb} inventory records after each nightly import.",
                            description=f"{verb} many different things every single day.")
    assert flags(sentence) == {verb.lower(): ("borderline_rewording", True)}


@pytest.mark.parametrize("source", [
    "Was involved in evaluating chatbot answers.",
    "Part of the team that rated chatbot answers.",
    "Took part in rating chatbot answers.",
])
def test_a_verb_for_a_minor_part_is_not_confirmable_however_it_is_worded(api, source):
    api.client.post("/experience", json={**RECORD, "content": source})
    assert flags(api.sentence("Analyzed chatbot answers.")) == {"analyzed": ("scope_verb", False)}


@pytest.mark.parametrize("header, employer", [
    ("Software Engineer\nFabrikam\n2021 - Present", "Fabrikam"),
    ("Fabrikam, Software Engineer, Jan 2021 - Present", "Fabrikam"),
    ("QA Tester at Fabrikam, 2018 - 2021", "Fabrikam"),
    # The title is not recognised, so either part could be the employer.
    ("Data Wrangler, Fabrikam, 2021 - Present", ""),
    ("Customer Success, Fabrikam (2021 - Present)", ""),
])
def test_employer_is_read_from_the_job_header_or_left_empty(api, header, employer):
    resume = f"Robin Vale\n{header}\n- Wrote SQL queries to check inventory records."
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    assert api.sentence("Wrote SQL queries to check inventory records.")[
        "source"]["employer"] == employer


def test_present_in_a_date_does_not_support_presented(api):
    letter = api.letter("I presented inventory records from the nightly import.")
    assert flags(letter["paragraphs"][0]["sentences"][0]) == {
        "presented": ("borderline_rewording", True)}


@pytest.mark.parametrize("word", ["cutting edge", "world class", "expert-level"])
def test_inflating_words_are_flagged_however_they_are_hyphenated(api, word):
    assert flags(api.sentence(f"Wrote {word} SQL queries to check inventory records.")) == {
        word: ("inflating_word", False)}


# --- Dropped qualifiers -------------------------------------------------------------

COURSEWORK = {**RECORD, "category": "Coursework", "company": "", "project": "Bike trips",
              "role": "Student", "content": "Coursework: counted bike trips per station in PySpark."}


def rule_flags(sentence):
    """The flags raised by a rule about the whole sentence, not by a word check."""
    return [f for f in sentence["flags"] if f["kind"] in ("dropped_qualifier", "wrong_employer")]


def test_coursework_restated_without_the_label_is_flagged(api):
    api.client.post("/experience", json=COURSEWORK)
    [dropped] = rule_flags(api.sentence("Counted bike trips per station in PySpark."))
    assert (dropped["kind"], dropped["word"], dropped["confirmable"]) == (
        "dropped_qualifier", "coursework", False)
    assert rule_flags(api.sentence("As coursework, counted bike trips per station in PySpark.")) == []


@pytest.mark.parametrize("record, unlabelled, labelled, label", [
    # The label may be in any field of the record.
    ({"category": "Coursework", "content": "Counted bike trips per station in PySpark."},
     "Counted bike trips per station in PySpark.",
     "For a university course, counted bike trips per station in PySpark.", "coursework"),
    ({"role": "Student", "content": "Counted bike trips per station in PySpark."},
     "Counted bike trips per station in PySpark.",
     "As a student, counted bike trips per station in PySpark.", "coursework"),
    ({"category": "Volunteering", "content": "Repaired donated laptops for local schools."},
     "Repaired donated laptops for local schools.",
     "As a volunteer, repaired donated laptops for local schools.", "volunteering"),
    ({"role": "Volunteer", "content": "Repaired donated laptops for local schools."},
     "Repaired donated laptops for local schools.",
     "Volunteered to repair donated laptops for local schools.", "volunteering"),
    # Saying who the work was for does not say that it was unpaid.
    ({"category": "Other", "content": "Volunteer work: scheduled weekend shifts for volunteers."},
     "Scheduled weekend shifts for volunteers.",
     "In a volunteer role, scheduled weekend shifts for volunteers.", "volunteering"),
    ({"category": "Hobby", "content": "Programmed a greenhouse thermostat in Rust."},
     "Programmed a greenhouse thermostat in Rust.",
     "As a hobby, programmed a greenhouse thermostat in Rust.", "hobby"),
    ({"project": "Personal project: greenhouse",
      "content": "Programmed a greenhouse thermostat in Rust."},
     "Programmed a greenhouse thermostat in Rust.",
     "For a personal project, programmed a greenhouse thermostat in Rust.", "hobby"),
])
def test_study_volunteering_and_hobby_records_need_their_label(
        api, record, unlabelled, labelled, label):
    api.client.post("/experience", json={
        **RECORD, "category": "Other", "company": "", "project": "", "role": "", **record})
    [dropped] = rule_flags(api.sentence(unlabelled))
    assert (dropped["kind"], dropped["word"], dropped["confirmable"]) == (
        "dropped_qualifier", label, False)
    assert rule_flags(api.sentence(labelled)) == []


@pytest.mark.parametrize("record", [
    {"role": "Volunteer Coordinator", "content": "Scheduled weekend shifts for forty volunteers."},
    {"role": "Student Support Officer", "content": "Scheduled weekend shifts for exam helpers."},
    {"role": "Developer", "content": "Built the student course registration database."},
    {"role": "Trainer", "content": "Wrote weekend training course handouts for new drivers."},
])
def test_paid_work_with_students_or_volunteers_needs_no_label(api, record):
    api.client.post("/experience", json={**RECORD, "category": "Other", **record})
    assert rule_flags(api.sentence(record["content"])) == []


def test_a_sentence_without_a_clear_match_drops_no_label(api):
    api.client.post("/experience", json={
        **COURSEWORK, "content": "Coursework: wrote SQL queries to check bike records."})
    # Two shared words are too few, and ordinary work that matches as well comes first.
    assert rule_flags(api.sentence("Counted bike records.")) == []
    assert rule_flags(api.sentence("Wrote SQL queries to check records.")) == []


def test_dropped_labels_are_flagged_in_summaries_letters_and_edits(api):
    api.client.post("/experience", json=COURSEWORK)
    text = "Counted bike trips per station in PySpark."
    draft = api.resume_draft("Wrote SQL queries.", summary=text)
    assert [f["kind"] for f in rule_flags(draft["summary_sentences"][0])] == ["dropped_qualifier"]
    assert draft["summary_validation"]["needs_review"] is True

    job_id = api.job()
    draft["suggested_bullets"][0]["proposed_bullet"] = text
    draft["summary"] = f"As coursework, {text.lower()}"
    draft = api.client.post(f"/jobs/{job_id}/recheck", json={"draft": draft}).json()
    assert rule_flags(draft["summary_sentences"][0]) == []
    assert len(rule_flags(draft["suggested_bullets"][0]["sentences"][0])) == 1

    letter = api.letter("I wrote SQL queries.")
    letter["paragraphs"][0]["text"] = f"I {text.lower()}"
    letter = api.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                             json={"letter": letter}).json()
    assert len(rule_flags(letter["paragraphs"][0]["sentences"][0])) == 1


def test_a_labelled_resume_line_needs_its_label_too(api):
    # The same work on the resume must not hide the record's label.
    api.client.post("/experience", json=COURSEWORK)
    resume = RESUME + "\nCOURSEWORK\n- Counted bike trips per station in PySpark."
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    [dropped] = rule_flags(api.sentence("Counted bike trips per station in PySpark."))
    assert dropped["word"] == "coursework"


SIDE_PROJECTS = RESUME + """
SIDE PROJECTS
Greenhouse Controller
Rust, 2024
- Programmed a greenhouse thermostat in Rust with a humidity sensor.
- Logged greenhouse temperature readings to a Postgres table every minute.
Chess Clock
Kotlin, 2023
- Designed a chess clock app in Kotlin with vibration alerts."""
THERMOSTAT = "I programmed a greenhouse thermostat in Rust with a humidity sensor."
READINGS = "I logged greenhouse temperature readings to a Postgres table every minute."
CLOCK = "I designed a chess clock app in Kotlin with vibration alerts."


def dropped_in(api, *paragraphs):
    """For each sentence of a letter, whether it drops a label."""
    return [[any(f["kind"] == "dropped_qualifier" for f in s["flags"]) for s in p["sentences"]]
            for p in api.letter(*paragraphs)["paragraphs"]]


def test_a_label_holds_for_the_same_project_in_a_letter_paragraph(api):
    api.client.post("/resume/upload", files={"file": ("r.txt", SIDE_PROJECTS.encode(), "text/plain")})
    labelled = f"As a side project, {THERMOSTAT}"
    assert dropped_in(api, f"{THERMOSTAT} {READINGS}") == [[True, True]]
    assert dropped_in(api, f"{labelled} {READINGS}") == [[False, False]]
    # Naming the project says it too.
    assert dropped_in(api, "My side project was a greenhouse controller in Rust. " + READINGS) == [
        [False, False]]
    # Not for another project, another paragraph, or after the paragraph turns to paid work.
    assert dropped_in(api, f"{labelled} {CLOCK}") == [[False, True]]
    assert dropped_in(api, labelled, READINGS) == [[False], [True]]
    assert dropped_in(api, f"{labelled} At Litware, I answered printer tickets from 30 branch "
                           f"offices. {READINGS}") == [[False, False, True]]


@pytest.mark.parametrize("paid", [
    "Professionally, I maintained billing exports. {}", "At work, {}", "For paying clients, {}",
    "I was employed to do more: {}", "I wrote SQL queries to check inventory records after each import. {}"])
def test_a_label_ends_where_the_paragraph_turns_to_paid_work(api, paid):
    api.client.post("/resume/upload", files={"file": ("r.txt", SIDE_PROJECTS.encode(), "text/plain")})
    assert dropped_in(api, f"As a side project, {THERMOSTAT} {paid.format(READINGS)}")[0][-1]
    # A sentence about nothing in particular does not end it.
    assert dropped_in(api, f"As a side project, {THERMOSTAT} It was fun. {READINGS}") == [[False] * 3]


def test_a_line_that_also_stands_under_a_job_gets_no_label(api):
    line = "- Programmed a greenhouse thermostat in Rust with a humidity sensor."
    assert len(unsaid_labels(SIDE_PROJECTS)) == 3
    both = SIDE_PROJECTS.replace("- Answered printer", f"{line}\n- Answered printer")
    assert line[2:] not in unsaid_labels(both) and len(unsaid_labels(both)) == 2


def test_a_label_does_not_hold_between_bullets_of_an_unnamed_list(api):
    resume = RESUME + """
COURSEWORK
- Counted bike trips per station in PySpark.
- Mapped harbour noise levels with Leaflet."""
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    assert dropped_in(api, "As coursework, I counted bike trips per station in PySpark. "
                           "I mapped harbour noise levels with Leaflet.") == [[False, True]]


# --- Wrong employers in letters -------------------------------------------------------

def employer_flags(paragraph):
    """For each sentence, the employer its source gives where the paragraph names another."""
    return [[f["source_employer"] for f in rule_flags(s) if f["kind"] == "wrong_employer"]
            for s in paragraph["sentences"]]


def test_a_letter_sentence_under_the_wrong_employer_is_flagged(api):
    letter = api.letter(
        "At Litware, I answered printer tickets from branch offices. "
        "I wrote SQL queries to check inventory records.",
        "At Fabrikam, I wrote SQL queries to check inventory records.")
    wrong, right = letter["paragraphs"]
    assert employer_flags(wrong) == [[], ["Fabrikam"]]
    [flagged] = rule_flags(wrong["sentences"][1])
    assert (flagged["word"], flagged["confirmable"]) == ("Litware", False)
    assert wrong["validation"]["needs_review"] is True
    assert employer_flags(right) == [[]]


@pytest.mark.parametrize("paragraph", [
    # No employer named, or none before the sentence.
    "I wrote SQL queries to check inventory records.",
    # Two shared words are not a clear match.
    "At Litware, I kept inventory records.",
    # The sentence itself names the right employer.
    "At Litware, I answered printer tickets. At Fabrikam, I wrote SQL queries to check "
    "inventory records.",
    # It says the work was not done for an employer.
    "At Litware, I answered printer tickets. As coursework, I wrote SQL queries to check "
    "inventory records.",
])
def test_no_wrong_employer_without_a_clear_contradiction(api, paragraph):
    [checked] = api.letter(paragraph)["paragraphs"]
    assert not any(employer_flags(checked))


def test_a_record_and_the_resume_may_word_an_employer_differently(api):
    api.client.post("/experience", json={
        **RECORD, "role": "Software Engineer", "company": "Fabrikam Inc.",
        "content": "Tuned nightly Oracle backups."})
    letter = api.letter("At Fabrikam, I tuned nightly Oracle backups.",
                        "At Litware, I tuned nightly Oracle backups.")
    assert [employer_flags(p) for p in letter["paragraphs"]] == [[[]], [["Fabrikam Inc."]]]


def test_work_done_at_both_employers_is_not_flagged(api):
    api.client.post("/experience", json={
        **RECORD, "role": "Technician", "company": "Litware",
        "content": "Wrote SQL queries to check inventory records after each nightly import."})
    letter = api.letter("At Litware, I wrote SQL queries to check inventory records.")
    assert employer_flags(letter["paragraphs"][0]) == [[]]


def test_wrong_employers_are_flagged_when_an_edited_letter_is_rechecked(api):
    letter = api.letter("At Fabrikam, I wrote SQL queries to check inventory records.")
    letter["paragraphs"][0]["text"] = "At Litware, I wrote SQL queries to check inventory records."
    letter = api.client.post(f"/jobs/{api.job()}/cover-letter/recheck",
                             json={"letter": letter}).json()
    assert employer_flags(letter["paragraphs"][0]) == [["Fabrikam"]]


def test_the_employer_rule_is_for_letters_only(api):
    bullet = api.sentence("Wrote SQL queries to check inventory records for Litware.")
    assert rule_flags(bullet) == []


def test_confirmed_words_do_not_clear_the_rules(api):
    api.client.post("/experience", json=COURSEWORK)
    confirmed_before(("coursework", "unsupported_job_terms"), ("Litware", "unsupported_job_terms"))
    letter = api.letter("I counted bike trips per station in PySpark.",
                        "At Litware, I wrote SQL queries to check inventory records.")
    assert [f["kind"] for p in letter["paragraphs"] for f in rule_flags(p["sentences"][0])] == [
        "dropped_qualifier", "wrong_employer"]


@pytest.mark.parametrize("heading", ["HOBBIES", "Hobbies", "Volunteer Experience", "Academic Projects"])
def test_a_resume_section_heading_labels_its_lines(api, heading):
    resume = RESUME + f"\n{heading}\n- Counted bike trips per station in PySpark."
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    assert len(rule_flags(api.sentence("Counted bike trips per station in PySpark."))) == 1


def test_an_employer_in_capitals_on_the_resume_is_recognised(api):
    resume = RESUME.replace("Fabrikam", "FABRIKAM")
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    letter = api.letter("At Fabrikam, I answered printer tickets from branch offices.")
    assert employer_flags(letter["paragraphs"][0]) == [["Litware"]]


def test_mentioning_a_degree_does_not_make_work_coursework(api):
    letter = api.letter("At Litware, building on my degree, I wrote SQL queries to check "
                        "inventory records.")
    assert employer_flags(letter["paragraphs"][0]) == [["Fabrikam"]]


def test_a_shortened_employer_name_is_recognised(api):
    resume = RESUME.replace("Fabrikam", "Fabrikam Software")
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    wrong, right = api.letter(
        "At Fabrikam, I answered printer tickets from branch offices.",
        "At Fabrikam, I wrote SQL queries to check inventory records.")["paragraphs"]
    assert employer_flags(wrong) == [["Litware"]]
    assert employer_flags(right) == [[]]


@pytest.mark.parametrize("mention", ["After leaving Fabrikam, I learned a lot.",
                                     "Unlike Fabrikam, it was small."])
def test_mentioning_another_employer_in_passing_does_not_move_the_paragraph(api, mention):
    [checked] = api.letter(
        f"At Litware, I answered printer tickets. {mention} I answered printer tickets from "
        "branch offices. I wrote SQL queries to check inventory records.")["paragraphs"]
    assert employer_flags(checked) == [[], [], [], ["Fabrikam"]]


def test_work_done_before_leaving_an_employer_belongs_to_it(api):
    [checked] = api.letter(
        "At Litware, I answered printer tickets. Before leaving Fabrikam, I wrote SQL queries "
        "to check inventory records.")["paragraphs"]
    assert employer_flags(checked) == [[], []]


@pytest.mark.parametrize("category, role, flagged", [
    ("Education", "", 1), ("University", "", 1), ("Education", "Teacher", 0)])
def test_an_education_record_is_study_unless_it_was_a_job(api, category, role, flagged):
    text = "Counted bike trips per station in PySpark."
    api.client.post("/experience", json={
        **RECORD, "category": category, "role": role, "content": text})
    assert len(rule_flags(api.sentence(text))) == flagged


def test_a_volunteer_job_header_on_the_resume_covers_its_lines_only(api):
    resume = RESUME.replace("SKILLS", """Volunteer Technician, Helping Hands (2015 - 2017)
- Repaired donated laptops for local schools.
Cashier Assistant, Tailspin (2013 - 2015)
- Counted till receipts every closing shift.
SKILLS""")
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    [dropped] = rule_flags(api.sentence("Repaired donated laptops for local schools."))
    assert dropped["word"] == "volunteering"
    assert rule_flags(api.sentence("Counted till receipts every closing shift.")) == []


def test_a_wrong_employer_flag_gives_the_name_as_the_letter_does(api):
    resume = RESUME.replace("Fabrikam", "Fabrikam Software")
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    letter = api.letter("At Fabrikam Software, I answered printer tickets from branch offices.")
    [flagged] = rule_flags(letter["paragraphs"][0]["sentences"][0])
    assert flagged["word"] == "Fabrikam Software"


def test_the_resume_prompt_labels_each_line_of_a_side_project(api):
    api.client.post("/resume/upload", files={"file": ("r.txt", SIDE_PROJECTS.encode(), "text/plain")})
    prompts = []

    def generate(prompt, json_mode=False, model=None):
        prompts.append(prompt)
        return json.dumps({"summary": "", "keywords_to_consider": [], "gaps": [], "suggested_bullets": [
            {"proposed_bullet": "Wrote SQL queries to check inventory records.", "evidence_ids": []}]})
    api.monkeypatch.setattr(services, "generate", generate)
    draft = api.client.post(f"/jobs/{api.job()}/tailor").json()
    [prompt] = prompts
    assert "in Rust with a humidity sensor. (side project)\n" in prompt
    assert "with vibration alerts. (side project)" in prompt
    assert "after each nightly import.\n" in prompt  # paid work has no label
    assert "side project" not in json.dumps(draft)


def test_the_label_of_a_heading_is_no_word_of_another_source(api):
    resume = SIDE_PROJECTS.replace("- Answered printer", "- Moved tills to the side entrance.\n- Answered printer")
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    text = "As a side project, programmed a greenhouse thermostat in Rust with a humidity sensor."
    assert flags(api.sentence(text)) == {}
