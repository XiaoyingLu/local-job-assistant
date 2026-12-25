"""Letters for solutions engineer and data analyst jobs are written from facts the user
chose, through the HTTP API with only Ollama faked."""
import io
import json
import re
import pytest
from docx import Document
from fastapi.testclient import TestClient
from backend.app import config, services
from backend.app.main import app
from backend.app.rule_sets import RULE_SETS
from evals import run_eval

NEW_KINDS = ["solutions_engineer", "data_analyst"]
RESUME = """Robin Vale
SUMMARY
Software engineer with 6 years of experience building web applications.
EXPERIENCE
Software Engineer, Fabrikam (2021 - Present)
- Wrote SQL queries to check inventory records after each nightly import.
- Assisted with the migration of billing services to Docker.
- Reduced invoice page load time from 6 seconds to 2 seconds by caching responses.
- Added webhooks that send order updates to two shipping providers.
Litware Inc.
Support Technician
2018 - 2021
- Answered printer tickets from 30 branch offices.
- Kept a spreadsheet of spare parts for the repair team.
- Installed card readers in 12 shops with a colleague.
SKILLS
Python, SQL, Docker, webhooks, spreadsheets"""
POSTING = "Analyze inventory records with SQL and Tableau, and present findings to customers."
RECORDS = [
    {"category": "Demo", "company": "Northwind", "project": "Returns screen",
     "role": "Office Assistant", "content": "Showed warehouse supervisors the returns screen.",
     "skills": [], "evidence_note": "Ask Sam.", "verified": True},
    {"category": "Coursework", "company": "", "project": "Bike trips", "role": "Student",
     "content": "Counted bike trips per station in PySpark.", "skills": [], "verified": True},
    {"category": "Demo", "company": "Fabrikam", "content": "Ran a Kafka cluster.",
     "skills": [], "verified": False},
]
MIDDLE = [
    "At Fabrikam, as a Software Engineer, I wrote SQL queries to check inventory records "
    "after each nightly import.",
    "As coursework, I counted bike trips per station in PySpark."]
OPENING = ("I am applying for the Data Analyst role at Contoso. I am a software engineer with "
           "6 years of experience building web applications.")
CLOSING = "I would welcome the opportunity to talk about the role."


class Letters:
    """The app with a resume and records, and a fake model that picks facts by their text."""

    def __init__(self, client, monkeypatch, resume=RESUME):
        self.client = client
        self.prompts = []
        self.picks = ["SQL queries", "webhooks that", "printer tickets", "spare parts", "bike trips"]
        self.middle = MIDDLE
        monkeypatch.setattr(services, "generate", self.generate)
        self.upload(resume)
        for record in RECORDS:
            client.post("/experience", json=record)

    def upload(self, resume):
        self.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})

    def generate(self, prompt, json_mode=False, model=None):
        self.prompts.append(prompt)
        numbered = dict(re.findall(r"^\[(F\d+)\] (.*)$", prompt, re.MULTILINE))
        picked = [next(n for n, text in numbered.items() if pick in text)
                  for pick in self.picks] if numbered else []
        return json.dumps({"facts": picked, "gaps": ["Tableau"], "paragraphs": [
            {"text": text, "evidence_ids": []} for text in self.middle]})

    def job(self, kind="data_analyst", **fields):
        return self.client.post("/jobs", json={
            "title": "Data Analyst", "company": "Contoso", "description": POSTING,
            "kind_of_role": kind, **fields}).json()["id"]

    def suggest(self, job_id=None):
        response = self.client.post(f"/jobs/{job_id or self.job()}/cover-letter/facts")
        assert response.status_code == 200, response.text
        return response.json()

    def write(self, facts, job_id=None):
        return self.client.post(f"/jobs/{job_id or self.job()}/cover-letter", json={"facts": facts})


