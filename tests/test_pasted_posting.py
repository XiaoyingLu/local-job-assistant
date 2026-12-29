"""Filling in a job from pasted text, and LinkedIn links, which are never opened. Through the HTTP
API with the model faked. All postings are made up."""
import json

import pytest
from backend.app import config, pasted_posting
from tests.job_sites import FakeSites

TEXT = """Data Analyst
Example Harbour Ltd
Rotterdam, Zuid-Holland, Netherlands (Remote) · 2 weeks ago · 40 applicants
About the job
You will build database reports for the ferries.
- SQL
"""
FOUND = {"title": "Data Analyst", "company": "Example Harbour Ltd",
         "location": "Rotterdam, Zuid-Holland, Netherlands"}
VIEW = "https://www.linkedin.com/jobs/view/1234567890"


@pytest.fixture
def model(monkeypatch):
    """Call it with what the model answers; model.asked has the prompts and options."""
    def answers(output):
        def generate(prompt, **options):
            model.asked.append((prompt, options))
            if isinstance(output, Exception):
                raise output
            return output if isinstance(output, str) else json.dumps(output)
        monkeypatch.setattr(pasted_posting, "generate", generate)
    model = answers
    model.asked = []
    return model


def read(client, text=TEXT):
    return client.post("/jobs/read-text", json={"text": text})


def test_title_company_and_location_are_proposed_and_nothing_is_saved(client, model, monkeypatch):
    monkeypatch.setattr(config.settings, "ollama_extract_model", "reader")
    model(FOUND)
    answer = read(client)
    assert answer.status_code == 200
    assert answer.json() == {**FOUND, "not_found": []}
    [(prompt, options)] = model.asked
    assert TEXT.strip() in prompt and options["model"] == "reader"
    assert client.get("/jobs").json() == []


@pytest.mark.parametrize("value", [
    "Senior Data Analyst", "Analyst Data",  # not in this order
    "Data",  # used below as a company: only a part of what is there, but in the text
])
def test_only_words_that_are_in_the_text_in_this_order_are_used(client, model, value):
    model({**FOUND, "title": value})
    result = read(client).json()
    assert (result["title"] == value) is (value == "Data")
    assert ("title" in result["not_found"]) is (value != "Data")


@pytest.mark.parametrize("value", ["base", "Ltd Rotterdam Oslo", "", None, 5, ["Data Analyst"],
                                   {"name": "Data Analyst"}])
def test_a_value_that_is_no_text_of_the_posting_is_left_out(client, model, value):
    model({**FOUND, "company": value})
    result = read(client).json()
    assert (result["company"], result["not_found"]) == ("", ["company"])


def test_case_spaces_and_dashes_do_not_matter_and_the_postings_own_are_used(client, model):
    model({"title": "DATA  analyst - ferries", "company": "example harbour", "location": ""})
    result = read(client, "Data Analyst – Ferries\nExample  Harbour\n" + "Build reports. " * 5).json()
    assert (result["title"], result["company"]) == ("Data Analyst – Ferries", "Example Harbour")
    assert result["not_found"] == ["location"]


def test_a_value_too_long_for_the_form_is_left_out(client, model):
    long = "Oslo " * 60
    model({**FOUND, "location": long.strip()})
    assert read(client, TEXT + long).json()["not_found"] == ["location"]


@pytest.mark.parametrize("output", ["no JSON", "[]", '"text"', RuntimeError("Cannot reach Ollama")])
def test_without_a_usable_answer_the_reason_is_given(client, model, output):
    model(output)
    answer = read(client)
    assert answer.status_code == 502
    assert ("Cannot reach Ollama" if isinstance(output, Exception) else "could not be used"
            ) in answer.json()["detail"]


def test_too_little_text_is_refused_without_asking_the_model(client, model):
    model(FOUND)
    assert read(client, "  Data Analyst \n").status_code == 422
    assert model.asked == []


def test_only_the_start_of_a_very_long_text_is_sent_to_the_model(client, model):
    model(FOUND)
    assert read(client, TEXT + "x" * 500_000).status_code == 200
    assert len(model.asked[0][0]) < 20_000


# --- LinkedIn ----------------------------------------------------------------------------------

@pytest.fixture
def sites(monkeypatch):
    return FakeSites(monkeypatch)


def save(client, link):
    return client.post("/jobs", json={"title": "Data Analyst", "company": "Example Harbour",
                                      "description": TEXT, "link": link}).json()["id"]


def imported(client, link):
    answer = client.post("/jobs/import", json={"link": link})
    assert answer.status_code == 400
    return answer.json()


@pytest.mark.parametrize("link", [
    VIEW, VIEW + "/?refId=abc", "https://linkedin.com/jobs/view/data-analyst-at-example-1234567890",
    "https://ca.linkedin.com/jobs/view/1234567890", "http://www.linkedin.com/jobs/",
    "https://www.linkedin.com/jobs/search/?currentJobId=1234567890&keywords=x",
    "https://www.linkedin.com/company/example-harbour", "https://lnkd.in/abc"])
def test_a_linkedin_link_is_never_opened(client, sites, link):
    refusal = imported(client, f" {link} ")
    assert "LinkedIn does not allow" in refusal["detail"]
    assert "Fill in from the text" in refusal["detail"]
    assert (refusal["link"], refusal["saved_job"]) == (link, None)
    assert sites.requests == []


@pytest.mark.parametrize("link", [
    "https://linkedin.com.example.com/jobs/view/1234567890", "https://notlinkedin.com/jobs/view/12",
    "https://linkedin.com@example.com/jobs/view/1234567890"])
def test_another_site_is_not_taken_for_linkedin(client, sites, link):
    refusal = imported(client, link)
    assert "Only links to one posting" in refusal["detail"] and "link" not in refusal


@pytest.mark.parametrize("saved, pasted, same", [
    (VIEW, "https://www.linkedin.com/jobs/search/?currentJobId=1234567890", True),
    ("https://www.linkedin.com/jobs/collections/recommended/?currentJobId=1234567890", VIEW, True),
    ("https://ca.linkedin.com/jobs/view/data-analyst-1234567890?trk=x", VIEW, True),
    (VIEW, VIEW[:-1] + "1", False), ("", VIEW, False),
    ("https://example.com/jobs/view/1234567890", VIEW, False),
    # Without a number there is no posting to compare.
    ("", "https://www.linkedin.com/jobs/", False),
    ("https://www.linkedin.com/jobs/", "https://www.linkedin.com/jobs/", False)])
def test_a_linkedin_posting_saved_before_is_reported(client, sites, saved, pasted, same):
    job_id = save(client, saved)
    assert imported(client, pasted)["saved_job"] == ({
        "id": job_id, "title": "Data Analyst", "company": "Example Harbour"} if same else None)
