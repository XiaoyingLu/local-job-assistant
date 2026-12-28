"""What a posting asks for and which source lines may help, with the model faked."""
import json

import pytest

from backend.app import fit
from backend.app.fit import Requirement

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


class Model:
    """Answers the questions, and keeps the prompts."""

    def __init__(self, required=(), nice=(), lines=()):
        self.answers = {"required": {"required": list(required), "nice_to_have": list(nice)},
                        "lines": {"lines": list(lines)}}
        self.prompts = []

    def answer(self, prompt, schema):
        self.prompts.append(prompt)
        return json.dumps(self.answers[next(key for key in schema["required"] if key in self.answers)])


def number(text):
    return next(n for n, found in enumerate(fit.posting_lines(POSTING), 1) if text in found.text)


# --- Requirements ----------------------------------------------------------------------

def test_requirements_are_the_postings_own_words_in_its_order():
    model = Model([number("fluent"), number("SQL")], [number("degree")])
    found = fit.read_requirements(POSTING, model)
    assert [r.words for r in found if "Oslo" not in r.words] == [
        "Experience writing SQL queries", "You are fluent in R", "have experience with Tableau",
        "Curiosity", "A degree in physics", "at least 2 years of lab work"]
    assert [r.words for r in found if r.nice_to_have] == [
        "A degree in physics", "at least 2 years of lab work"]
    assert all(r.words in fit.flat(POSTING) for r in found)


def test_a_line_that_does_not_exist_or_is_a_heading_is_dropped():
    posting = "Requirements:\nCuriosity\nNice to have\nWe make shelves."
    assert [r.words for r in fit.read_requirements(posting, Model([99, -1, 1, 2, 3]))] == ["Curiosity"]


def test_one_extra_in_a_list_does_not_make_the_whole_list_extra():
    posting = "Qualifications\n- Knows SQL\n- Fluent in Dutch\n- Tableau is a plus"
    [sql, extra] = [2, 4]
    assert [r.nice_to_have for r in fit.read_requirements(posting, Model([sql], [extra]))] == [
        False, False, True]
    assert [r.nice_to_have for r in fit.read_requirements(posting, Model([], [extra]))] == [True] * 3


def test_a_list_under_a_heading_for_requirements_is_taken_whole():
    posting = "Qualifications\n- Python\n- Go\n\nBonus points:\n- Rust\n\nBenefits\n- Lunch"
    assert fit.read_requirements(posting, Model()) == [
        Requirement("Python"), Requirement("Go"), Requirement("Rust", nice_to_have=True)]


def test_the_same_words_are_listed_once():
    posting = "Knows SQL\nWe make shelves.\nKnows SQL"
    assert [r.words for r in fit.read_requirements(posting, Model([1, 3]))] == ["Knows SQL"]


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


# --- Lines that may help ---------------------------------------------------------------

def test_the_sources_are_the_lines_without_name_and_headings():
    texts = [found.shown_text for found in LINES]
    assert not any("robin@" in text or text in ("SKILLS", "Robin Vale") for text in texts)
    assert "Coursework: cleaned survey data in R. (Skills: R, pandas)" in texts


def test_only_existing_lines_are_suggested_each_once():
    lines = [line("SQL queries"), line("printer")]
    model = Model(lines=[2, 2, 99, 0, 1])
    assert fit.lines_for(Requirement("Writes SQL"), lines, model) == [lines[1], lines[0]]


@pytest.mark.parametrize("words", [
    "3+ years of SQL", "3 - 6+ years of experience in sales", "Minimum of five years in support",
    "Eligible to work in the EU", "Willing and able to travel occasionally",
    "This role will be based in our Oslo office", "three days in the office", "Location: Oslo",
    "Work authorization is required", "Weekend shifts", "candidates who are based in Oslo"])
def test_no_line_is_suggested_for_what_no_line_settles(words):
    model = Model(lines=[1])
    assert fit.lines_for(Requirement(words), LINES, model) == [] == model.prompts


@pytest.mark.parametrize("words", [
    "Experience working in SQL", "Experience with location data", "A background in the travel industry",
    "Experience with evidence-based support"])
def test_a_similar_word_does_not_hide_the_lines(words):
    assert fit.lines_for(Requirement(words), LINES, Model(lines=[1])) == [LINES[0]]


def test_a_checklist_has_the_words_and_lines_but_no_result():
    n = LINES.index(line("survey data")) + 1
    made = fit.make_checklist("Requirements\n- Fluent in R", RESUME, [RECORD], Model(lines=[n]))
    assert made["requirements"] == [{"words": "Fluent in R", "nice_to_have": False, "lines": [{
        "type": "evidence", "record_id": 7, "text": "Coursework: cleaned survey data in R.",
        "employer": "Evening College", "label": "coursework"}]}]


def test_without_sources_the_requirements_are_still_listed():
    model = Model(lines=[1])
    made = fit.make_checklist("Requirements\n- Fluent in R", "", [], model)
    assert (made["requirements"][0]["lines"], len(model.prompts)) == ([], 1)
