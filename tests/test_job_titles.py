"""Job titles outside software, and what the checks and letters do with them."""
import pytest

from backend.app.short_letters import title_and_years
from backend.app.source_facts import source_facts
from tests.test_sentence_flags import api  # noqa: F401

RESUME = """Ann Example

SUMMARY
{first} with 6 years of experience in a clinic and a hotel.

EXPERIENCE
{first}, Fennimore Clinic (2021 - Present)
- Cut missed appointments from 14 to 8 a week by sending reminder texts the day before.
{second}, Hotel Lindqvist (2018 - 2021)
- Trained two new colleagues on the booking system.
"""
TITLES = ["Receptionist", "Accountant", "Registered Nurse", "Certified Accountant", "Head Chef",
          "Social Worker", "Physiotherapist", "Warehouse Operative", "Head of Marketing",
          "Bookkeeper", "Team Leader", "Librarian", "Lead Engineer", "Lead Buyer"]
CUT = "I cut missed appointments from 14 to 8 a week by sending reminder texts the day before."


def jobs(resume):
    return {(f.title, f.employer) for f in source_facts(resume, [])
            if f.section == "EXPERIENCE" and not f.is_header}


def flagged(api, resume, sentence):
    api.client.post("/resume/upload", files={"file": ("r.txt", resume.encode(), "text/plain")})
    checked = api.letter(sentence, kind="other")
    return [(flag["kind"], flag["word"]) for paragraph in checked["paragraphs"]
            for found in paragraph["sentences"] for flag in found["flags"]]


@pytest.mark.parametrize("title", TITLES)
def test_the_title_and_the_employer_are_told_apart(title):
    assert jobs(RESUME.format(first=title, second="Barista")) == {
        (title, "Fennimore Clinic"), ("Barista", "Hotel Lindqvist")}


def test_the_employer_may_come_first():
    resume = RESUME.replace("{first}, Fennimore Clinic", "Fennimore Clinic, {first}")
    assert ("Nurse", "Fennimore Clinic") in jobs(resume.format(first="Nurse", second="Barista"))


@pytest.mark.parametrize("line, employer", [
    ("Engineer, Baker Hughes", "Baker Hughes"), ("Machinist, Baker Hughes", "Baker Hughes"),
    # A title is clear here, so the other part is the employer whatever it is called.
    ("Travel Consultant, Thomas Cook", "Thomas Cook"),
    # Nothing tells which is which: no name is better than a wrong one.
    ("Cashier, Thomas Cook", ""), ("Zookeeping, Hotel Lindqvist", "")])
def test_an_employer_that_sounds_like_a_title(line, employer):
    resume = f"Ann Example\n\nEXPERIENCE\n{line} (2020 - 2021)\n- Sorted the post for the office."
    assert {found for _, found in jobs(resume)} == {employer}


def test_a_line_of_work_is_no_heading():
    resume = ("Ann Example\n\nEXPERIENCE\nNurse, Fennimore Clinic (2020 - 2021)\n"
              "Registered 40 new patients for the head nurse\n")
    assert [f.text for f in source_facts(resume, []) if f.employer and not f.is_header] == [
        "Registered 40 new patients for the head nurse"]


def test_work_placed_at_the_wrong_employer_is_flagged(api):
    resume = RESUME.format(first="Receptionist", second="Barista")
    assert flagged(api, resume, f"At Hotel Lindqvist, {CUT}") == [
        ("wrong_employer", "Hotel Lindqvist")]
    assert flagged(api, resume, f"At Fennimore Clinic, as a Receptionist, {CUT}") == []


@pytest.mark.parametrize("title, start", [
    ("Receptionist", "I am a receptionist"), ("Registered nurse", "I am a registered nurse"),
    ("Accountant", "I am an accountant")])
def test_the_letter_opens_with_the_title_and_years(title, start):
    assert title_and_years(RESUME.format(first=title, second="Barista")).lower() == (
        f"{start} with 6 years of experience in a clinic and a hotel.".lower())


@pytest.mark.parametrize("lead", ["", "At Hotel Lindqvist, ",
                                  "At Hotel Lindqvist, as a Front Desk Assistant, "])
def test_a_verb_of_the_source_is_not_flagged_after_naming_the_job(api, lead):
    resume = RESUME.format(first="Office Manager", second="Front Desk Assistant")
    assert flagged(api, resume, f"{lead}I trained two new colleagues on the booking system.") == []
    # The source does not say this one.
    assert ("scope_verb", "supervised") in flagged(
        api, resume, f"{lead}I supervised two new colleagues on the booking system.")


def section_of(*headings, name="EXPERIENCE"):
    return f"Ann Example\n\n{name}\n" + "\n".join(
        f"{heading}\n- Sorted the post for office {i}." for i, heading in enumerate(headings))


@pytest.mark.parametrize("clear, unknown", [
    ("Office Manager, Fennimore Clinic (2021 - Present)", "Bailiff, Hotel Lindqvist (2018 - 2021)"),
    ("Fennimore Clinic | Office Manager | 2021", "Hotel Lindqvist | Bailiff | 2018"),
    ("Fennimore Clinic, 2021\nOffice Manager", "Hotel Lindqvist, 2018\nBailiff"),
    ("Office Manager, Fennimore Clinic, Leeds (2021)", "Bailiff, Hotel Lindqvist, York (2018)")])
@pytest.mark.parametrize("swap", [False, True])
def test_an_unknown_title_stands_where_the_section_has_its_titles(clear, unknown, swap):
    headings = (unknown, clear) if swap else (clear, unknown)
    assert jobs(section_of(*headings)) == {
        ("Office Manager", "Fennimore Clinic"), ("Bailiff", "Hotel Lindqvist")}


@pytest.mark.parametrize("headings", [
    ["Bailiff, Hotel Lindqvist (2018)"],  # nothing to compare with
    ["Bailiff, Hotel Lindqvist (2018)", "Office Manager, Oak, Leeds (2020)"],  # another form
    # The section has no one order.
    ["Bailiff, Hotel Lindqvist (2018)", "Office Manager, Oak (2020)", "Elm, Shop Assistant (2021)"]])
def test_an_unknown_title_is_left_open_when_the_section_does_not_tell(headings):
    assert ("", "") in jobs(section_of(*headings))


def test_another_section_does_not_tell():
    resume = section_of("Office Manager, Oak (2020)") + "\n\nOPEN SOURCE\nChat Tool, Node (2021)\n- Sorted it."
    assert [f.employer for f in source_facts(resume, []) if f.text.startswith("Sorted it")] == [""]
