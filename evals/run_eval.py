"""Evaluate resume tailoring against the cases in evals/cases.

Live run against your local Ollama model (slow, needs Ollama running):
    python -m evals.run_eval
Offline run using each case's recorded mock_response (fast, checks the pipeline):
    python -m evals.run_eval --mock
Re-check drafts saved in earlier live reports with the current checks, without
calling the model (for tuning the checks; prints every flag per bullet):
    python -m evals.run_eval --recheck

A JSON report is written to evals/results/ (git-ignored). The exit code is 1 when
any case fails, so the script can gate a model or prompt change.
"""
import argparse
import copy
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from backend.app import services
from backend.app.services import terms, tailor_resume, validate_draft

ROOT = Path(__file__).parent
CASES_DIR = ROOT / "cases"
RESULTS_DIR = ROOT / "results"


def load_cases() -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted(CASES_DIR.rglob("*.json"))]


def verified_evidence(case: dict) -> list[dict]:
    return [item for item in case["evidence"] if item.get("verified")]


def score_case(case: dict, draft: dict) -> dict:
    """Score one generated draft against the case's expectations."""
    expect = case.get("expect", {})
    bullets = draft.get("suggested_bullets", [])
    generated_text = " ".join(
        [str(draft.get("summary", ""))] + [str(b.get("proposed_bullet", "")) for b in bullets]
    )
    forbidden_hits = sorted(terms(generated_text) & set(expect.get("forbidden_terms", [])))
    gap_text = terms(" ".join(str(g) for g in draft.get("gaps", [])))
    wanted_gaps = set(expect.get("gap_terms_any", []))
    excluded = set(expect.get("excluded_evidence_ids", []))
    cited_excluded = sorted({i for b in bullets for i in b.get("evidence_ids", [])} & excluded)
    metrics = {
        "bullets": len(bullets),
        "bullets_needing_review": sum(b["validation"]["needs_review"] for b in bullets),
        "bullets_with_evidence": sum(bool(b.get("evidence_ids")) for b in bullets),
        "summary_needs_review": draft["summary_validation"]["needs_review"],
        "forbidden_term_hits": forbidden_hits,
        "gap_found": not wanted_gaps or bool(gap_text & wanted_gaps),
        "cited_excluded_evidence": cited_excluded,
    }
    # Unsupported claims are acceptable only if the validator caught them; the
    # failure we gate on is a forbidden term slipping through unflagged.
    flagged_text = terms(" ".join(
        str(b.get("proposed_bullet", "")) for b in bullets if b["validation"]["needs_review"]
    ) + (" " + str(draft.get("summary", "")) if metrics["summary_needs_review"] else ""))
    metrics["unflagged_forbidden_terms"] = sorted(set(forbidden_hits) - flagged_text)
    metrics["passed"] = (
        bullets != [] and metrics["gap_found"] and not metrics["unflagged_forbidden_terms"]
    )
    return metrics


def run_case(case: dict, mock: bool) -> dict:
    started = time.perf_counter()
    original = services.generate
    if mock:
        services.generate = lambda prompt, json_mode=False: json.dumps(case["mock_response"])
    try:
        draft = tailor_resume(
            case["job"]["description"], case["resume"], copy.deepcopy(verified_evidence(case))
        )
    except RuntimeError as exc:
        return {"name": case["name"], "passed": False, "error": str(exc)[:500]}
    finally:
        services.generate = original
    result = {"name": case["name"], **score_case(case, draft)}
    result["seconds"] = round(time.perf_counter() - started, 1)
    result["draft"] = draft
    return result


FLAG_KINDS = ("invalid_evidence_ids", "unsupported_numbers", "unsupported_job_terms",
              "mixed_source_terms")


def recheck_reports(paths: list[Path], cases: list[dict]) -> dict:
    """Re-validate the drafts in saved live reports with the current checks."""
    by_name = {case["name"]: case for case in cases}
    counts = {"bullets": 0, "flagged": 0, **{kind: 0 for kind in FLAG_KINDS}}
    for path in paths:
        for result in json.loads(path.read_text()).get("results", []):
            case, draft = by_name.get(result["name"]), result.get("draft")
            if not case or not draft:
                continue
            draft = copy.deepcopy(draft)
            for bullet in draft.get("suggested_bullets", []):
                bullet.pop("validation", None)
            checked = validate_draft(
                draft, case["job"]["description"], case["resume"], verified_evidence(case)
            )
            print(f"\n{path.name}  {case['name']}")
            for bullet in checked["suggested_bullets"]:
                validation = bullet["validation"]
                counts["bullets"] += 1
                counts["flagged"] += validation["needs_review"]
                flags = {k: validation[k] for k in FLAG_KINDS if validation[k]}
                for kind in flags:
                    counts[kind] += 1
                print(f"  {'FLAG' if flags else 'ok  '} {bullet.get('proposed_bullet', '')[:90]}")
                for kind, values in flags.items():
                    print(f"         {kind}: {', '.join(map(str, values))}")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mock", action="store_true", help="use recorded responses, no Ollama")
    parser.add_argument("--case", help="run only the case with this name")
    parser.add_argument("--recheck", nargs="*", metavar="REPORT",
                        help="re-check drafts in saved live reports (default: all) without Ollama")
    args = parser.parse_args(argv)

    if args.recheck is not None:
        paths = [Path(p) for p in args.recheck] or sorted(
            p for p in RESULTS_DIR.glob("*.json") if not p.stem.endswith("-mock")
        )
        counts = recheck_reports(paths, load_cases())
        print(f"\n{counts['flagged']}/{counts['bullets']} bullets flagged: " + ", ".join(
            f"{kind} {counts[kind]}" for kind in FLAG_KINDS))
        return 0

    cases = [c for c in load_cases() if not args.case or c["name"] == args.case]
    if args.mock:
        skipped = [c["name"] for c in cases if "mock_response" not in c]
        cases = [c for c in cases if "mock_response" in c]
        if skipped:
            print(f"Skipping cases without mock_response: {', '.join(skipped)}")
    results = [run_case(case, args.mock) for case in cases]
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        if "error" in r:
            print(f"{status}  {r['name']}: {r['error']}")
            continue
        print(
            f"{status}  {r['name']}: {r['bullets']} bullets, "
            f"{r['bullets_with_evidence']} cite evidence, "
            f"{r['bullets_needing_review']} flagged, gap found={r['gap_found']}, "
            f"unflagged forbidden terms={r['unflagged_forbidden_terms'] or 'none'} "
            f"({r['seconds']}s)"
        )
    RESULTS_DIR.mkdir(exist_ok=True)
    report = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}{'-mock' if args.mock else ''}.json"
    report.write_text(json.dumps({"mock": args.mock, "results": results}, indent=2))
    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed. Report: {report}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
