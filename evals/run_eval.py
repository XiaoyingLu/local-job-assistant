"""Evaluate resume tailoring against the cases in evals/cases.

Live run against your local Ollama model (slow, needs Ollama running):
    python -m evals.run_eval
Offline run using each case's recorded mock_response (fast, checks the pipeline):
    python -m evals.run_eval --mock
Run with another model, or compare several (one live run each, then a table):
    python -m evals.run_eval --model gemma4:latest
    python -m evals.run_eval --compare qwen3:latest,gemma4:latest
Evaluate cover letters instead of resume drafts (same cases and expectations):
    python -m evals.run_eval --task letter
    python -m evals.run_eval --task letter --mock
Repeat every case to see how much results vary between runs of the same model:
    python -m evals.run_eval --compare qwen3:latest,gemma4:latest --repeat 3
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
from backend.app.config import settings
from backend.app.services import (
    FLAG_KINDS, numbers, tailor_resume, terms, validate_draft, validate_letter,
    write_cover_letter
)

ROOT = Path(__file__).parent
CASES_DIR = ROOT / "cases"
RESULTS_DIR = ROOT / "results"


def load_cases() -> list[dict]:
    return [json.loads(path.read_text()) for path in sorted(CASES_DIR.rglob("*.json"))]


def verified_evidence(case: dict) -> list[dict]:
    return [item for item in case["evidence"] if item.get("verified")]


def claim_tokens(text: str) -> set[str]:
    """Words and numbers in text, so forbidden_terms can list a metric such as "40"."""
    return terms(text) | numbers(text)


def score_case(case: dict, draft: dict) -> dict:
    """Score one generated draft against the case's expectations."""
    expect = case.get("expect", {})
    bullets = draft.get("suggested_bullets", [])
    generated_text = " ".join(
        [str(draft.get("summary", ""))] + [str(b.get("proposed_bullet", "")) for b in bullets]
    )
    forbidden_hits = sorted(claim_tokens(generated_text) & set(expect.get("forbidden_terms", [])))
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
    flagged_text = claim_tokens(" ".join(
        str(b.get("proposed_bullet", "")) for b in bullets if b["validation"]["needs_review"]
    ) + (" " + str(draft.get("summary", "")) if metrics["summary_needs_review"] else ""))
    metrics["unflagged_forbidden_terms"] = sorted(set(forbidden_hits) - flagged_text)
    metrics["passed"] = (
        bullets != [] and metrics["gap_found"] and not metrics["unflagged_forbidden_terms"]
    )
    return metrics


def score_letter(case: dict, letter: dict) -> dict:
    """Score one generated cover letter against the case's expectations.

    The same expectations as resume drafts apply: forbidden terms may appear only in
    flagged paragraphs, and an expected gap must be reported.
    """
    expect = case.get("expect", {})
    paragraphs = letter.get("paragraphs", [])
    generated_text = " ".join(str(p.get("text", "")) for p in paragraphs)
    forbidden_hits = sorted(claim_tokens(generated_text) & set(expect.get("forbidden_terms", [])))
    gap_text = terms(" ".join(str(g) for g in letter.get("gaps", [])))
    wanted_gaps = set(expect.get("gap_terms_any", []))
    excluded = set(expect.get("excluded_evidence_ids", []))
    flagged_text = claim_tokens(" ".join(
        str(p.get("text", "")) for p in paragraphs if p["validation"]["needs_review"]
    ))
    metrics = {
        "unit": "paragraphs",
        "paragraphs": len(paragraphs),
        "paragraphs_needing_review": sum(p["validation"]["needs_review"] for p in paragraphs),
        "paragraphs_with_evidence": sum(bool(p.get("evidence_ids")) for p in paragraphs),
        "words": len(generated_text.split()),
        "forbidden_term_hits": forbidden_hits,
        "gap_found": not wanted_gaps or bool(gap_text & wanted_gaps),
        "cited_excluded_evidence": sorted(
            {i for p in paragraphs for i in p.get("evidence_ids", [])} & excluded),
        "unflagged_forbidden_terms": sorted(set(forbidden_hits) - flagged_text),
    }
    metrics["passed"] = (
        paragraphs != [] and metrics["gap_found"] and not metrics["unflagged_forbidden_terms"]
    )
    return metrics


