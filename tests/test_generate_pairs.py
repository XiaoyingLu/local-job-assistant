"""Generating resume-and-letter pairs for the unseen test, with only Ollama faked."""
import json
import sqlite3
import pytest
from fastapi.testclient import TestClient
from backend.app import ollama_client
from backend.app.config import settings
from backend.app.db import init_db
from backend.app.main import app
from evals import generate_pairs, trust_bar
from tests.test_judge import Reply
from tests.test_sentence_flags import POSTING, RECORD, RESUME

# Every check would flag this, so a leaked result would show.
BULLET = "Led technical discovery with Tableau for 900 clients."


class Writer:
    """Ollama answering as the drafting model."""

    def __init__(self):
        self.prompts = []
        self.fail_at = None  # the number of the request that fails
        self.failure = None  # an exception to raise or a Reply to give

    def post(self, url, json, timeout):
        self.prompts.append(json["messages"][-1]["content"])
        if len(self.prompts) == self.fail_at:
            if isinstance(self.failure, Reply):
                return self.failure
            raise self.failure
        return Reply({"message": {"content": self.answer(self.prompts[-1])}})

    def answer(self, prompt):
        if "Choose the source facts" in prompt:
            return json.dumps({"facts": [1, 2], "gaps": ["Tableau"]})
        if "cover letter" in prompt:
            words = "I wrote SQL queries to check inventory records. " * 40
            return json.dumps({"paragraphs": [{"text": words, "evidence_ids": []}], "gaps": []})
        return json.dumps({
            "summary": "Software engineer.", "keywords_to_consider": [], "gaps": [],
            "suggested_bullets": [{"proposed_bullet": BULLET, "evidence_ids": []}]})


@pytest.fixture
def ollama(monkeypatch):
    fake = Writer()
    monkeypatch.setattr(ollama_client.requests, "post", fake.post)
    monkeypatch.setattr(trust_bar, "others_using_ollama", lambda: False)
    return fake


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    """A database with a fictional candidate and a posting for each role."""
    path = tmp_path / "robin.sqlite3"
    with monkeypatch.context() as patch:
        patch.setattr(settings, "database_path", str(path))
        init_db()
        client = TestClient(app)
        client.post("/resume/upload", files={"file": ("r.txt", RESUME.encode(), "text/plain")})
        client.post("/experience", json=RECORD)
        for kind in ("solutions_engineer", "data_analyst", "software_engineer"):
            client.post("/jobs", json={"title": "Analyst", "company": "Contoso",
                                       "description": POSTING, "kind_of_role": kind})
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "real.sqlite3"))
    return path


@pytest.fixture
def run(tmp_path, candidate, ollama):
    folder = tmp_path / "unseen"

    def run(*options):
        return generate_pairs.main([str(folder), "--database", str(candidate), *options])
    run.folder = folder
    return run


def saved(folder):
    return {path.stem: json.loads(path.read_text()) for path in folder.glob("*.json")}


def test_each_posting_gives_a_pair_from_todays_prompts_and_one_from_the_new_ones(run):
    assert run() == 0
    cases = trust_bar.load_cases(run.folder)  # the form the trust bar reads
    assert sorted((c["kind_of_role"], c["part"]) for c in cases) == [
        ("data_analyst", "clean"), ("data_analyst", "natural"),
        ("solutions_engineer", "clean"), ("solutions_engineer", "natural")]
    for case in cases:
        assert case["mock_response"]["suggested_bullets"][0]["proposed_bullet"] == BULLET
        first = case["mock_letter_response"]["paragraphs"][0]["text"]
        assert first.startswith("I am applying for") == (case["part"] == "clean")
        assert "SQL queries" in case["resume"] and "Tableau" in case["job"]["description"]
        assert [item["project"] for item in case["evidence"]] == ["Returns screen"]


def add_job(database, monkeypatch, kind):
    with monkeypatch.context() as patch:
        patch.setattr(settings, "database_path", str(database))
        TestClient(app).post("/jobs", json={"title": "Receptionist", "company": "Contoso",
                                            "description": POSTING, "kind_of_role": kind})


def test_one_part_can_be_made_alone_for_other_jobs(run, candidate, ollama, monkeypatch):
    with sqlite3.connect(candidate) as conn:
        conn.execute("DELETE FROM jobs")
    add_job(candidate, monkeypatch, "other")
    assert run("--part", "clean") == 0
    [case] = trust_bar.load_cases(run.folder)
    assert (case["kind_of_role"], case["part"]) == ("other", "clean")


