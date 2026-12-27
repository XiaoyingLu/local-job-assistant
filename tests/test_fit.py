"""What a posting asks for and which source lines back it, with the model faked."""
import json

import pytest

from backend.app import fit
from backend.app.fit import CHECK, NOT_SHOWN, RELATED, SHOWN, Requirement

RESUME = """Robin Vale
Support Analyst | robin@mail.test

EXPERIENCE

Support Analyst, Fabrikam (2020 - Present)
- Wrote SQL queries to check inventory records.
- Answered printer tickets from 30 branch offices.

SKILLS
SQL, Tableau, Jira

EDUCATION
BSc Physics, Northfield College, 2019
"""
RECORD = {"id": 7, "category": "Coursework", "content": "Coursework: cleaned survey data in R.",
          "skills": ["R", "pandas"], "company": "Evening College", "project": "Survey", "role": "",
          "start_date": "", "end_date": "", "verified": 1, "evidence_note": ""}
POSTING = """About us
We make shelves.
Requirements:
- Experience writing SQL queries
- You are fluent in R and have experience with Tableau
- Curiosity
Nice to have:
- A degree in physics with at least 2 years of lab work
We are based in Oslo.
"""
LINES = fit.source_lines(RESUME, [RECORD])


def line(text):
    return next(found for found in LINES if text in found.shown_text)


def settle(words, *cited, proposed=SHOWN, **options):
    return fit.settle(Requirement(words, **options), proposed, [line(text) for text in cited])


class Model:
    """Answers the questions, and keeps the prompts."""

    def __init__(self, required=(), nice=(), kinds=(), result=None, sure=1.0):
        self.sure = sure
        self.answers = {"required": {"required": list(required), "nice_to_have": list(nice)},
                        "items": {"items": list(kinds)},
                        "result": result or {"lines": [], "result": NOT_SHOWN}}
        self.prompts = []

    def answer(self, prompt, schema):
        self.prompts.append(prompt)
        return json.dumps(self.answers[next(key for key in schema["required"] if key in self.answers)])

    def yes(self, prompt):
        self.prompts.append(prompt)
        return self.sure


def number(text):
    return next(n for n, found in enumerate(fit.posting_lines(POSTING), 1) if text in found.text)


# --- Requirements ----------------------------------------------------------------------

def test_requirements_are_the_postings_own_words_in_its_order():
    model = Model([number("fluent"), number("SQL")], [number("degree")])
    found = fit.read_requirements(POSTING, model)
    assert [r.words for r in found if "Oslo" not in r.words and r.words != "Curiosity"] == [
        "Experience writing SQL queries", "You are fluent in R", "have experience with Tableau",
        "A degree in physics", "at least 2 years of lab work"]
    assert [r.words for r in found if r.nice_to_have] == [
        "A degree in physics", "at least 2 years of lab work"]
    assert all(r.words in fit.flat(POSTING) for r in found)


def test_a_line_that_does_not_exist_or_is_a_heading_is_dropped():
    posting = "Requirements:\nCuriosity\nNice to have\nWe make shelves."
    assert [r.words for r in fit.read_requirements(posting, Model([99, -1, 1, 2, 3]))] == ["Curiosity"]


def test_a_tool_the_line_does_not_name_is_dropped():
    model = Model([number("SQL")], kinds=[
        {"line": 1, "kind": "ability", "tools": ["Kafka", "SQL", "queries"]}])
    assert fit.read_requirements(POSTING, model)[0].tools == ("SQL",)


def test_a_list_is_taken_whole_when_most_of_it_is_picked():
    posting = "- Python\n- Go\n- Curiosity\n\nTeam\n- Plan work\n- Lead calls\n- Write notes"
    found = fit.read_requirements(posting, Model([1, 2, 5]))
    assert [r.words for r in found] == ["Python", "Go", "Curiosity", "Plan work"]


def test_the_place_of_work_is_found_without_the_model():
    posting = ("Curiosity\nThis role is based in Oslo.\nWe sell shelves based in part on wood.\n"
               "Three days per week in the office.\nAvailable Locations: Bergen")
    assert [r.words for r in fit.read_requirements(posting, Model([1]))] == [
        "Curiosity", "This role is based in Oslo.", "Three days per week in the office.",
        "Available Locations: Bergen"]


def test_a_posting_without_requirements_asks_nothing_more():
    model = Model()
    assert fit.read_requirements("We make shelves.", model) == []
    assert len(model.prompts) == 1


def test_a_line_that_ends_in_a_colon_keeps_the_lists_below_it():
    posting = "Work in one or more of the following areas:\nFront End: React\nBack-End: Go\nCuriosity"
    assert [line.text for line in fit.posting_lines(posting)] == [
        "Work in one or more of the following areas: Front End: React Back-End: Go", "Curiosity"]


@pytest.mark.parametrize("answer", ["", "[]", "{}", '{"required": ', "null"])
def test_an_answer_that_is_not_the_asked_json_is_an_error(answer):
    model = Model()
    model.answer = lambda prompt, schema: answer
    with pytest.raises(RuntimeError, match="Invalid fit JSON"):
        fit.read_requirements(POSTING, model)


# --- Results ---------------------------------------------------------------------------

