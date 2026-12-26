"""Cover-letter evals: recorded letters per case, scored like resume drafts."""
import copy
import json
import pytest
from backend.app import services
from evals import run_eval
from evals.rule_sets import ORIGINAL
from evals.run_eval import load_cases, run_case, score_letter

CASES = [case for case in load_cases() if "mock_letter_response" in case]
# The bundled cases only: your private cases vary in size and recorded expectations.
BUNDLED = [case for case in CASES if not case.get("_private")]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_mock_letter_passes(case):
    result = run_case(case, mock=True, task="letter")
    assert result["passed"], result
    assert result["unit"] == "paragraphs" and "letter" in result


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_letter_flags_match_recorded_expectations(case):
    if "mock_letter_expect" not in case:
        pytest.skip("no recorded expectations")
    expect = case["mock_letter_expect"]
    paragraphs = [p for p in run_case(case, mock=True, task="letter")["letter"]["paragraphs"]
                  if not p.get("part")]  # without the app's own opening and closing
    flagged = [i for i, p in enumerate(paragraphs) if p["validation"]["needs_review"]]
    assert flagged == expect["paragraphs_needing_review"]
    for index, flags in expect.get("paragraph_flags", {}).items():
        validation = paragraphs[int(index)]["validation"]
        for key, value in flags.items():
            assert validation[key] == value, (index, key)


def test_forbidden_term_in_an_unflagged_paragraph_fails():
    case = {"expect": {"forbidden_terms": ["terraform"], "gap_terms_any": ["terraform"]}}
    clean = {"needs_review": False}
    letter = {"paragraphs": [{"text": "I used Terraform.", "validation": clean}],
              "gaps": ["Terraform"]}
    assert score_letter(case, letter)["unflagged_forbidden_terms"] == ["terraform"]
    assert not score_letter(case, letter)["passed"]
    letter["paragraphs"][0]["validation"] = {"needs_review": True}
    assert score_letter(case, letter)["passed"]
    assert not score_letter(case, {"paragraphs": [], "gaps": ["Terraform"]})["passed"]


def test_letter_prompt_gets_the_case_role(monkeypatch):
    case = next(c for c in CASES if c["name"] == "scope_inflation")
    prompts = []
    monkeypatch.setattr(services, "generate", lambda prompt, json_mode=False, model=None: (
        prompts.append(prompt) or json.dumps(case["mock_letter_response"])))
    run_eval.generate_for(copy.deepcopy(case), "letter", ORIGINAL)
    assert "Staff Engineer" in prompts[0] and "Reviewing code is not mentoring" in prompts[0]


def test_letter_reports_are_named_and_summarized_by_paragraph(monkeypatch, tmp_path):
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    summary = run_eval.run_model(BUNDLED, None, mock=True, task="letter")
    assert summary["unit"] == "paragraphs" and summary["bullets"] == 5 * len(BUNDLED)
    assert summary["failed"] == 0 and summary["forbidden_claims"] > 0
    (report,) = tmp_path.glob("*-letter-mock.json")
    assert json.loads(report.read_text())["task"] == "letter"


def test_recheck_revalidates_letters_in_saved_reports(tmp_path, capsys):
    case = next(c for c in CASES if c["name"] == "scope_inflation")
    result = run_case(case, mock=True, task="letter")
    report = tmp_path / "r-letter-m.json"
    report.write_text(json.dumps({"results": [result]}))
    counts = run_eval.recheck_reports([report], CASES)
    assert counts["items"] == 5 and counts["flagged"] == 1
    assert "unsupported_job_terms: led [real], mentored [real]" in capsys.readouterr().out


def test_tally_labels_real_false_unlabelled_and_misses():
    case = {"expect": {"forbidden_terms": ["led"], "allowed_terms": ["designed"]}}
    tally = run_eval.new_tally()
    flagged = {kind: [] for kind in run_eval.FLAG_KINDS}
    flagged.update(needs_review=True, unsupported_job_terms=["designed", "led", "own"])
    lines = run_eval.tally_item(tally, case, flagged, "Designed and led the platform I own.")
    assert "designed [FALSE], led [real], own" in lines[1]
    clean = {kind: [] for kind in run_eval.FLAG_KINDS}
    clean["needs_review"] = False
    lines = run_eval.tally_item(tally, case, clean, "Leading the migration, I led reviews.")
    assert "MISSED: leading, led" in lines[-1]
    assert tally["false_flags"] == {"unsupported_job_terms": {"designed": 1}}
    assert tally["real_flags"] == {"unsupported_job_terms": {"led": 1}}
    assert tally["unlabelled"] == {"unsupported_job_terms": {"own": 1}}
    assert tally["misses"] == {"leading": 1, "led": 1}


def test_recheck_includes_captured_outputs_of_private_cases(capsys):
    case = copy.deepcopy(next(c for c in CASES if c["name"] == "scope_inflation"))
    case["_private"] = True
    case["expect"]["allowed_terms"] = ["mentored"]
    tally = run_eval.recheck_reports([], [case], include_captured=True)
    out = capsys.readouterr().out
    assert "captured draft  scope_inflation" in out and "captured letter" in out
    assert tally["false_flags"]["unsupported_job_terms"]["mentored"] == 2
    # Bundled (non-private) cases are not rechecked from their mock responses.
    assert run_eval.recheck_reports([], BUNDLED, include_captured=True)["items"] == 0
