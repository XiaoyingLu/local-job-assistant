"""The kinds of claim that the first unseen test missed (issue #70), on made-up examples,
through the HTTP API with Ollama faked."""
import pytest
from tests.test_sentence_flags import api, flags  # noqa: F401 (api is a fixture)

RESUME = """Robin Vale
Shop Assistant

SUMMARY
Shop assistant with 6 years of experience in garden centre retail, after work in a bakery and a call centre.

EXPERIENCE
Shop Assistant, Fabrikam (2020 - Present)
- Ran two stock counts with handheld scanners.
- Log broken scanners in the repair sheet and send them to the supplier.
- Wrote 12 care leaflets about indoor plants.
- Debugged label printer faults until weekly reprints fell from 40 to 5.
- Cut waiting time at the till from 9 to 4 minutes by opening a second queue.
Phone Assistant, Litware (2017 - 2020)
- Took phone orders for 30 florists and told them about late vans.
SKILLS
Excel, Handheld scanners"""
TALK = {"category": "Talk", "company": "Fabrikam", "project": "Pond talk", "role": "Shop Assistant",
        "content": "Gave a talk about pond plants to local teachers, which led two schools to ask "
                   "about visits. An events manager planned the evening.",
        "skills": [], "verified": True}
POSTING = "Keep accurate stock records and serve customers."


@pytest.fixture
def shop(api):  # noqa: F811
    api.client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
    api.client.post("/experience", json=TALK)
    return api


def bullet_flags(shop, text):
    return flags(shop.sentence(text, description=POSTING))


def letter_flags(shop, *sentences):
    """The flags of the last sentence of a letter paragraph."""
    [paragraph] = shop.letter(" ".join(sentences))["paragraphs"]
    return flags(paragraph["sentences"][-1])


@pytest.mark.parametrize("phrase", ["skilled in", "good at", "highly effective at", "well versed in",
                                    "strong at"])
def test_a_general_claim_of_skill_is_flagged(shop, phrase):
    [(word, flag)] = letter_flags(shop, f"I am {phrase} running stock counts with handheld scanners.").items()
    assert word in phrase and flag == ("inflating_word", False)


def test_a_claim_of_skill_that_a_source_makes_is_not_flagged(shop):
    shop.client.post("/resume/upload", files={"file": ("r.txt", RESUME.replace(
        "Ran two", "Good at running").encode(), "text/plain")})
    assert letter_flags(shop, "I am good at running stock counts with handheld scanners.") == {}


def test_doing_the_work_is_not_a_claim_of_skill(shop):
    assert letter_flags(shop, "I ran two stock counts with handheld scanners.") == {}
    assert letter_flags(shop, "I ran two effective in-store stock counts.") == {}


@pytest.mark.parametrize("text, word", [
    # The source says two schools asked, not that any came.
    ("Gave a talk about pond plants to local teachers, which increased school visits.", "increased"),
    ("Gave a talk about pond plants to local teachers, increasing school visits.", "increasing"),
    ("Gave a talk about pond plants to local teachers, resulting in school visits.", "resulting in"),
    ("Gave a talk about pond plants to local teachers, which led to school visits.", "led to"),
    # The source states no result at all.
    ("Ran two stock counts with handheld scanners, leading to 12 leaflets.", "leading to"),
])
def test_a_result_that_the_source_does_not_state_is_flagged(shop, text, word):
    assert bullet_flags(shop, text)[word] == ("added_outcome", False)
    assert letter_flags(shop, f"I {text[0].lower()}{text[1:]}")[word] == ("added_outcome", False)


@pytest.mark.parametrize("text", [
    "Gave a talk about pond plants to local teachers, which led two schools to ask about visits.",
    "Gave a talk about pond plants to local teachers, resulting in two schools asking about visits.",
    "Gave a talk about pond plants to local teachers, resulting in requests about visits from two schools.",
    "Gave a talk about pond plants to local teachers, leading to questions about visits from two schools.",
    # The same result with another verb, or another order.
    "Debugged label printer faults, reducing weekly reprints from 40 to 5.",
    "Debugged label printer faults, which cut weekly reprints from 40 to 5.",
    "Reduced waiting time at the till from 9 to 4 minutes by opening a second queue.",
    "Opened a second queue at the till, reducing waiting time from 9 to 4 minutes.",
    "Opened a second queue at the till, resulting in 4 minutes of waiting time.",
])
def test_a_result_that_the_source_states_is_not_flagged(shop, text):
    found = {**bullet_flags(shop, text), **letter_flags(shop, f"I {text[0].lower()}{text[1:]}")}
    assert "added_outcome" not in {kind for kind, _ in found.values()}