def test_the_sources_are_the_lines_without_name_and_headings():
    texts = [found.shown_text for found in LINES]
    assert not any("robin@" in text or text in ("SKILLS", "Robin Vale") for text in texts)
    assert "Coursework: cleaned survey data in R. (Skills: R, pandas)" in texts


def test_a_shown_requirement_cites_the_source_line_itself():
    model = Model(result={"lines": [1, 1, 99], "result": SHOWN})
    lines = [line("SQL queries")]
    found = fit.match(Requirement("Experience writing SQL queries"), lines, model)
    assert (found["result"], [x["text"] for x in found["lines"]]) == (
        SHOWN, ["Wrote SQL queries to check inventory records."])


def test_a_requirement_without_an_existing_line_is_not_shown():
    model = Model(result={"lines": [99], "result": SHOWN})
    found = fit.match(Requirement("Experience writing SQL queries"), LINES, model)
    assert (found["result"], found["lines"]) == (NOT_SHOWN, [])


@pytest.mark.parametrize("sure, result", [(0.05, RELATED), (0.06, SHOWN)])
def test_shown_needs_a_second_look_at_the_cited_lines_alone(sure, result):
    model = Model(result={"lines": [1], "result": SHOWN}, sure=sure)
    lines = [line("SQL queries"), line("printer")]
    assert fit.match(Requirement("Writes SQL"), lines, model)["result"] == result
    assert "printer" in model.prompts[0] and "printer" not in model.prompts[1]


def test_praise_and_added_traits_need_no_proof():
    assert fit.without_praise("Excellent communication skills, with a passion for retail") == (
        "communication skills")
    assert fit.without_praise("Work with a team in goods transport") == "Work with a team in goods transport"


@pytest.mark.parametrize("words, result", [
    ("Excellent communication and interpersonal skills, with a passion for retail", SHOWN),
    ("Great oral and written communication skills", SHOWN),
    ("Communication skills with executives", RELATED),
    ("Strong organisational skills", RELATED)])
def test_communication_alone_needs_no_second_look(words, result):
    model = Model(result={"lines": [1], "result": SHOWN}, sure=0.0)
    assert fit.match(Requirement(words), [line("printer")], model)["result"] == result


def test_an_attitude_is_for_the_user_to_check_without_asking():
    model = Model()
    assert fit.match(Requirement("Curiosity", attitude=True), LINES, model)["result"] == CHECK
    assert model.prompts == []


@pytest.mark.parametrize("words", [
    "3+ years of SQL", "3 - 6+ years of experience in sales", "Minimum of five years in support",
    "Eligible to work in the EU", "Willing and able to travel occasionally",
    "This role will be based in our Oslo office", "three days in the office", "Location: Oslo",
    "Work authorization is required", "Weekend shifts", "candidates who are based in Oslo"])
def test_what_no_line_settles_is_for_the_user_to_check(words):
    assert settle(words, "SQL queries") == CHECK


@pytest.mark.parametrize("words", [
    "Experience working in SQL", "Experience with location data", "A background in the travel industry",
    "Experience with evidence-based support"])
def test_a_similar_word_does_not_make_it_one_to_check(words):
    assert settle(words, "SQL queries") == SHOWN


def test_a_tool_no_cited_line_names_is_only_related():
    assert settle("Skilled in Tableau", "SQL queries", tools=("Tableau",)) == RELATED
    assert settle("Skilled in MySQL", "SQL queries") == RELATED
    assert settle("Skilled in SQL", "SQL queries", tools=("SQL",)) == SHOWN
    assert settle("Knowledge of R", "SQL queries") == RELATED
    assert settle("Knowledge of R", "survey data") == SHOWN


def test_one_of_the_alternatives_is_enough_but_joined_tools_all_count():
    assert settle("Skilled in SQL or Looker", "SQL queries", tools=("SQL", "Looker")) == SHOWN
    assert settle("Skilled in SQL and Looker", "SQL queries", tools=("SQL", "Looker")) == RELATED


def test_study_and_lists_of_skills_do_not_show_experience():
    assert settle("Experience with R", "survey data") == RELATED
    assert settle("You are proficient in R", "survey data") == RELATED
    assert settle("Experience with Tableau", "SQL, Tableau") == RELATED
    assert settle("Knowledge of Tableau", "SQL, Tableau") == SHOWN
    assert settle("Experience with SQL", "SQL, Tableau", "SQL queries") == SHOWN


def test_a_degree_is_shown_by_the_line_that_names_it():
    assert settle("A degree in physics", "BSc Physics") == SHOWN
    assert settle("BS or MS from a technical field", "BSc Physics") == SHOWN
    assert settle("A degree in physics", "SQL queries") == RELATED
    model = Model(result={"lines": [1], "result": SHOWN}, sure=0.0)
    assert fit.match(Requirement("B.S. or M.S in Physics"), [line("BSc Physics")], model)[
        "result"] == SHOWN


def test_the_app_never_raises_what_the_model_said():
    assert settle("Skilled in SQL", "SQL queries", proposed=RELATED) == RELATED
    assert settle("Skilled in SQL", "SQL queries", proposed=NOT_SHOWN) == NOT_SHOWN
