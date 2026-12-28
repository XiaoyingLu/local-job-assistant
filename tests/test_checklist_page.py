"""The checklist in the job description tab, with the real backend and a faked Ollama."""
import json
import pytest
from backend.app import fit, saved_work
from tests.test_saved_work_page import (  # noqa: F401
    SQL, SUMMARY, choose, has_button, open_page, press, shown, world,
)

ASKED = ("Nice to have\n- Knows *Tableau* & $dbt$\n"
         "Requirements\n- Writes SQL queries\n- 3 years of office work")
SQL_WORDS, YEARS, TABLEAU = "Writes SQL queries", "3 years of office work", "Knows *Tableau* & $dbt$"
RESUME = ("Robin Vale\nEXPERIENCE\nData Analyst, Contoso (2020 - Present)\n"
          f"- {SQL}\nVOLUNTEERING\nHelper, Food Bank (2019 - 2020)\n- Counted *stock* on Sundays.")


@pytest.fixture
def listed(world):  # noqa: F811
    """A job whose checklist suggests the two lines about work, one of them volunteering."""
    world.fakes.upload(RESUME)
    return analyzed(world)


def analyzed(world, description=ASKED):  # noqa: F811
    job_id = world.fakes.job(description=description)
    world.model_answers({"role_summary": SUMMARY})
    world.monkeypatch.setattr(fit.MODEL, "answer", lambda prompt, schema: json.dumps(
        {"required": [], "nice_to_have": [], "lines": [2, 4]}))
    world.job_id = job_id
    press(open_page(job_id), "Analyze requirements")
    return world


def controls(page):
    """The answers by requirement, in the order of the page."""
    prefix = "mark_"
    return {c.key.split("_", 2)[2]: c for c in page.segmented_control if c.key.startswith(prefix)}


def mark(page, words, answer):
    controls(page)[words].set_value(answer).run()
    assert not page.exception
    return page


def marks(page):
    return {words: control.value for words, control in controls(page).items()}


def counts(page):
    [line] = [text for text in shown(page.markdown) if text.startswith("Your marks: ")]
    return line.removeprefix("Your marks: ")


def test_requirements_are_listed_unmarked_with_nice_to_haves_last(listed):
    page = open_page(listed.job_id)
    assert marks(page) == {SQL_WORDS: None, YEARS: None, TABLEAU: None}
    assert list(marks(page)) == [SQL_WORDS, YEARS, TABLEAU]
    assert counts(page) == "0 yes, 0 partly, 0 no, 3 open"
    texts = shown(page.markdown)
    assert texts.index(f"**{SQL_WORDS}**") < texts.index("**Nice to have**")


def test_the_page_states_its_limits(listed):
    [limits] = [text for text in shown(open_page(listed.job_id).caption) if "Only you can say" in text]
    assert "some will not fit" in limits and "can be missing" in limits


def test_lines_are_shown_with_their_origin_and_none_is_not_called_a_gap(listed):
    page = open_page(listed.job_id)
    lines = "\n".join(shown(page.markdown))
    assert r"Wrote SQL queries to check inventory records\. :gray[(Contoso)]" in lines
    assert "volunteering" in lines
    assert shown(page.caption).count("No line suggested") == 1  # for the years


def test_text_of_the_posting_and_sources_is_not_read_as_markdown(listed):
    texts = "\n".join(shown(open_page(listed.job_id).markdown))
    assert r"**Knows \*Tableau\* \& \$dbt\$**" in texts
    assert r"Counted \*stock\* on Sundays" in texts


def test_marks_are_counted_and_there_after_a_restart(listed):
    page = mark(open_page(listed.job_id), SQL_WORDS, "yes")
    mark(page, TABLEAU, "partly")
    assert counts(page) == "1 yes, 1 partly, 0 no, 1 open"
    page = open_page(listed.job_id)
    assert marks(page) == {SQL_WORDS: "yes", YEARS: None, TABLEAU: "partly"}
    mark(page, SQL_WORDS, None)
    assert marks(open_page(listed.job_id))[SQL_WORDS] is None


def test_marks_stay_with_their_job_and_after_a_new_analysis(listed):
    first = listed.job_id
    second = analyzed(listed).job_id
    page = mark(open_page(first), SQL_WORDS, "no")
    assert marks(choose(page, second))[SQL_WORDS] is None
    assert marks(press(choose(page, first), "Analyze requirements"))[SQL_WORDS] == "no"


def test_a_mark_that_could_not_be_saved_is_not_shown_as_saved(listed):
    page = open_page(listed.job_id)
    listed.unreachable = ("PUT",)
    mark(page, SQL_WORDS, "yes")
    assert marks(page)[SQL_WORDS] is None
    assert "Your mark for “Writes SQL queries” was not saved" in " ".join(shown(page.error))
    listed.unreachable = ()
    assert not mark(page, SQL_WORDS, "yes").error
    assert marks(page)[SQL_WORDS] == "yes"


def test_the_page_says_when_the_sources_have_changed(listed):
    assert not any("have changed" in text for text in shown(open_page(listed.job_id).warning))
    listed.fakes.upload("Robin Vale\nEXPERIENCE\nData Analyst, Contoso (2020 - Present)\n- Baked bread.")
    page = open_page(listed.job_id)
    assert any("have changed" in text for text in shown(page.warning))
    assert SQL_WORDS in marks(page) and "Wrote SQL" not in "\n".join(shown(page.markdown))


def test_an_older_analysis_opens_and_says_to_analyze_again(world):  # noqa: F811
    job_id = world.job()
    saved_work.keep_new(job_id, saved_work.ANALYSIS, {
        "role_summary": SUMMARY, "keywords": ["SQL"],
        "requirements": [{"requirement": "Old one", "importance": "must-have", "keywords": []}]})
    page = open_page(job_id)
    assert SUMMARY in shown(page.markdown)
    assert any("Analyze requirements" in text for text in shown(page.info))
    assert "Old one" not in "\n".join(shown(page.markdown)) and not controls(page)
    assert has_button(page, "Analyze requirements")


def test_a_posting_without_requirements_says_so(world):  # noqa: F811
    page = open_page(analyzed(world, "We sell bicycles in many towns and like our work very much.").job_id)
    assert any("no requirements" in text for text in shown(page.info)) and not controls(page)


def test_deleting_a_job_says_that_the_marks_go_too(listed):
    page = open_page(listed.job_id)
    assert "your marks" not in " ".join(shown(press(page, "Delete selected job").warning))
    press(page, "Keep this job")
    mark(page, SQL_WORDS, "yes")
    assert "your marks" in " ".join(shown(press(page, "Delete selected job").warning))