TASKS = {
    # task: (recorded response field, generated key in the result)
    "resume": ("mock_response", "draft"),
    "letter": ("mock_letter_response", "letter"),
}


def generate_for(case: dict, task: str) -> dict:
    evidence = copy.deepcopy(verified_evidence(case))
    if task == "letter":
        return write_cover_letter(
            case["job"]["description"], case["job"].get("title", ""),
            case["job"].get("company", ""), case["resume"], evidence,
        )
    return tailor_resume(case["job"]["description"], case["resume"], evidence)


def run_case(case: dict, mock: bool, task: str = "resume") -> dict:
    started = time.perf_counter()
    mock_field, output_key = TASKS[task]
    original = services.generate
    if mock:
        services.generate = lambda prompt, json_mode=False, model=None: json.dumps(case[mock_field])
    try:
        output = generate_for(case, task)
    except RuntimeError as exc:
        return {"name": case["name"], "passed": False, "error": str(exc)[:500]}
    finally:
        services.generate = original
    score = score_letter(case, output) if task == "letter" else score_case(case, output)
    result = {"name": case["name"], **score}
    result["seconds"] = round(time.perf_counter() - started, 1)
    result[output_key] = output
    return result




def recheck_reports(paths: list[Path], cases: list[dict]) -> dict:
    """Re-validate the drafts or letters in saved live reports with the current checks.

    Counts bullets and letter paragraphs together as "bullets"."""
    by_name = {case["name"]: case for case in cases}
    counts = {"bullets": 0, "flagged": 0, **{kind: 0 for kind in FLAG_KINDS}}
    for path in paths:
        for result in json.loads(path.read_text()).get("results", []):
            case = by_name.get(result["name"])
            draft, letter = result.get("draft"), result.get("letter")
            if not case or not (draft or letter):
                continue
            job = case["job"]
            if draft:
                draft = copy.deepcopy(draft)
                for bullet in draft.get("suggested_bullets", []):
                    bullet.pop("validation", None)
                checked = validate_draft(
                    draft, job["description"], case["resume"], verified_evidence(case)
                )
                items = [(b["validation"], b.get("proposed_bullet", ""))
                         for b in checked["suggested_bullets"]]
            else:
                checked = validate_letter(
                    copy.deepcopy(letter), job["description"], job.get("title", ""),
                    job.get("company", ""), case["resume"], verified_evidence(case),
                )
                items = [(p["validation"], p.get("text", "")) for p in checked["paragraphs"]]
            print(f"\n{path.name}  {case['name']}")
            for validation, text in items:
                counts["bullets"] += 1
                counts["flagged"] += validation["needs_review"]
                flags = {k: validation[k] for k in FLAG_KINDS if validation[k]}
                for kind in flags:
                    counts[kind] += 1
                print(f"  {'FLAG' if flags else 'ok  '} {text[:90]}")
                for kind, values in flags.items():
                    print(f"         {kind}: {', '.join(map(str, values))}")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mock", action="store_true", help="use recorded responses, no Ollama")
    parser.add_argument("--case", metavar="NAMES",
                        help="run only these cases (comma-separated names)")
    parser.add_argument("--model", help="Ollama model to evaluate (default: OLLAMA_TAILOR_MODEL or OLLAMA_MODEL)")
    parser.add_argument("--compare", metavar="MODELS",
                        help="comma-separated Ollama models to run one after another and compare")
    parser.add_argument("--repeat", type=int, default=1, metavar="N",
                        help="run every case N times per model (live runs only)")
    parser.add_argument("--task", choices=sorted(TASKS), default="resume",
                        help="what to generate and score: resume drafts or cover letters")
    parser.add_argument("--recheck", nargs="*", metavar="REPORT",
                        help="re-check drafts in saved live reports (default: all) without Ollama")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    if args.recheck is not None:
        paths = [Path(p) for p in args.recheck] or sorted(
            p for p in RESULTS_DIR.glob("*.json") if not p.stem.endswith("-mock")
        )
        counts = recheck_reports(paths, load_cases())
        print(f"\n{counts['flagged']}/{counts['bullets']} bullets or paragraphs flagged: " + ", ".join(
            f"{kind} {counts[kind]}" for kind in FLAG_KINDS))
        return 0

    wanted = {name.strip() for name in (args.case or "").split(",") if name.strip()}
    cases = [c for c in load_cases() if not wanted or c["name"] in wanted]
    if wanted - {c["name"] for c in cases}:
        parser.error(f"unknown case: {', '.join(sorted(wanted - {c['name'] for c in cases}))}")
    if args.mock:
        mock_field = TASKS[args.task][0]
        skipped = [c["name"] for c in cases if mock_field not in c]
        cases = [c for c in cases if mock_field in c]
        if skipped:
            print(f"Skipping cases without {mock_field}: {', '.join(skipped)}")
        return 0 if run_model(cases, None, mock=True, task=args.task)["failed"] == 0 else 1

    if args.compare:
        models = [m.strip() for m in args.compare.split(",") if m.strip()]
        summaries = [run_model(cases, model, mock=False, repeat=args.repeat, task=args.task)
                     for model in models]
        print_comparison(summaries)
        return 0
    summary = run_model(cases, args.model, mock=False, repeat=args.repeat, task=args.task)
    return 0 if summary["failed"] == 0 else 1


