"""The headline for one job: the held title and approved focus terms, through the HTTP API with
Ollama faked."""
import io
import pytest
from docx import Document
from tests.test_confirmations import upload
from tests.test_sentence_flags import SENTENCE_KINDS, api  # noqa: F401

RESUME = """Robin Vale
Software Engineer, Fabrikam (2021 - Present)
- Built REST APIs for partner integrations in Python.
- Supported partner teams with written guides.
- Worked with data analysts on monthly reports.
Support Technician, Litware (2018 - 2021)
- Answered printer tickets from 30 branch offices.
COURSEWORK
- Built a Tableau dashboard of tidal turbine output.
INTERESTS
Chess and machine learning
SKILLS
Python, SQL, Docker, R"""
PROFILE = {"full_name": "Robin Vale", "headline": "Engineer who likes tidy systems",
           "email": "robin@example.com"}


@pytest.fixture
def app(api):  # noqa: F811
    upload(api, RESUME)
    api.client.put("/profile", json=PROFILE)
    for order, (title, company) in enumerate(
            [("Software Engineer", "Fabrikam"), ("Support Technician", "Litware")]):
        api.client.post("/positions", json={"title": title, "company": company, "sort_order": order})
    return api


def suggested(app, *keywords, kind="solutions_engineer"):
    app.model_writes({"summary": "", "suggested_bullets": [{"proposed_bullet": "Built REST APIs."}],
                      "keywords_to_consider": list(keywords), "gaps": []})
    draft = app.client.post(f"/jobs/{app.job(kind)}/tailor").json()
    return draft.get("focus_terms")


def approve(app, job_id, *terms, status=200):
    response = app.client.put(f"/jobs/{job_id}/headline", json={"terms": list(terms)})
    assert response.status_code == status, response.text
    return response.json()


def exported(app, job_id, **options):
    response = app.client.post(f"/jobs/{job_id}/export", json={"summary": "Text.", **options})
    assert response.status_code == 200, response.text
    return [p.text for p in Document(io.BytesIO(response.content)).paragraphs]


# --- Suggestions ------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", SENTENCE_KINDS)
def test_only_terms_that_one_source_supports_are_suggested(app, kind):
    assert suggested(app, "REST APIs", "Kubernetes", "partner integrations", "partner support",
                     "SQL", "printer integrations", "R", kind=kind) == [
        "REST APIs", "partner integrations", "partner support", "SQL", "R"]


@pytest.mark.parametrize("term", [
    "Data Analyst", "data analysts", "Solutions Engineer",  # reads as a title
    "partner management", "led integrations", "expert Python", "complex APIs",
    "5 years of Python", "machine learning",  # an interest, not work
    "technical discovery", "", "Python | SQL", "and",
])
def test_a_term_that_claims_more_than_the_sources_is_not_suggested(app, term):
    assert suggested(app, term) == []


@pytest.mark.parametrize("line, term", [
    ("Reduced hosting costs without using Kafka.", "Kafka"),
    ("Interested in learning Kubernetes and cloud security.", "Kubernetes"),
    ("Supported the data science team with SQL exports.", "data science"),
    ("Shadowed product discovery sessions.", "product discovery"),
    ("Attended a workshop on Terraform.", "Terraform"),
])
def test_a_term_that_a_source_names_but_does_not_claim_is_not_suggested(app, line, term):
    upload(app, RESUME.replace("- Supported partner teams with written guides.", f"- {line}"))
    assert suggested(app, term, "Python") == ["Python"]


def test_machine_learning_is_no_wish_to_learn(app):
    upload(app, RESUME.replace("written guides", "machine learning models"))
    assert suggested(app, "machine learning") == ["machine learning"]


def test_a_term_known_only_from_coursework_says_so(app):
    assert suggested(app, "Tableau", "Python") == ["Tableau (coursework)", "Python"]


def test_a_skill_of_a_verified_record_is_supported_and_of_another_is_not(app):
    record = {"category": "Demo", "company": "Fabrikam", "content": "Showed the returns screen.",
              "skills": ["Postman"], "verified": True}
    app.client.post("/experience", json=record)
    app.client.post("/experience", json={**record, "skills": ["Grafana"], "verified": False})
    assert suggested(app, "Postman", "Grafana") == ["Postman"]