@pytest.fixture
def letters(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    with TestClient(app) as client:
        yield Letters(client, monkeypatch)


def ticked(suggestion):
    return [f for f in suggestion["facts"] if f["suggested"]]


def texts(facts):
    return [f["text"] for f in facts]


def named(facts, *parts):
    return [next(f for f in facts if part in f["text"]) for part in parts]


# --- Suggesting facts ---------------------------------------------------------------------

@pytest.mark.parametrize("kind", NEW_KINDS)
def test_suggested_facts_are_ticked_and_every_other_usable_fact_is_listed(letters, kind):
    suggestion = letters.suggest(letters.job(kind))
    assert texts(ticked(suggestion)) == [
        "Wrote SQL queries to check inventory records after each nightly import.",
        "Added webhooks that send order updates to two shipping providers.",
        "Answered printer tickets from 30 branch offices.",
        "Kept a spreadsheet of spare parts for the repair team.",
        "Counted bike trips per station in PySpark."]
    assert sorted(texts(f for f in suggestion["facts"] if not f["suggested"])) == [
        "Assisted with the migration of billing services to Docker.",
        "Installed card readers in 12 shops with a colleague.",
        "Reduced invoice page load time from 6 seconds to 2 seconds by caching responses.",
        "Showed warehouse supervisors the returns screen."]
    assert suggestion["gaps"] == ["Tableau"]
    [prompt] = letters.prompts
    assert "Ask Sam" not in prompt and "Kafka" not in prompt


def test_a_fact_shows_its_employer_title_and_whether_it_is_study(letters):
    facts = letters.suggest()["facts"]
    shown = [(f["employer"], f["title"], f["study"]) for f in named(
        facts, "SQL queries", "printer", "returns screen", "bike trips")]
    assert shown == [("Fabrikam", "Software Engineer", False),
                     ("Litware Inc.", "Support Technician", False),
                     ("Northwind", "Office Assistant", False), ("", "Student", True)]


@pytest.mark.parametrize("header, title", [
    ("Fabrikam - Data Engineer (2021 - Present)", "Data Engineer"),
    ("Fabrikam Inc.\nLeeds, UK\nConsultant — Data Engineering\nMar 2021 – Present",
     "Consultant — Data Engineering"),
    ("Senior Engineer at Fabrikam, 2021 - Present", "Senior Engineer"),
    ("FABRIKAM - Data Engineer, 2021 - Present", "Data Engineer"),
])
def test_the_title_is_the_one_the_resume_gives(letters, header, title):
    letters.upload(RESUME.replace("Software Engineer, Fabrikam (2021 - Present)", header))
    [fact] = named(letters.suggest()["facts"], "SQL queries")
    assert fact["title"] == title and fact["employer"].lower().startswith("fabrikam")


def test_a_record_takes_the_title_the_resume_gives(letters):
    letters.client.post("/experience", json={
        **RECORDS[0], "company": "Fabrikam", "role": "Backend helper",
        "content": "Joined four calls with shipping providers."})
    [fact] = named(letters.suggest()["facts"], "Joined four calls")
    assert fact["title"] == "Software Engineer"


def test_work_is_listed_whatever_its_heading_or_length_but_tool_lists_are_not(letters):
    letters.upload(RESUME.replace("SKILLS\n", """CONTOSO TECHNOLOGIES
Data Analyst, 2016 - 2018
- Charted weekly sales for three shop managers.
- Migrated billing to Docker.
- Tools: Python, SQL, Docker, Excel, Tableau
SKILLS
"""))
    listed = texts(letters.suggest()["facts"])
    assert "Charted weekly sales for three shop managers." in listed
    assert "Migrated billing to Docker." in listed
    assert not any("Excel" in text for text in listed)


PROJECT = RESUME.replace("SKILLS\n", """PROJECTS
- Drew a map of walking routes with Leaflet for a local club.
SKILLS
""")


def test_work_without_an_employer_is_not_credited_to_one(letters):
    letters.upload(PROJECT)
    letters.picks = ["Leaflet", "SQL queries", "printer tickets", "returns screen"]
    facts = letters.suggest()["facts"]
    chosen = [f for f in facts if f["suggested"]]
    assert {f["employer"] for f in chosen} == {"", "Fabrikam"} and len(chosen) == 4
    letters.prompts.clear()
    for order in (["Leaflet", "SQL queries", "printer", "returns screen"],
                  ["SQL queries", "printer", "returns screen", "Leaflet"]):
        assert letters.write(named(facts, *order)).status_code == 200
        blocks = letters.prompts.pop().split("\nFACTS:\n")[1].strip().split("\n\n")
        assert sorted(b.splitlines()[0] for b in blocks) == [
            "EMPLOYER: (not listed)", "EMPLOYER: Fabrikam | Title held there: Software Engineer",
            "EMPLOYER: Litware Inc. | Title held there: Support Technician",
            "EMPLOYER: Northwind | Title held there: Office Assistant"]


def test_a_record_that_repeats_a_resume_line_is_listed_once(letters):
    line = "Answered printer tickets from 30 branch offices."
    letters.client.post("/experience", json={**RECORDS[0], "company": "Litware", "content": line})
    assert texts(letters.suggest()["facts"]).count(line) == 1


def test_an_unusable_suggestion_is_a_502(letters, monkeypatch):
    for reply in ("no json", "[]", '{"gaps": []}'):
        monkeypatch.setattr(services, "generate", lambda *a, reply=reply, **k: reply)
        assert letters.client.post(
            f"/jobs/{letters.job()}/cover-letter/facts").status_code == 502


def test_the_suggestion_keeps_to_two_employers_and_six_facts(letters):
    letters.picks = ["SQL queries", "returns screen", "printer tickets", "webhooks that",
                     "migration", "caching"]
    chosen = ticked(letters.suggest())
    assert {f["employer"] for f in chosen} == {"Fabrikam", "Northwind"}
    assert len(chosen) == 5

    letters.picks = ["SQL queries", "webhooks that", "migration", "caching", "printer tickets",
                     "spare parts", "card readers", "bike trips"]
    chosen = ticked(letters.suggest())
    assert len([f for f in chosen if not f["study"]]) == 6
    assert "Installed card readers" not in " ".join(texts(chosen))


def test_a_short_suggestion_is_filled_up_to_four(letters):
    letters.picks = ["printer tickets"]
    chosen = ticked(letters.suggest())
    assert len(chosen) == 4 and "printer tickets" in chosen[0]["text"]
    assert len({f["employer"] for f in chosen}) <= 2

    # Two employers with one fact each cannot give four.
    letters.client.post("/experience", json={
        **RECORDS[0], "company": "Tailspin", "content": "Counted stock in a bicycle shop."})
    letters.picks = ["returns screen", "bicycle shop"]
    chosen = ticked(letters.suggest())
    assert len(chosen) == 4 and "returns screen" in " ".join(texts(chosen))
    assert len({f["employer"] for f in chosen}) == 2


# --- Writing from the kept facts ------------------------------------------------------------

def test_only_the_kept_facts_reach_the_model(letters):
    facts = letters.suggest()["facts"]
    kept = named(facts, "SQL queries", "caching", "card readers", "returns screen", "bike trips")
    letters.prompts.clear()
    assert letters.write(kept).status_code == 200
    [prompt] = letters.prompts
    for fact in facts:
        assert (fact["text"] in prompt) == (fact in kept), fact["text"]
    assert "6 years" not in prompt and "Python" not in prompt and "Ask Sam" not in prompt
    for rule in ("coursework", "Do not praise", "Its phrases describe", "120 to 180 words",
                 "in a previous role"):
        assert rule in prompt


@pytest.mark.parametrize("parts, status", [
    (["SQL queries", "webhooks", "printer"], 400),
    # Study work does not count towards the four.
    (["SQL queries", "webhooks", "printer", "bike trips"], 400),
    (["SQL queries", "webhooks", "printer", "spare parts"], 200),
    # The user may choose from more than two employers.
    (["SQL queries", "webhooks", "printer", "returns screen", "bike trips"], 200),
    (["SQL queries", "webhooks", "migration", "caching", "printer", "spare parts",
      "bike trips"], 200),
    (["SQL queries", "webhooks", "migration", "caching", "printer", "spare parts",
      "card readers"], 400)])
def test_four_to_six_facts_must_be_kept(letters, parts, status):
    kept = named(letters.suggest()["facts"], *parts)
    letters.prompts.clear()
    assert letters.write(kept).status_code == status
    assert len(letters.prompts) == (1 if status == 200 else 0)


def test_the_same_fact_sent_twice_counts_once(letters):
    kept = named(letters.suggest()["facts"], "SQL queries", "webhooks", "printer")
    assert letters.write(kept + kept[:1]).status_code == 400


def test_a_letter_without_chosen_facts_is_refused(letters):
    letters.prompts.clear()
    refused = letters.client.post(f"/jobs/{letters.job()}/cover-letter")
    assert refused.status_code == 400 and "facts" in refused.json()["detail"]
    assert letters.prompts == []


def test_a_fact_that_changed_since_the_suggestion_is_refused(letters):
    kept = ticked(letters.suggest())
    letters.upload(RESUME.replace("30 branch", "40 branch"))
    letters.prompts.clear()
    refused = letters.write(kept)
    assert refused.status_code == 409 and letters.prompts == []


# --- Opening and closing --------------------------------------------------------------------

def body(letter):
    return [p["text"] for p in letter["paragraphs"]]


def test_the_app_writes_the_opening_and_closing_and_exports_them(letters):
    job_id = letters.job()
    letter = letters.write(ticked(letters.suggest(job_id)), job_id).json()
    assert body(letter) == [OPENING, *MIDDLE, CLOSING]
    assert [p["validation"]["needs_review"] for p in letter["paragraphs"]] == [False] * 4
    export = letters.client.post(f"/jobs/{job_id}/cover-letter/export",
                                 json={"paragraphs": body(letter)})
    lines = [p.text for p in Document(io.BytesIO(export.content)).paragraphs]
    start = lines.index("Dear Hiring Manager,")
    assert lines[start + 1:start + 5] == [OPENING, *MIDDLE, CLOSING]


@pytest.mark.parametrize("line, sentence", [
    ("SUMMARY\nI build web applications.", ""),
    ("SUMMARY\n6 years of experience in web applications.", ""),
    ("SUMMARY\nTrained an engineer with 6 years of experience.", ""),
    ("SUMMARY\nAnalyst with over 6 years of experience. Likes maps.",
     " I am an analyst with over 6 years of experience."),
    ("SUMMARY\nLead engineer with 9 years of experience.",
     " I am a lead engineer with 9 years of experience."),
    ("SUMMARY\nSoftware Engineer | 6 years of experience in web applications",
     " I am a Software Engineer with 6 years of experience in web applications."),
    ("SUMMARY\nSENIOR ENGINEER WITH 6 YEARS OF EXPERIENCE", ""),
    ("SUMMARY\nI am a QA engineer with 6+ years of testing experience.",
     " I am a QA engineer with 6+ years of testing experience."),
    ("Python developer with six years of experience\nSUMMARY\nI build web applications.",
     " I am a Python developer with six years of experience."),
])
def test_title_and_years_come_from_the_resume_or_are_left_out(letters, line, sentence):
    letters.upload(re.sub(r"SUMMARY\n.*", line, RESUME))
    letter = letters.write(ticked(letters.suggest())).json()
    assert body(letter)[0] == "I am applying for the Data Analyst role at Contoso." + sentence


def test_the_opening_does_without_a_company(letters):
    job_id = letters.job(company="")
    letter = letters.write(ticked(letters.suggest(job_id)), job_id).json()
    assert body(letter)[0].startswith("I am applying for the Data Analyst role. I am a")


def test_fixed_text_is_not_flagged_but_an_edit_of_it_is(letters):
    # The posting uses the words of the fixed text.
    job_id = letters.job(description="Talk to customers, welcome visitors, applying SQL daily.")
    letter = letters.write(ticked(letters.suggest(job_id)), job_id).json()
    assert not any(s["flags"] for i in (0, -1) for s in letter["paragraphs"][i]["sentences"])
    # Nor is the judge asked about it.
    assert {s["judge"] for i in (0, -1) for s in letter["paragraphs"][i]["sentences"]} == {
        "not_flagged"}

    letter["paragraphs"][-1]["text"] += " I led 9 visitors."
    checked = letters.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                                  json={"letter": letter}).json()
    fixed, added = checked["paragraphs"][-1]["sentences"]
    assert fixed["flags"] == [] and {f["word"] for f in added["flags"]} >= {"led", "9"}
    assert added["judge"] != "not_flagged"


