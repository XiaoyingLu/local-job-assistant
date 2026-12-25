"""The resume lines a draft leaves out, and adding one, through the HTTP API with Ollama faked."""
import io
import pytest
from docx import Document
from tests.test_confirmations import upload
from tests.test_sentence_flags import SENTENCE_KINDS, api  # noqa: F401

QUERIES = "Wrote SQL queries to check inventory records after each nightly import."
DOCKER = "Assisted with the migration of billing services to Docker."
INVOICES = "Reduced invoice page load time from 6 seconds to 2 seconds by caching responses."
TICKETS = "Answered printer tickets from 30 branch offices."


def left_out(draft):
    return [line["text"] for line in draft["left_out"]]


def add_line(api, draft, line, status=200, kind="data_analyst"):
    source = {key: line[key] for key in ("record_id", "text", "employer")}
    response = api.client.post(f"/jobs/{api.job(kind)}/revise", json={
        "draft": draft, "action": "add_line", "part": "bullet", "source": source})
    assert response.status_code == status, response.text
    return response.json()


def position(api, title, company, order=0):
    return api.client.post("/positions", json={
        "title": title, "company": company, "sort_order": order}).json()["id"]


# --- Which lines are left out ----------------------------------------------------------------

@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_a_draft_lists_the_resume_lines_it_does_not_use(api, kind):
    draft = api.resume_draft("Wrote SQL queries that check inventory records.", kind=kind)
    assert left_out(draft) == [DOCKER, INVOICES, TICKETS]
    assert [line["employer"] for line in draft["left_out"]] == ["Fabrikam", "Fabrikam", "Litware"]
    assert draft["validation_summary"]["sentences_needing_attention"] == 0


def test_a_line_that_the_summary_restates_is_not_left_out(api):
    draft = api.resume_draft(QUERIES, summary=TICKETS)
    assert left_out(draft) == [DOCKER, INVOICES]


def test_a_line_merged_into_a_sentence_about_another_is_not_left_out(api):
    draft = api.resume_draft(
        "Reduced invoice page load time from 6 seconds to 2 seconds by caching responses and "
        "assisted with the migration of billing services to Docker.")
    assert left_out(draft) == [QUERIES, TICKETS]


def test_headings_contact_lines_and_position_lines_are_never_left_out_lines(api):
    upload(api, """Robin Vale
robin@example.com
Halifax, Nova Scotia, Canada | 902 555 0100 | linkedin.com/in/robin-vale-example | Open to remote work in Canada and abroad
WORK EXPERIENCE
Senior Software Engineer, Platform Integrations Team, Fabrikam Software Inc., Halifax, Nova Scotia, Canada (January 2021 - Present)
- Wrote SQL queries to check inventory records.
Litware
Support Technician
Jan 2018 - Dec 2020
- Answered printer tickets from 30 branch offices.
SKILLS
Python, SQL, Docker""")
    draft = api.resume_draft("Built Tableau reports.")
    assert left_out(draft) == ["Wrote SQL queries to check inventory records.", TICKETS]


def test_a_long_line_with_a_date_range_and_no_title_word_is_a_position_line_too(api):
    head = ("Head of Customer Support Operations, Contoso Retail Group Europe, Middle East and "
            "Africa, London, United Kingdom, March 2019 – June 2022")
    upload(api, f"Robin Vale\nWORK EXPERIENCE\n{head}\n- {TICKETS}")
    assert left_out(api.resume_draft("Built Tableau reports.")) == [TICKETS]


@pytest.mark.parametrize("line", [
    "Technical lead for the 2020 warehouse migration of 12 sites to Azure cloud hosting.",
    "New analyst onboarding guide in 2021, used by 14 teams.",
    "Weekly reports for the finance director covering sales and stock since 2019.",
])
def test_a_line_of_work_that_names_a_title_and_a_year_is_listed(api, line):
    upload(api, f"Robin Vale\nSupport Technician, Litware (2018 - 2021)\n- {TICKETS}\n- {line}")
    assert left_out(api.resume_draft(TICKETS)) == [line]


def test_a_similar_line_about_other_work_is_still_listed(api):
    load, delete = ("Wrote Python scripts to load inventory records into Postgres.",
                    "Wrote Python scripts to delete inventory records from Postgres.")
    upload(api, f"Robin Vale\nSoftware Engineer, Fabrikam (2021 - Present)\n- {load}\n- {delete}")
    assert left_out(api.resume_draft(load)) == [delete]


def test_the_list_follows_an_edit(api):
    draft = api.resume_draft(QUERIES)
    edited = api.client.post(f"/jobs/{api.job()}/revise", json={
        "draft": draft, "action": "replace", "part": "bullet", "index": 0, "sentence": 0,
        "text": TICKETS}).json()["draft"]
    assert left_out(edited) == [QUERIES, DOCKER, INVOICES]


def test_software_engineering_drafts_have_no_such_list(api):
    assert "left_out" not in api.resume_draft(QUERIES, kind="software_engineer")


# --- Adding one ------------------------------------------------------------------------------