def test_other_jobs_are_not_drafted_together_with_the_kinds_of_the_trust_bar(
        run, candidate, ollama, monkeypatch, capsys):
    add_job(candidate, monkeypatch, "other")
    assert run() == 1
    assert "of their own" in capsys.readouterr().err
    assert ollama.prompts == []


def test_what_the_checks_find_is_neither_saved_nor_shown(run, capsys):
    run()
    output = "".join(capsys.readouterr())
    assert "flag" not in output.lower() and "900" not in output
    for case in saved(run.folder).values():
        [bullet] = case["mock_response"]["suggested_bullets"]
        assert set(bullet) == {"original_context", "proposed_bullet", "evidence_used",
                               "evidence_ids"}
        assert "summary_validation" not in case["mock_response"]
        assert set(case["mock_letter_response"]) == {"paragraphs", "gaps"}
        for paragraph in case["mock_letter_response"]["paragraphs"]:
            assert set(paragraph) == {"text", "evidence_ids"}


def test_a_stopped_run_goes_on_with_the_drafts_left(run, ollama):
    ollama.fail_at, ollama.failure = 4, KeyboardInterrupt()  # the second pair's letter
    with pytest.raises(KeyboardInterrupt):
        run()
    before = saved(run.folder)
    assert [set(case) & set(trust_bar.DRAFTS.values()) for case in before.values()].count(
        {"mock_response"}) == 1
    ollama.fail_at = None
    assert run() == 0
    after = saved(run.folder)
    assert len(after) == 4 and all(
        case["mock_response"] and case["mock_letter_response"] for case in after.values())
    for name, case in before.items():
        assert case.items() <= after[name].items()
    # Two requests for a pair from the first prompts, three for one from the current ones, which
    # choose facts first. Only the stopped request was sent twice.
    assert len(ollama.prompts) == 2 * (2 + 3) + 1
    run()
    assert len(ollama.prompts) == 11


def test_a_failed_draft_is_reported_without_its_text_and_made_by_the_next_run(
        run, ollama, capsys):
    ollama.fail_at = 1
    ollama.failure = Reply({"message": {"content": "Led discovery, but not JSON"}})
    assert run() == 1
    output = capsys.readouterr().out
    assert "resume failed: Invalid tailoring JSON" in output and "Led discovery" not in output
    assert "3 of 4 pairs complete" in output
    assert run() == 0


def test_a_letter_that_could_not_be_lengthened_is_not_kept(run, ollama, monkeypatch):
    answer = ollama.answer

    def short(prompt):
        if "Lengthen it" in prompt:
            return "not JSON"
        return answer(prompt).replace("I wrote SQL queries to check inventory records. ", "I. ")
    monkeypatch.setattr(ollama, "answer", short)
    assert run() == 1
    assert {case["part"] for case in saved(run.folder).values()
            if "mock_letter_response" in case} == {"clean"}


def test_every_request_waits_while_another_program_uses_ollama(run, ollama, monkeypatch):
    busy = []

    def others_using_ollama():
        busy.append(len(busy) % 2 == 0)  # busy once before each request
        return busy[-1]
    monkeypatch.setattr(trust_bar, "others_using_ollama", others_using_ollama)
    monkeypatch.setattr(trust_bar.time, "sleep", lambda seconds: None)
    # wait_for_others asks twice when it has to wait: once to see it, once to stop waiting.
    assert run() == 0
    assert busy.count(True) == len(ollama.prompts) == 10


def test_the_apps_own_database_is_refused_and_left_alone(run, candidate, tmp_path, monkeypatch,
                                                         capsys):
    assert run() == 0
    assert settings.database_path == str(tmp_path / "real.sqlite3")
    assert not (tmp_path / "real.sqlite3").exists()
    monkeypatch.setattr(settings, "database_path", str(candidate))
    assert run() == 1
    assert "app's own database" in capsys.readouterr().err


def test_a_pair_is_not_finished_from_other_sources(run, candidate, ollama, monkeypatch, capsys):
    ollama.fail_at, ollama.failure = 2, KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        run()
    with monkeypatch.context() as patch:
        patch.setattr(settings, "database_path", str(candidate))
        TestClient(app).post("/resume/upload", files={
            "file": ("r.txt", RESUME.replace("30", "40").encode(), "text/plain")})
    assert run() == 1
    assert "made from other sources" in capsys.readouterr().err