# --- Length ---------------------------------------------------------------------------------

def test_a_short_letter_is_never_lengthened(letters):
    job_id = letters.job()
    kept = ticked(letters.suggest(job_id))
    letters.prompts.clear()
    letter = letters.write(kept, job_id).json()
    assert len(letters.prompts) == 1
    # The length is that of the paragraphs the model wrote.
    assert letter["length"] == {"words": 28, "min": 120, "max": 180, "short": True,
                                "long": False, "can_lengthen": False}
    refused = letters.client.post(f"/jobs/{job_id}/cover-letter/expand", json={"letter": letter})
    assert refused.status_code == 400 and len(letters.prompts) == 1
    checked = letters.client.post(f"/jobs/{job_id}/cover-letter/recheck",
                                  json={"letter": letter}).json()
    assert checked["length"] == letter["length"]


@pytest.mark.parametrize("kind", ["software_engineer", "other"])
def test_other_jobs_keep_todays_letter(letters, kind):
    job_id = letters.job(kind)
    refused = letters.client.post(f"/jobs/{job_id}/cover-letter/facts")
    assert refused.status_code == 400 and letters.prompts == []
    letter = letters.client.post(f"/jobs/{job_id}/cover-letter").json()
    first, second = letters.prompts  # written, then lengthened
    assert "SOURCE RESUME" in first and "250 to 350 words" in first
    assert "UNUSED SOURCE FACTS" in second
    assert body(letter) == MIDDLE and "can_lengthen" not in letter["length"]


