import json
from fastapi.testclient import TestClient
from backend.app import config, main, retrieval, services
from backend.app.db import init_db
from backend.app.services import check_claim, mixed_source_terms, numbers, parse_evidence_ids, terms

EVIDENCE = {
    3: {"id": 3, "company": "Acme", "project": "Search", "role": "Engineer", "category": "AI",
        "content": "Cut search latency by 40% for 2 million users.", "skills": ["Elasticsearch"],
        "start_date": "2023", "end_date": "2024", "evidence_note": ""},
}


def test_terms_strip_sentence_punctuation_but_keep_tech_names():
    assert terms("Deploy on Kubernetes. Use Node.js, C++ and C#.") >= {
        "kubernetes", "node.js", "c++", "c#"
    }


def test_numbers_normalize_thousands_separators():
    assert numbers("Served 1,200 users and 35% more in 2023") == {"1200", "35", "2023"}


def test_parse_evidence_ids_accepts_strings_and_dedupes():
    assert parse_evidence_ids(["E3", "4", 4, "none"]) == [3, 4]
    assert parse_evidence_ids("E7") == [7]
    assert parse_evidence_ids(None) == []


def test_number_must_come_from_resume_or_cited_evidence():
    job = "Search engineer"
    cited = check_claim("Cut latency by 40%", [3], job, "Resume text", EVIDENCE)
    assert cited["unsupported_numbers"] == []
    uncited = check_claim("Cut latency by 40%", [], job, "Resume text", EVIDENCE)
    assert uncited["unsupported_numbers"] == ["40"]
    assert uncited["needs_review"] is True


def test_unknown_evidence_id_is_flagged():
    result = check_claim("Built search", [3, 99], "Search engineer", "", EVIDENCE)
    assert result["invalid_evidence_ids"] == [99]


def test_job_terms_absent_from_sources_are_flagged():
    job = "Experience with Elasticsearch and Kafka required."
    result = check_claim("Built Elasticsearch and Kafka pipelines", [3], job, "", EVIDENCE)
    assert result["unsupported_job_terms"] == ["kafka"]


def make_item(i, content):
    return {"id": i, "company": "", "project": f"P{i}", "role": "", "category": "AI",
            "content": content, "skills": [], "evidence_note": "", "start_date": "", "end_date": ""}


def test_select_evidence_ranks_by_embedding_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "fake-embed")
    monkeypatch.setattr(config.settings, "evidence_top_k", 2)
    init_db()
    calls = []

    def fake_embed(texts, model=None):
        calls.append(len(texts))
        # One dimension per topic: "python" vs anything else.
        return [[1.0, 0.0] if "python" in t.lower() else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(retrieval, "embed", fake_embed)
    items = [make_item(1, "Painted murals"), make_item(2, "Python APIs"),
             make_item(3, "Python data jobs"), make_item(4, "Sold cars")]
    from backend.app.db import connect
    with connect() as conn:
        for item in items:
            conn.execute("INSERT INTO experience_items(id, category, content) VALUES (?, 'AI', ?)",
                         (item["id"], item["content"]))
        chosen, info = retrieval.select_evidence(conn, items, "Python engineer")
    assert {item["id"] for item in chosen} == {2, 3}
    assert info["mode"] == "semantic" and info["used"] == 2
    with connect() as conn:
        retrieval.select_evidence(conn, items, "Python engineer")
    assert calls == [4, 1, 1]  # second call reuses the 4 cached record vectors


def test_select_evidence_falls_back_when_embedding_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "missing-model")
    monkeypatch.setattr(config.settings, "evidence_top_k", 1)

    def broken_embed(texts, model=None):
        raise RuntimeError("model not found")

    monkeypatch.setattr(retrieval, "embed", broken_embed)
    items = [make_item(1, "a"), make_item(2, "b")]
    init_db()
    from backend.app.db import connect
    with connect() as conn:
        chosen, info = retrieval.select_evidence(conn, items, "job")
    assert chosen == items
    assert info["mode"] == "all" and "model not found" in info["note"]