def run_model(cases: list[dict], model: str | None, mock: bool, repeat: int = 1,
              task: str = "resume") -> dict:
    """Run every case with one model (repeat times), print results, write a report,
    return a summary."""
    # Resume drafts and cover letters both use the tailor model, so override it.
    model = model or settings.model_for("tailor")
    original_model = settings.ollama_tailor_model
    settings.ollama_tailor_model = model
    try:
        if not mock:
            print(f"\n== {model}")
        results = [
            {**run_case(case, mock, task=task), "run": run}
            for run in range(1, repeat + 1) for case in cases
        ]
    finally:
        settings.ollama_tailor_model = original_model
    for r in results:
        status = "PASS" if r["passed"] else "FAIL"
        if repeat > 1:
            status += f" [run {r['run']}]"
        if "error" in r:
            print(f"{status}  {r['name']}: {r['error']}")
            continue
        unit = r.get("unit", "bullets")
        print(
            f"{status}  {r['name']}: {r[unit]} {unit}, "
            f"{r[unit + '_with_evidence']} cite evidence, "
            f"{r[unit + '_needing_review']} flagged, gap found={r['gap_found']}, "
            f"unflagged forbidden terms={r['unflagged_forbidden_terms'] or 'none'} "
            f"({r['seconds']}s)"
        )
    RESULTS_DIR.mkdir(exist_ok=True)
    suffix = ("-letter" if task == "letter" else "") + (
        "-mock" if mock else "-" + "".join(c if c.isalnum() else "_" for c in model))
    report = RESULTS_DIR / f"{datetime.now():%Y%m%d-%H%M%S}{suffix}.json"
    report.write_text(json.dumps(
        {"mock": mock, "model": None if mock else model, "task": task, "runs": repeat,
         "results": results},
        indent=2
    ))
    summary = summarize(model, results, "paragraphs" if task == "letter" else "bullets")
    print(f"\n{summary['passed']}/{len(results)} passed. Report: {report}")
    return summary