def test_evals_write_a_short_letter_from_the_suggestion(letters):
    case = {"name": "made_up", "resume": RESUME, "evidence": [],
            "job": {"title": "Data Analyst", "company": "Contoso", "description": POSTING},
            "expect": {"gap_terms_any": ["tableau"]},
            "mock_letter_response": {"paragraphs": [{"text": MIDDLE[0], "evidence_ids": []}],
                                     "gaps": ["Tableau"]}}
    result = run_eval.run_case(case, mock=True, task="letter", rules=RULE_SETS["sentence"])
    assert result["passed"] and body(result["letter"]) == [OPENING, MIDDLE[0], CLOSING]


# --- Record ids ---------------------------------------------------------------------------

def references(letter):
    return [f["word"] for p in letter["paragraphs"] for s in p["sentences"] for f in s["flags"]
            if f["kind"] == "invalid_reference"]


def with_ids(letters, monkeypatch, ids, text=MIDDLE[0]):
    """The model returns one middle paragraph that cites ids."""
    def generate(prompt, json_mode=False, model=None):
        letters.prompts.append(prompt)
        return json.dumps({"paragraphs": [{"text": text, "evidence_ids": ids}]})
    monkeypatch.setattr(services, "generate", generate)


def test_ids_invented_for_resume_lines_are_not_flagged(letters, monkeypatch):
    facts = named(letters.suggest()["facts"], "SQL queries", "webhooks that", "printer", "spare")
    with_ids(letters, monkeypatch, [7, 8, 9], MIDDLE[0].replace("import.", "import (E9)."))
    letter = letters.write(facts).json()
    assert references(letter) == []
    assert body(letter)[1:-1] == [MIDDLE[0]]
    assert "evidence_ids must always be []" in letters.prompts[-1]


