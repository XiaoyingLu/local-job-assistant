from backend.app.services import terms

def test_terms_removes_common_words():
    assert "python" in terms("Experience with Python and FastAPI")
    assert "with" not in terms("Experience with Python and FastAPI")

def test_tailor_prompt_states_scope_number_and_gap_rules(monkeypatch):
    import json
    from backend.app import services
    prompts = []
    monkeypatch.setattr(services, "generate", lambda prompt, json_mode=False, model=None: (
        prompts.append(prompt) or json.dumps(
            {"summary": "", "suggested_bullets": [], "keywords_to_consider": [], "gaps": []})))
    services.tailor_resume("Lead teams.", "Contributed to a migration.", [])
    assert services.TAILOR_RULES in prompts[0]
    for phrase in ("Reviewing code is not mentoring", "Use only numbers that appear",
                   "goes in gaps"):
        assert phrase in prompts[0]


def test_an_analysis_without_a_role_summary_is_refused(monkeypatch):
    import pytest
    from backend.app import services
    for answer in ('{"requirements": []}', '[]', 'no JSON'):
        monkeypatch.setattr(services, "generate", lambda *a, **k: answer)
        with pytest.raises(RuntimeError, match="Invalid job analysis"):
            services.analyze_job("Python developer")