def test_tailor_endpoint_returns_validated_draft(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(config.settings, "ollama_embed_model", "")
    init_db()
    prompts = []

    def fake_generate(prompt, json_mode=False, model=None):
        prompts.append(prompt)
        return json.dumps({
            "summary": "Engineer.",
            "suggested_bullets": [{"proposed_bullet": "Cut search latency by 40%.",
                                   "evidence_ids": ["E1"]}],
            "keywords_to_consider": [], "gaps": [],
        })

    monkeypatch.setattr(services, "generate", fake_generate)
    with TestClient(main.app) as client:
        client.post("/resume/upload", files={"file": ("r.txt", b"Search engineer at Acme.", "text/plain")})
        client.post("/experience", json={"category": "AI", "content": "Cut search latency by 40%.",
                                         "project": "Search", "verified": True})
        client.post("/experience", json={"category": "AI", "content": "Unconfirmed Kafka work here.",
                                         "verified": False})
        job_id = client.post("/jobs", json={"title": "Search", "kind_of_role": "other", "description":
                             "Search engineer improving latency for a large product."}).json()["id"]
        response = client.post(f"/jobs/{job_id}/tailor")
    assert response.status_code == 200, response.text
    draft = response.json()
    assert "[E1]" in prompts[0] and "[E2]" not in prompts[0]
    assert draft["suggested_bullets"][0]["evidence_ids"] == [1]
    assert draft["suggested_bullets"][0]["validation"]["needs_review"] is False
    assert draft["evidence_index"] == {"1": "Search"}
    assert draft["retrieval"]["mode"] == "all"


MIX_RESUME = "Engineer, Example Co\n- Migrated nightly batch jobs to Airflow, cutting failures by 35%."
MIX_EVIDENCE = {
    1: {"id": 1, "company": "Example Co", "project": "Support assistant", "role": "Engineer",
        "category": "AI", "content": "Built a retrieval-augmented support assistant in Python.",
        "skills": ["Python"], "start_date": "2024", "end_date": "", "evidence_note": ""},
    2: {"id": 2, "company": "Example Co", "project": "Billing", "role": "Engineer",
        "category": "Backend", "content": "Rewrote billing exports in Go for 300 clients.",
        "skills": ["Go"], "start_date": "2022", "end_date": "", "evidence_note": ""},
}


def test_mixed_source_terms_flag_facts_from_other_work():
    result = check_claim(
        "Built a retrieval support assistant on Airflow in Go, cutting failures by 35%",
        [1], "AI engineer", MIX_RESUME, MIX_EVIDENCE,
    )
    assert result["mixed_source_terms"] == ["35", "airflow", "failures", "go"]
    assert result["needs_review"] is True


def test_mixed_source_terms_ignore_generic_words_and_cited_facts():
    result = check_claim(
        "Built and improved a retrieval-augmented support assistant in Python for the team",
        [1], "AI engineer", MIX_RESUME + "\nImproved team processes.", MIX_EVIDENCE,
    )
    assert result["mixed_source_terms"] == []
    assert result["needs_review"] is False


def test_resume_only_bullet_matching_its_line_is_not_flagged():
    result = check_claim("Moved batch jobs to Airflow, cutting failures by 35%", [],
                         "Data engineer", MIX_RESUME, MIX_EVIDENCE)
    assert result["mixed_source_terms"] == []


LINES_RESUME = """Software Engineer, Example Co (2021 - Present)
- Built REST APIs in Python and FastAPI serving 1,200 requests per second.
- Migrated nightly batch jobs to Airflow, cutting failures by 35%.
Skills: Python, FastAPI, Airflow, LLM"""


def test_resume_only_bullet_mixing_two_lines_is_flagged():
    result = check_claim(
        "Built FastAPI REST APIs serving 1,200 requests per second on Airflow, cutting failures by 35%",
        [], "Backend engineer", LINES_RESUME, {},
    )
    assert result["mixed_source_terms"] == ["35", "airflow", "failures"]
    assert result["needs_review"] is True


def test_resume_only_bullet_borrowing_a_skill_is_flagged():
    result = check_claim(
        "Built REST APIs in Python and FastAPI serving 1,200 requests per second for LLM services",
        [], "Backend engineer", LINES_RESUME, {},
    )
    assert result["mixed_source_terms"] == ["llm"]


def test_no_flag_when_the_source_line_is_unclear():
    # Shares only one specific word with any line, so no line is taken as its source.
    result = check_claim("Mentored interns on Airflow", [], "Engineer", LINES_RESUME, {})
    assert result["mixed_source_terms"] == []


def test_best_resume_line_strips_bullet_markers():
    from backend.app.services import best_resume_line
    line = best_resume_line("Migrated batch jobs to Airflow", LINES_RESUME)
    assert line == "Migrated nightly batch jobs to Airflow, cutting failures by 35%."


def test_bullet_from_one_resume_line_is_not_mixed_despite_a_wrong_citation():
    result = check_claim("Migrated nightly batch jobs to Airflow, cutting failures by 35%",
                         [2], "Data engineer", MIX_RESUME, MIX_EVIDENCE)
    assert result["mixed_source_terms"] == []


def test_inline_citations_become_evidence_ids_and_leave_the_text():
    from backend.app.services import split_inline_citations, validate_draft
    assert split_inline_citations("Cut latency (E11).") == ("Cut latency.", [11])
    assert split_inline_citations("Built it [E1, E2] fast") == ("Built it fast", [1, 2])
    assert split_inline_citations("Raised score (E) to 4 (of 5)") == (
        "Raised score (E) to 4 (of 5)", [])
    draft = validate_draft(
        {"summary": "Engineer (E1).", "suggested_bullets": [
            {"proposed_bullet": "Rewrote billing exports in Go for 300 clients (E2).",
             "evidence_ids": []}]},
        "Go engineer", MIX_RESUME, list(MIX_EVIDENCE.values()))
    bullet = draft["suggested_bullets"][0]
    assert bullet["proposed_bullet"] == "Rewrote billing exports in Go for 300 clients."
    assert bullet["evidence_ids"] == [2]
    assert bullet["validation"]["needs_review"] is False
    assert draft["summary"] == "Engineer."


# Text as PDF extraction gives it: each bullet wrapped over several lines, the
# bullet mark alone on a line, headings in capitals.
WRAPPED_RESUME = """Sam Park
WORK EXPERIENCE
Contoso Ltd.
Consultant
Jun 2022 – Present
•
Built a cloud-native ingestion platform processing 1,000+ daily file transfers across SFTP and REST
sources, reducing manual intervention by 90%; implemented a Strategy-pattern architecture using
Dataproc and Pub/Sub.
•
Designed workload orchestration for high-throughput pipelines, implementing job throttling and
exponential backoff, reducing job failures by 35%.
SIDE PROJECTS
∗
Built an agent backend with FastAPI; implemented OAuth 2.0 delegated authorization with Entra ID, MSAL, and
PKCE to keep agents within the user's permissions.
"""


def test_resume_lines_join_pdf_wrapped_bullets():
    from backend.app.services import resume_lines
    lines = resume_lines(WRAPPED_RESUME)
    assert "WORK EXPERIENCE" in lines and "SIDE PROJECTS" in lines
    assert any(l.startswith("Built a cloud-native") and l.endswith("Dataproc and Pub/Sub.")
               for l in lines)
    assert any(l.startswith("Built an agent backend") and "PKCE to keep" in l for l in lines)


def test_verbatim_wrapped_bullets_are_not_flagged_as_mixed():
    bullets = [
        "Built a cloud-native ingestion platform processing 1,000+ daily file transfers across "
        "SFTP and REST sources, reducing manual intervention by 90%; implemented a "
        "Strategy-pattern architecture using Dataproc and Pub/Sub.",
        "Built an agent backend with FastAPI; implemented OAuth 2.0 delegated authorization "
        "with Entra ID, MSAL, and PKCE.",
    ]
    for bullet in bullets:
        assert mixed_source_terms(bullet, [], WRAPPED_RESUME, {}) == [], bullet
    # Facts from two bullets are still caught.
    merged = "Built a cloud-native ingestion platform with SFTP sources, reducing job failures by 35%."
    assert "35" in mixed_source_terms(merged, [], WRAPPED_RESUME, {})


def test_resume_lines_keep_unmarked_lines_without_periods_apart():
    from backend.app.services import resume_lines
    resume = ("Senior Engineer, Acme\n2020 - Present\nBuilt Kafka pipelines for billing\n"
              "Led migration of 40 services to Kubernetes")
    lines = resume_lines(resume)
    assert lines[-2:] == ["Built Kafka pipelines for billing",
                          "Led migration of 40 services to Kubernetes"]
    assert "40" in mixed_source_terms("Built Kafka pipelines for 40 services", [], resume, {})


MIGRATION_RESUME = (
    "Software Engineer, Fabrikam (2021 - Present)\n"
    "- Contributed to the migration of the payments service from Java to Go.\n"
    "- Wrote Go integration tests covering 120 checkout API endpoints.\n"
    "- Designed the billing dashboard in React.\n"
    "- Migrated nightly batch jobs to Airflow, cutting failures by 35%.")


def test_action_verbs_finds_main_clause_verbs():
    from backend.app.services import action_verbs
    assert action_verbs("Coordinated the migration of the payments service") == ["Coordinated"]
    assert action_verbs("At Fabrikam, I have also led the transition to Go") == ["led"]
    assert action_verbs("I’ve designed and built the API.") == ["designed", "built"]
    assert action_verbs("I am excited to apply for this role") == []
    assert action_verbs("I have direct experience with applied AI") == []
    assert action_verbs("I have directed the payments team") == ["directed"]
    assert action_verbs("Results-oriented engineer with distributed systems skills") == []


def test_main_clause_embellishment_is_flagged():
    job = "Staff engineer for Go service migrations"
    result = check_claim("I coordinated the migration of the payments service to Go.",
                         [], job, MIGRATION_RESUME, {})
    assert result["unsupported_actions"] == ["coordinated"]
    assert result["needs_review"] is True
    # Any active verb upgrades "contributed to": the source describes a minor part.
    migrated = check_claim("Migrated the payments service from Java to Go.",
                           [], job, MIGRATION_RESUME, {})
    assert migrated["unsupported_actions"] == ["migrated"]


def test_strong_verb_used_elsewhere_in_the_resume_is_still_flagged():
    # "Designed" is in the resume, but about the dashboard, not the tests.
    result = check_claim("Designed Go integration tests covering 120 checkout API endpoints.",
                         [], "Go engineer", MIGRATION_RESUME, {})
    assert result["unsupported_actions"] == ["designed"]


def test_plain_rewording_of_the_source_verb_is_not_flagged():
    job = "Go engineer"
    for text in ("Developed Go integration tests covering 120 checkout API endpoints.",
                 "Implemented Go integration tests for 120 checkout API endpoints.",
                 "Moved nightly batch jobs to Airflow, reducing failures by 35%.",
                 "Contributed to migrating the payments service from Java to Go.",
                 "Designed the billing dashboard in React."):
        assert check_claim(text, [], job, MIGRATION_RESUME, {})["unsupported_actions"] == [], text


def test_strong_verb_from_the_cited_record_is_not_flagged():
    evidence = {7: {"id": 7, "company": "Fabrikam", "project": "Payments", "role": "Engineer",
                    "category": "Backend", "skills": ["Go"], "start_date": "2023",
                    "end_date": "2024", "evidence_note": "",
                    "content": "Led the cutover of the payments service from Java to Go."}}
    result = check_claim("Led the payments service cutover from Java to Go.", [7],
                         "Go engineer", MIGRATION_RESUME, evidence)
    assert result["unsupported_actions"] == []


def test_confirmed_action_is_not_flagged_again():
    from backend.app.services import apply_accepted
    from backend.app.matching import canonical
    result = check_claim("I coordinated the migration of the payments service to Go.",
                         [], "Go engineer", MIGRATION_RESUME, {})
    result = apply_accepted(result, {"unsupported_actions": {canonical("coordinated")}})
    assert result["unsupported_actions"] == [] and result["needs_review"] is False
    assert result["accepted_terms"] == ["coordinated"]


def test_noun_in_the_source_does_not_support_the_verb():
    resume = "- Contributed to the design of the billing dashboard in React."
    result = check_claim("Designed the billing dashboard in React.", [], "Frontend engineer",
                         resume, {})
    assert result["unsupported_actions"] == ["designed"]