def test_an_unknown_id_is_ignored_when_a_kept_fact_is_a_record(letters, monkeypatch):
    facts = named(letters.suggest()["facts"], "SQL queries", "webhooks that", "printer", "returns")
    known = next(f["record_id"] for f in facts if f["record_id"] is not None)
    with_ids(letters, monkeypatch, [known, 98], MIDDLE[0].replace("import.", "import (E99)."))
    letter = letters.write(facts).json()
    assert references(letter) == []
    assert letter["paragraphs"][1]["evidence_ids"] == [known]
    assert body(letter)[1:-1] == [MIDDLE[0]]
    assert f"The only valid evidence ids are: {known}." in letters.prompts[-1]


# --- The source's own label -----------------------------------------------------------------

def test_the_model_gets_the_label_that_the_source_uses(letters):
    letters.upload(RESUME + """
SIDE PROJECTS
Greenhouse Controller
Rust, 2024
- Programmed a greenhouse thermostat in Rust with a humidity sensor.""")
    facts = named(letters.suggest()["facts"], "SQL queries", "webhooks that", "printer", "spare",
                  "greenhouse", "bike trips")
    letters.write(facts)
    prompt = letters.prompts[-1]
    assert "with a humidity sensor. (side project)" in prompt
    assert "in PySpark. (coursework)" in prompt and "(hobby)" not in prompt
