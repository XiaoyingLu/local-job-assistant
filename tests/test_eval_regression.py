"""Regression tests over the eval cases, using recorded model responses (no Ollama)."""
import copy
import json
import pytest
from backend.app import services
from evals.run_eval import load_cases, run_case, verified_evidence

# Only cases with a recorded response can run without Ollama.
CASES = [case for case in load_cases() if "mock_response" in case]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_mock_case_passes(case):
    result = run_case(case, mock=True)
    assert result["passed"], result


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_validation_flags_match_recorded_expectations(case, monkeypatch):
    if "mock_expect" not in case:
        pytest.skip("no recorded expectations")
    monkeypatch.setattr(services, "generate", lambda p, json_mode=False, model=None: json.dumps(case["mock_response"]))
    draft = services.tailor_resume(
        case["job"]["description"], case["resume"], copy.deepcopy(verified_evidence(case))
    )
    bullets = draft["suggested_bullets"]
    flagged = [i for i, b in enumerate(bullets) if b["validation"]["needs_review"]]
    assert flagged == case["mock_expect"]["bullets_needing_review"]
    for index, flags in case["mock_expect"].get("bullet_flags", {}).items():
        validation = bullets[int(index)]["validation"]
        for key, value in flags.items():
            assert validation[key] == value, (index, key)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_prompt_contains_only_verified_evidence_ids(case, monkeypatch):
    prompts = []

    def fake_generate(prompt, json_mode=False, model=None):
        prompts.append(prompt)
        return json.dumps(case["mock_response"])

    monkeypatch.setattr(services, "generate", fake_generate)
    services.tailor_resume(case["job"]["description"], case["resume"], verified_evidence(case))
    for item in case["evidence"]:
        assert (f"[E{item['id']}] Company:" in prompts[0]) == bool(item["verified"])
    assert "evidence_ids" in prompts[0]
