"""--repeat: run each case several times and report how results vary."""
import pytest
from evals import run_eval


def fake_results(passed: list[bool], flagged: list[int]):
    seq = iter(zip(passed, flagged))

    def run_case(case, mock, task="resume"):
        ok, flags = next(seq)
        return {"name": case["name"], "passed": ok, "bullets": 2, "bullets_with_evidence": 1,
                "bullets_needing_review": flags, "gap_found": True,
                "forbidden_term_hits": ["x"] if not ok else [],
                "unflagged_forbidden_terms": [], "seconds": 1.0}
    return run_case


def test_repeat_runs_every_case_and_reports_variation(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    # Run 1: a passes, b passes; run 2: a passes, b fails.
    monkeypatch.setattr(run_eval, "run_case", fake_results([True, True, True, False], [0, 2, 1, 2]))
    summary = run_eval.run_model([{"name": "a"}, {"name": "b"}], "m", mock=False, repeat=2)
    assert summary["runs"] == 2 and summary["cases"] == 4 and summary["passed"] == 3
    assert summary["unstable_cases"] == ["b"]
    assert summary["flag_rate_range"] == "0.5-0.75"
    assert summary["forbidden_claims"] == 1 and summary["unflagged_forbidden"] == 0
    run_eval.print_comparison([summary])
    out = capsys.readouterr().out
    assert "[run 2]" in out and "Unstable cases" in out and "Unstable for m: b" in out


def test_single_run_table_has_no_repeat_columns(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(run_eval, "run_case", fake_results([True], [1]))
    summary = run_eval.run_model([{"name": "a"}], "m", mock=False)
    assert summary["runs"] == 1 and summary["unstable_cases"] == []
    run_eval.print_comparison([summary])
    assert "Unstable" not in capsys.readouterr().out


def test_repeat_must_be_positive():
    with pytest.raises(SystemExit):
        run_eval.main(["--repeat", "0"])
