import json
from fastapi.testclient import TestClient
from backend.app import config, main, retrieval, services
from backend.app.db import init_db
from backend.app.services import check_claim, numbers, parse_evidence_ids, terms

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

    def fake_generate(prompt, json_mode=False):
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
        job_id = client.post("/jobs", json={"title": "Search", "description":
                             "Search engineer improving latency for a large product."}).json()["id"]
        response = client.post(f"/jobs/{job_id}/tailor")
    assert response.status_code == 200, response.text
    draft = response.json()
    assert "[E1]" in prompts[0] and "[E2]" not in prompts[0]
    assert draft["suggested_bullets"][0]["evidence_ids"] == [1]
    assert draft["suggested_bullets"][0]["validation"]["needs_review"] is False
    assert draft["evidence_index"] == {"1": "Search"}
    assert draft["retrieval"]["mode"] == "all"