@pytest.mark.parametrize("text, word", [
    ("I ran two stock counts with handheld scanners, which cut waiting time at the till from 9 "
     "to 4 minutes.", "cut"),
    ("I cut waiting time at the till from 9 to 4 minutes by logging broken scanners in the "
     "repair sheet.", "logging"),
    ("I cut waiting time at the till from 9 to 4 minutes through logging broken scanners in the "
     "repair sheet.", "logging"),
    ("I logged broken scanners in the repair sheet, thereby cutting waiting time at the till from "
     "9 to 4 minutes.", "cutting"),
    ("I wrote 12 care leaflets on the broken scanners I logged in the repair sheet.", "logged"),
])
def test_two_facts_joined_as_if_they_were_one_are_flagged(shop, text, word):
    assert letter_flags(shop, text)[word] == ("other_source", False)


def test_two_facts_side_by_side_are_not_flagged(shop):
    assert letter_flags(
        shop, "I ran two stock counts with handheld scanners, and I logged broken scanners in "
        "the repair sheet.") == {}


def test_a_method_belongs_to_its_own_clause(shop):
    assert letter_flags(
        shop, "I ran two stock counts with handheld scanners, and I also cut waiting time at the "
        "till from 9 to 4 minutes by opening a second queue.") == {}


def test_a_record_and_a_resume_line_about_the_same_work_can_be_joined(shop):
    shop.client.post("/experience", json={
        **TALK, "project": "Second queue", "content": "Opened a second queue on Saturdays after "
        "counting waiting time at the till for a week."})
    assert letter_flags(shop, "I cut waiting time at the till from 9 to 4 minutes by opening a "
                        "second queue on Saturdays after counting for a week.") == {}


@pytest.mark.parametrize("text, word", [
    # Finishing work that the source only logs or passes on.
    ("Fixed broken scanners and sent them to the supplier.", "fixed"),
    ("Logged broken scanners in the repair sheet and repaired them.", "repaired"),
    # Someone else did this part.
    ("Planned a talk about pond plants to local teachers.", "planned"),
])
def test_a_verb_for_more_than_the_user_did_is_flagged(shop, text, word):
    assert bullet_flags(shop, text)[word] == ("scope_verb", False)
    assert letter_flags(shop, f"I {text[0].lower()}{text[1:]}")[word] == ("scope_verb", False)


def test_a_verb_of_someone_else_may_be_restated_as_theirs(shop):
    assert letter_flags(shop, "I gave a talk about pond plants to local teachers, and an events "
                        "manager planned the evening.") == {}


def test_a_verb_that_the_source_uses_for_the_user_is_not_flagged(shop):
    shop.client.post("/resume/upload", files={"file": ("r.txt", RESUME.replace(
        "Log broken", "Fix broken").encode(), "text/plain")})
    assert bullet_flags(shop, "Resolved broken scanners in the repair sheet.") == {}


@pytest.mark.parametrize("text", [
    "Shop assistant with 6 years of experience in garden centre retail, phone orders and stock counts.",
    "Shop assistant with six years of experience in garden centre retail, a bakery and a call centre.",
])
def test_years_spread_over_more_kinds_of_work_are_flagged(shop, text):
    draft = shop.resume_draft("Ran two stock counts.", summary=text, description=POSTING)
    [found] = [f for f in draft["summary_sentences"][0]["flags"] if f["kind"] == "widened_years"]
    assert found["word"].endswith("years") and not found["confirmable"]
    assert draft["summary_validation"]["needs_review"] is True