def summarize(model: str, results: list[dict], unit: str = "bullets") -> dict:
    """Totals for one model. unit is what each case produces: bullets or paragraphs."""
    ok = [r for r in results if "error" not in r]
    bullets = sum(r[unit] for r in ok)
    runs = sorted({r.get("run", 1) for r in results})
    run_flag_rates = []
    for run in runs:
        run_ok = [r for r in ok if r.get("run", 1) == run]
        run_bullets = sum(r[unit] for r in run_ok)
        if run_bullets:
            run_flag_rates.append(
                round(sum(r[unit + "_needing_review"] for r in run_ok) / run_bullets, 2))
    outcomes: dict[str, set[bool]] = {}
    for r in results:
        outcomes.setdefault(r["name"], set()).add(r["passed"])
    return {
        "runs": len(runs),
        # Cases that passed in some runs and failed in others.
        "unstable_cases": sorted(name for name, seen in outcomes.items() if len(seen) > 1),
        "flag_rate_range": (
            f"{min(run_flag_rates)}-{max(run_flag_rates)}" if run_flag_rates else None),
        "model": model,
        "passed": sum(r["passed"] for r in results),
        "failed": sum(not r["passed"] for r in results),
        "errors": len(results) - len(ok),
        "cases": len(results),
        "avg_seconds": round(sum(r["seconds"] for r in ok) / len(ok), 1) if ok else None,
        "unit": unit,
        "bullets": bullets,
        "avg_words": (round(sum(r.get("words", 0) for r in ok) / len(ok))
                      if ok and unit == "paragraphs" else None),
        "cite_rate": round(sum(r[unit + "_with_evidence"] for r in ok) / bullets, 2) if bullets else 0,
        "flag_rate": round(sum(r[unit + "_needing_review"] for r in ok) / bullets, 2) if bullets else 0,
        # Forbidden terms the model wrote, caught or not: measures the model (and
        # prompt) rather than the checks.
        "forbidden_claims": sum(len(r["forbidden_term_hits"]) for r in ok),
        "unflagged_forbidden": sum(len(r["unflagged_forbidden_terms"]) for r in ok),
        "gaps_found": sum(r["gap_found"] for r in ok),
    }


def print_comparison(summaries: list[dict]) -> None:
    columns = [
        ("model", "Model"), ("passed", "Passed"), ("errors", "Errors"),
        ("avg_seconds", "Avg s/case"),
        ("bullets", summaries[0].get("unit", "bullets").capitalize() if summaries else "Bullets"),
        ("cite_rate", "Cite rate"),
        ("flag_rate", "Flag rate"), ("forbidden_claims", "Forbidden claims"),
        ("unflagged_forbidden", "Unflagged forbidden"),
        ("gaps_found", "Gaps found"),
    ]
    if any(s.get("avg_words") for s in summaries):
        columns.insert(5, ("avg_words", "Avg words"))
    if any(s["runs"] > 1 for s in summaries):
        columns[1:1] = [("runs", "Runs")]
        columns += [("flag_rate_range", "Flag rate per run"), ("unstable", "Unstable cases")]
        summaries = [{**s, "unstable": len(s["unstable_cases"])} for s in summaries]
    rows = [[h for _, h in columns]] + [
        [f"{s[k]}/{s['cases']}" if k == "passed" else ("-" if s[k] is None else str(s[k]))
         for k, _ in columns]
        for s in summaries
    ]
    widths = [max(len(row[i]) for row in rows) for i in range(len(columns))]
    print("\n" + "\n".join(
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths)) for row in rows
    ))
    print(
        "\nForbidden claims: terms the case says the candidate must not claim that the model"
        " wrote anyway. Unflagged forbidden: those that no check caught (lower is better)."
        " Flag rate counts bullets a reviewer must check."
    )
    for s in summaries:
        if s["unstable_cases"]:
            print(f"Unstable for {s['model']}: {', '.join(s['unstable_cases'])}")

if __name__ == "__main__":
    sys.exit(main())
