"""Capture eval cases from your own data: generate live drafts and letters for a saved
job with your resume and verified evidence, and save each as an anonymised private case.

    python -m evals.capture --job 3 --name platform-acme
    python -m evals.capture --job 3 --name platform-acme --task letter --repeat 2 \\
        --forbid terraform,led --allow designed --gap terraform

Cases go to evals/cases/private/ (git-ignored). Each holds the generated output as
mock_response / mock_letter_response, so `python -m evals.run_eval --recheck`
re-checks it with the current checks, and labels it with --forbid (words you must
not be credited with: missing one is a miss) and --allow (words that are accurate
for you: flagging one is a false flag). Edit expect.forbidden_terms and
expect.allowed_terms in the file to label more words after reading the recheck.
The job's kind of role decides which prompts and checks are used; --rules overrides it.
Confirmed words from the app are not applied, so every raw flag is visible.
"""
import argparse
import re
import sys
from backend.app.config import settings
from backend.app.db import connect, init_db
from backend.app.eval_capture import build_eval_case, write_case
from backend.app.main import (
    fetch_job, load_positions, load_profile, load_sources, serialize_experience
)
from backend.app.rule_sets import RULE_SETS, rules_for
from backend.app.services import FLAG_KINDS


def words(value: str) -> list[str]:
    return [w.strip() for w in (value or "").split(",") if w.strip()]


def print_flags(items) -> None:
    for validation, text in items:
        flags = {k: validation[k] for k in FLAG_KINDS if validation.get(k)}
        print(f"  {'FLAG' if flags else 'ok  '} {text[:100]}")
        for kind, values in flags.items():
            print(f"         {kind}: {', '.join(map(str, values))}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", type=int, required=True, help="id of a saved job")
    parser.add_argument("--name", required=True, help="case name (letters, digits, - and _)")
    parser.add_argument("--task", choices=("resume", "letter", "both"), default="both")
    parser.add_argument("--repeat", type=int, default=1, metavar="N",
                        help="generate N times and save <name>-1 ... <name>-N")
    parser.add_argument("--forbid", default="", help="comma-separated forbidden terms")
    parser.add_argument("--allow", default="", help="comma-separated accurate words")
    parser.add_argument("--gap", default="", help="comma-separated expected gap words")
    parser.add_argument("--rules", choices=sorted(RULE_SETS),
                        help="named prompts and checks (default: those of the job's kind of role)")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,80}", args.name):
        parser.error("--name: 3-80 letters, digits, - or _")
    init_db()
    job = fetch_job(args.job)
    if not args.rules and not job["kind_of_role"]:
        parser.error("this job has no kind of role: choose one in the app, or pass --rules")
    rules = RULE_SETS[args.rules] if args.rules else rules_for(job["kind_of_role"])
    resume_text, verified, _ = load_sources(job["description"])
    with connect() as conn:
        rows = conn.execute("SELECT * FROM experience_items ORDER BY id").fetchall()
    evidence = [serialize_experience(row) for row in rows]
    print(f"Job #{args.job} {job['title']}: {len(verified)} verified record(s), "
          f"model {settings.model_for('tailor')}")
    for run in range(1, args.repeat + 1):
        name = args.name if args.repeat == 1 else f"{args.name}-{run}"
        draft = letter = None
        try:
            if args.task in ("resume", "both"):
                draft = rules.tailor_resume(job["description"], resume_text, verified)
                print(f"\n{name} draft")
                print_flags([(b["validation"], b["proposed_bullet"])
                             for b in draft["suggested_bullets"]]
                            + [(draft["summary_validation"], "[summary] " + draft["summary"])])
            if args.task in ("letter", "both"):
                letter = rules.write_cover_letter(
                    job["description"], job["title"], job["company"] or "", resume_text,
                    verified)
                print(f"\n{name} letter")
                print_flags([(p["validation"], p["text"]) for p in letter["paragraphs"]])
        except RuntimeError as exc:
            print(f"{name}: generation failed: {str(exc)[:300]}")
            if not (draft or letter):
                continue
        case, warnings = build_eval_case(
            name, job, resume_text, evidence, load_profile(), load_positions(),
            draft=draft, letter=letter, forbidden_terms=words(args.forbid),
            gap_terms=words(args.gap), allowed_terms=words(args.allow),
            supplied_ids={item["id"] for item in verified})
        try:
            path = write_case(case, settings.eval_private_dir)
        except FileExistsError as exc:
            print(exc)
            return 1
        print(f"Saved {path}")
        for warning in warnings:
            print(f"Warning: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