@pytest.mark.parametrize("text", [
    "Shop assistant with 6 years of experience in garden centre retail, after work in a bakery and a call centre.",
    "Shop assistant with 6 years of garden centre retail experience.",
    "Shop assistant with 6 years of experience.",
    "Shop assistant with 6 years of experience in garden centre retail, previously in a bakery.",
    "Shop assistant with 6 years of experience at Fabrikam in garden centre retail.",
    "Shop assistant with 6 years of experience in garden centre retail where I ran two stock counts.",
    "Shop assistant with 6 years of experience in garden centre retail, complemented by work in a bakery.",
    "Shop assistant with six years of experience in garden centre retail, with Excel in the skills list.",
])
def test_years_as_the_source_gives_them_are_not_flagged(shop, text):
    draft = shop.resume_draft("Ran two stock counts.", summary=text, description=POSTING)
    assert "widened_years" not in {f["kind"] for f in draft["summary_sentences"][0]["flags"]}


@pytest.mark.parametrize("text", [
    "Ran two stock counts with handheld scanners at Litware.",
    "At Litware, ran two stock counts with handheld scanners.",
])
def test_a_bullet_that_places_work_at_the_wrong_employer_is_flagged(shop, text):
    assert bullet_flags(shop, text)["Litware"] == ("wrong_employer", False)
    assert "Fabrikam" not in bullet_flags(shop, text.replace("Litware", "Fabrikam"))


@pytest.mark.parametrize("text", [
    "Took phone orders for 30 florists and communicated about late vans.",
    "Took phone orders for 30 florists, telling them about late vans.",
])
def test_a_plain_rewording_of_telling_or_asking_is_not_flagged(shop, text):
    description = POSTING + " Communicate and answer requests, telling others."
    assert flags(shop.sentence(text, description=description)) == {}
    # With no such source, the words still count.
    assert flags(shop.sentence("Communicated stock counts with handheld scanners.",
                               description=description))


@pytest.mark.parametrize("kind", ["software_engineer", "other"])
def test_other_jobs_do_not_get_these_rules(shop, kind):
    draft = shop.resume_draft(
        "Fixed broken scanners and sent them to the supplier.",
        "Gave a talk about pond plants to local teachers, which increased school visits.",
        kind=kind, description=POSTING)
    assert not any(b["validation"]["needs_review"] for b in draft["suggested_bullets"])


# --- The same result or years in other words ------------------------------------------------

def test_a_result_that_a_source_states_about_the_same_thing_is_not_flagged(shop):
    shop.client.post("/resume/upload", files={"file": ("r.txt", RESUME.replace(
        "- Ran two", "- Improved till response times.\n- Ran two").encode(), "text/plain")})
    text = "Shop assistant with experience improving till performance, running two stock counts with scanners."
    assert "improving" not in bullet_flags(shop, text)
    assert "improving" in bullet_flags(
        shop, "Ran two stock counts with handheld scanners, improving leaflet sales.")


def test_finishing_work_that_the_source_finishes_in_passing_is_not_flagged(shop):
    shop.client.post("/resume/upload", files={"file": ("r.txt", RESUME.replace(
        "handheld scanners.\n", "handheld scanners, eliminating shelf gaps.\n", 1).encode(), "text/plain")})
    assert "eliminated" not in bullet_flags(
        shop, "Ran two stock counts with handheld scanners and eliminated shelf gaps.")
    assert "eliminated" in bullet_flags(
        shop, "Eliminated broken scanners in the repair sheet of the supplier.")


def test_years_end_where_a_new_statement_starts(shop):
    assert letter_flags(shop, "I have 6 years of experience in garden centre retail, and I am "
                              "now focused on indoor plants.") == {}
    assert "6 years" in letter_flags(
        shop, "I have 6 years of experience in garden centre retail and indoor plants.")


def test_every_thing_that_a_result_is_claimed_for_needs_a_source(shop):
    shop.client.post("/resume/upload", files={"file": ("r.txt", RESUME.replace(
        "- Ran two", "- Improved till response times.\n- Ran two").encode(), "text/plain")})
    assert "improving" in bullet_flags(
        shop, "Shop assistant with experience improving till performance and punctuality, "
              "running two stock counts with scanners.")