def test_suggestions_are_few_and_not_repeated(app):
    assert suggested(app, "SQL", "sql", {"odd": 1}, None, "API", "APIs") == ["SQL", "API"]
    many = ["REST APIs", "partner integrations", "partner support", "SQL", "R", "Docker", "Python",
            "written guides", "monthly reports", "partner teams"]
    assert suggested(app, *many) == many[:8]


# --- Approval -----------------------------------------------------------------------------------

def test_the_headline_starts_from_the_held_title_and_none_is_approved(app):
    job_id = app.job("solutions_engineer")
    assert app.client.get(f"/jobs/{job_id}/headline").json() == {
        "title": "Software Engineer", "terms": [], "headline": None, "lapsed": False, "max_terms": 4,
        "profile_headline": PROFILE["headline"]}


def test_only_a_few_terms_can_be_approved(app):
    approve(app, app.job(), "SQL", "Python", "Docker", "R", "REST APIs", status=400)


def test_approved_terms_are_printed_in_the_export_of_that_job_only(app):
    job_id, other = app.job("solutions_engineer"), app.job("solutions_engineer")
    saved = approve(app, job_id, "REST APIs", "partner integrations", "partner support")
    headline = "Software Engineer | REST APIs, partner integrations and partner support"
    assert saved["headline"] == headline
    assert app.client.get(f"/jobs/{job_id}/headline").json() == saved
    lines = exported(app, job_id)
    assert lines[:2] == ["Robin Vale", headline] and PROFILE["headline"] not in lines
    assert exported(app, other)[1] == PROFILE["headline"]


def test_the_approved_headline_is_printed_without_contact_details_too(app):
    job_id = app.job()
    approve(app, job_id, "SQL")
    assert "Software Engineer | SQL" in exported(app, job_id, include_contact=False)


def test_approving_no_terms_brings_the_profile_headline_back(app):
    job_id = app.job()
    approve(app, job_id, "SQL", "Python")
    assert approve(app, job_id)["headline"] is None
    assert exported(app, job_id)[1] == PROFILE["headline"]


@pytest.mark.parametrize("term", ["Kubernetes", "Data Analyst", "Tableau", "SQL, Kubernetes"])
def test_an_unsupported_term_cannot_be_approved(app, term):
    job_id = app.job()
    assert term.split(",")[-1].strip() in approve(app, job_id, "SQL", term, status=400)["detail"]
    assert exported(app, job_id)[1] == PROFILE["headline"]


def test_a_coursework_term_is_approved_with_its_label(app):
    assert approve(app, app.job(), "Tableau (coursework)")["headline"] == (
        "Software Engineer | Tableau (coursework)")


def test_an_approval_lapses_when_the_sources_or_title_change(app):
    job_id = app.job()
    approve(app, job_id, "Docker")
    upload(app, RESUME.replace(", Docker", ""))
    now = app.client.get(f"/jobs/{job_id}/headline").json()
    assert (now["headline"], now["lapsed"]) == (None, True)
    assert exported(app, job_id)[1] == PROFILE["headline"]
    upload(app, RESUME)
    assert exported(app, job_id)[1] == "Software Engineer | Docker"
    position = app.client.get("/positions").json()[0]
    app.client.put(f"/positions/{position['id']}", json={**position, "title": "Developer"})
    assert exported(app, job_id)[1] == PROFILE["headline"]


def test_no_title_is_guessed_when_no_position_is_saved(api):  # noqa: F811
    upload(api, "Robin Vale\nOBJECTIVE\nSolutions Engineer role\nSKILLS\nPython, SQL")
    job_id = api.job()
    assert api.client.get(f"/jobs/{job_id}/headline").json()["title"] == ""
    approve(api, job_id, "SQL", status=400)


def test_other_kinds_of_role_have_no_focus(app):
    assert suggested(app, "SQL", kind="software_engineer") is None
    job_id = app.job("software_engineer")
    assert app.client.get(f"/jobs/{job_id}/headline").status_code == 400
    approve(app, job_id, "SQL", status=400)
    changed = app.job()
    approve(app, changed, "SQL")
    app.client.patch(f"/jobs/{changed}", json={"kind_of_role": "other"})
    assert exported(app, changed)[1] == PROFILE["headline"]


def test_a_deleted_job_takes_its_headline_along(app):
    job_id = app.job()
    approve(app, job_id, "SQL")
    assert app.client.delete(f"/jobs/{job_id}").status_code == 204
    assert app.client.get(f"/jobs/{job_id}/headline").status_code == 404
