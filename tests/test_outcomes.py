"""Outcome clauses: added results ("ensuring data accuracy") that no source states."""
from backend.app.services import apply_accepted, check_claim, unsupported_outcomes, validate_letter
from backend.app.matching import key_set
from backend.app.services import terms

RESUME = ("Analyst, Northwind\n"
          "- Wrote SQL queries to reconcile inventory across 3 warehouses.\n"
          "- Migrated nightly batch jobs to Airflow, cutting failures by 35%.\n"
          "- Built REST APIs serving 4,000 requests per second.")
JOB = "Data analyst with SQL."


def flags(text, ids=(), evidence=None):
    return check_claim(text, list(ids), JOB, RESUME, evidence or {})


def test_added_outcome_clause_is_flagged_with_its_words():
    result = flags("Wrote SQL queries to reconcile inventory across 3 warehouses, "
                   "ensuring data accuracy and operational efficiency.")
    assert result["unsupported_outcomes"] == ["accuracy", "data", "efficiency", "operational"]
    assert result["outcome_clauses"] == ["ensuring data accuracy and operational efficiency"]
    assert result["needs_review"] is True


def test_outcome_restating_a_source_fact_is_not_flagged():
    for text in ("Moved nightly batch jobs to Airflow, cutting failures by 35%.",
                 "Migrated nightly batch jobs to Airflow, resulting in a 35% reduction in failures.",
                 "Migrated batch jobs, reducing job failure rates by 35%.",
                 "Built REST APIs, serving 4,000 requests per second."):
        assert flags(text)["unsupported_outcomes"] == [], text


def test_ability_phrases_are_checked():
    words, clauses = unsupported_outcomes(
        "I built a billing job, demonstrating my ability to design scalable systems.",
        key_set(RESUME, terms(RESUME)))
    assert "scalable" in words and clauses[0].startswith("demonstrating my ability")
    words, _ = unsupported_outcomes("My proficiency in SQL queries.", key_set(RESUME, terms(RESUME)))
    assert words == []


def test_clause_ends_at_a_comma_but_not_inside_a_number():
    words, clauses = unsupported_outcomes(
        "Built REST APIs, supporting 4,000 requests per second, for partners.",
        key_set(RESUME, terms(RESUME)))
    assert clauses == [] and words == []


def test_job_terms_are_not_repeated_as_outcomes():
    result = check_claim("Built REST APIs, ensuring Kafka throughput.", [],
                         "Kafka streaming engineer.", RESUME, {})
    assert result["unsupported_job_terms"] == ["kafka"]
    assert result["unsupported_outcomes"] == ["throughput"]


def test_confirmed_outcome_words_clear_the_flag_and_clause():
    result = flags("Wrote SQL queries, ensuring data accuracy.")
    result = apply_accepted(result, {"unsupported_outcomes": {"accuracy", "data"}})
    assert result["unsupported_outcomes"] == [] and result["outcome_clauses"] == []
    assert result["accepted_terms"] == ["accuracy", "data"]
    assert result["needs_review"] is False


def test_letters_ignore_application_phrasing_in_outcomes():
    letter = {"paragraphs": [{"text": "I wrote SQL queries to reconcile inventory, "
                                      "contributing to the team's goals and the company mission.",
                              "evidence_ids": []}]}
    checked = validate_letter(letter, JOB, "Data Analyst", "Contoso", RESUME, [])
    assert checked["paragraphs"][0]["validation"]["unsupported_outcomes"] == []