def test_an_added_line_becomes_a_checked_bullet_under_its_own_employer(api):
    fabrikam = position(api, "Software Engineer", "Fabrikam Inc.", 0)
    litware = position(api, "Support Technician", "Litware", 1)
    draft = api.resume_draft(QUERIES)
    result = add_line(api, draft, draft["left_out"][2])
    added = result["draft"]["suggested_bullets"][1]
    assert added["proposed_bullet"] == TICKETS
    assert added["suggested_position_id"] == litware
    assert [s["text"] for s in added["sentences"]] == [TICKETS]
    assert added["sentences"][0]["flags"] == [] and added["sentences"][0]["judge"] == "checking"
    assert result["selected"] == {"part": "bullet", "index": 1, "sentence": 0}
    assert left_out(result["draft"]) == [DOCKER, INVOICES]
    # The resume and the position may write the employer differently.
    again = add_line(api, result["draft"], result["draft"]["left_out"][0])
    assert again["draft"]["suggested_bullets"][2]["suggested_position_id"] == fabrikam


def test_a_line_goes_under_the_title_it_was_done_with(api):
    upload(api, """Robin Vale
Software Engineer, Fabrikam (2021 - Present)
- Wrote SQL queries to check inventory records.
Support Technician, Fabrikam (2018 - 2021)
- Answered printer tickets from 30 branch offices.""")
    position(api, "Software Engineer", "Fabrikam", 0)
    technician = position(api, "Support Technician", "Fabrikam", 1)
    draft = api.resume_draft("Wrote SQL queries to check inventory records.")
    added = add_line(api, draft, draft["left_out"][0])["draft"]["suggested_bullets"][1]
    assert added["suggested_position_id"] == technician


@pytest.mark.parametrize("header, positions, expected", [
    ("Analyst, Delta Dental (2018 - 2021)",
     [("Analyst", "Delta"), ("Analyst", "Delta Dental")], 1),
    ("Support Technician II, Fabrikam (2018 - 2021)",
     [("Senior Software Engineer", "Fabrikam"), ("Support Technician", "Fabrikam")], 1),
    ("Head of Support, Contoso (2018 - 2021)", [("Clerk", "Litware"), ("Head of Support", "Contoso")], 1),
    ("Tech: Python, Docker\nClerk, Litware (2018 - 2021)", [("Clerk", "Litware")], 0),
])
def test_the_saved_positions_decide_where_a_line_belongs(api, header, positions, expected):
    upload(api, f"Robin Vale\n{header}\n- {TICKETS}")
    ids = [position(api, *saved, order) for order, saved in enumerate(positions)]
    draft = api.resume_draft("Built Tableau reports.")
    added = add_line(api, draft, draft["left_out"][0])["draft"]["suggested_bullets"][1]
    assert added["suggested_position_id"] == ids[expected]


def test_an_added_line_of_an_unlisted_employer_has_no_position(api):
    position(api, "Software Engineer", "Fabrikam")
    draft = api.resume_draft(QUERIES)
    added = add_line(api, draft, draft["left_out"][2])["draft"]["suggested_bullets"][1]
    assert added["suggested_position_id"] is None


def test_added_coursework_says_so(api):
    upload(api, """Robin Vale
Software Engineer, Fabrikam (2021 - Present)
- Wrote SQL queries to check inventory records.
COURSEWORK
- Built a Tableau dashboard of tidal turbine output.""")
    draft = api.resume_draft("Wrote SQL queries to check inventory records.")
    result = add_line(api, draft, draft["left_out"][0])["draft"]
    [added] = result["suggested_bullets"][1:]
    assert added["proposed_bullet"] == (
        "As coursework, built a Tableau dashboard of tidal turbine output.")
    assert added["sentences"][0]["flags"] == [] and result["left_out"] == []


def test_a_short_line_leaves_the_list_once_it_is_added(api):
    upload(api, """Robin Vale
Support Technician, Litware (2018 - 2021)
- Trained new team members.
- Answered printer tickets from 30 branch offices.""")
    draft = api.resume_draft(TICKETS)
    assert left_out(draft) == ["Trained new team members."]
    assert add_line(api, draft, draft["left_out"][0])["draft"]["left_out"] == []


def test_a_line_that_changed_or_is_already_used_is_refused(api):
    draft = api.resume_draft(QUERIES)
    line = draft["left_out"][2]
    add_line(api, draft, {**line, "text": "Answered phones."}, status=409)
    added = add_line(api, draft, line)["draft"]
    add_line(api, added, line, status=409)


def test_software_engineering_drafts_take_no_lines(api):
    line = api.resume_draft(QUERIES)["left_out"][0]
    draft = api.resume_draft(QUERIES, kind="software_engineer")
    add_line(api, draft, line, status=400, kind="software_engineer")


def test_the_export_lists_every_position_whatever_was_left_out(api):
    position(api, "Software Engineer", "Fabrikam", 0)
    litware = position(api, "Support Technician", "Litware", 1)
    position(api, "Clerk", "Northwind", 2)
    response = api.client.post(f"/jobs/{api.job()}/export", json={
        "template": "classic", "bullets": [{"text": TICKETS, "position_id": litware}]})
    lines = [p.text for p in Document(io.BytesIO(response.content)).paragraphs]
    titles = ["Software Engineer, Fabrikam", "Support Technician, Litware", "Clerk, Northwind"]
    assert [line for line in lines if line in titles] == titles
    assert lines.index(TICKETS) == lines.index(titles[1]) + 1
