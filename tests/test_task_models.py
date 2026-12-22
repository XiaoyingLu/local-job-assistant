"""Per-task model settings: each LLM step can use its own Ollama model."""
import json
import pytest
import requests
from backend.app import ollama_client, profile_extract, services
from backend.app.config import settings
from evals import run_eval

DRAFT = {"summary": "Engineer.", "suggested_bullets": [], "keywords_to_consider": [], "gaps": []}


@pytest.fixture
def models(monkeypatch):
    monkeypatch.setattr(settings, "ollama_model", "base")
    for task in ("analyze", "tailor", "extract"):
        monkeypatch.setattr(settings, f"ollama_{task}_model", "")
    return monkeypatch


def record(monkeypatch, module, reply):
    calls = []

    def fake_generate(prompt, json_mode=False, model=None):
        calls.append(model)
        return json.dumps(reply)

    monkeypatch.setattr(module, "generate", fake_generate)
    return calls


def test_model_for_falls_back_to_default(models):
    assert settings.model_for("tailor") == "base"
    models.setattr(settings, "ollama_tailor_model", "fast")
    assert settings.model_for("tailor") == "fast"
    assert settings.model_for("analyze") == "base"


def test_each_step_uses_its_own_model(models):
    models.setattr(settings, "ollama_analyze_model", "strong")
    models.setattr(settings, "ollama_tailor_model", "fast")
    models.setattr(settings, "ollama_extract_model", "small")
    calls = record(models, services, {"requirements": [], "keywords": []})
    services.analyze_job("Python developer")
    calls_tailor = record(models, services, DRAFT)
    services.tailor_resume("Python developer", "Wrote Python.", [])
    calls_extract = record(models, profile_extract, {"full_name": "Jane"})
    profile_extract.extract_profile("Jane\nWrote Python.")
    assert (calls, calls_tailor, calls_extract) == (["strong"], ["fast"], ["small"])


def test_generate_sends_and_reports_the_requested_model(models):
    sent = {}

    def fake_post(url, json, timeout):
        sent.update(json)
        raise requests.Timeout()

    models.setattr(ollama_client.requests, "post", fake_post)
    with pytest.raises(RuntimeError, match="'fast' did not answer"):
        ollama_client.generate("hi", model="fast")
    assert sent["model"] == "fast"
    with pytest.raises(RuntimeError, match="'base'"):
        ollama_client.generate("hi")


def test_eval_model_overrides_only_the_tailor_step(models, tmp_path):
    models.setattr(settings, "ollama_tailor_model", "configured")
    models.setattr(run_eval, "RESULTS_DIR", tmp_path)
    seen = []
    models.setattr(run_eval, "run_case",
                   lambda case, mock, task="resume": seen.append(settings.model_for("tailor")) or
                   {"name": case["name"], "passed": False, "error": "x"})
    summary = run_eval.run_model([{"name": "c"}], "candidate", mock=False)
    assert seen == ["candidate"] and summary["model"] == "candidate"
    assert settings.ollama_tailor_model == "configured"
    assert run_eval.run_model([{"name": "c"}], None, mock=False)["model"] == "configured"
