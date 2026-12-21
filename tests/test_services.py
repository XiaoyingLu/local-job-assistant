from backend.app.services import baseline_match, terms

def test_terms_removes_common_words():
    assert "python" in terms("Experience with Python and FastAPI")
    assert "with" not in terms("Experience with Python and FastAPI")

def test_baseline_match():
    result = baseline_match("Python FastAPI Kubernetes", "Python and Kubernetes")
    assert result["matched_keywords"] == ["kubernetes", "python"]
    assert "fastapi" in result["potential_gaps"]
