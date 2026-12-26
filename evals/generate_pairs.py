"""Generate a resume draft and a letter for every posting in a candidate's own database, from
the app's first prompts and from the current ones, for scoring against the trust bar (evals/trust_bar.py).

    python -m evals.generate_pairs evals/cases/private/my_set --database robin.sqlite3

"--part clean" makes only the drafts from the current prompts.

The database holds one fictional candidate and the postings, saved with the app; never use
your own. Each draft is saved at once: stop at any time and run it again to go on. It waits
while another program uses Ollama. What the checks find is neither shown nor saved, so that
these stay test drafts (GLOSSARY.md).
"""
import argparse
import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from backend.app import services
from backend.app.config import settings
from backend.app.db import connect
from backend.app.eval_capture import build_eval_case
from backend.app.main import load_positions, load_profile, load_sources
from evals.rule_sets import ORIGINAL, SENTENCE, RuleSet
from evals.trust_bar import (DRAFTS, SCORED_ROLES, refuse_mixed_roles, using_database,
                             wait_for_others)

# Part of the trust bar's set: the prompts its drafts come from.
PART_RULES = {"natural": ORIGINAL, "clean": SENTENCE}


@contextmanager
def waiting_for_others() -> Iterator[None]:
    """Before every request, wait until no other program uses Ollama. Both sets of prompts
    send theirs through services.generate."""
    original = services.generate

    def generate(*args, **kwargs):
        wait_for_others()
        return original(*args, **kwargs)
    services.generate = generate
    try:
        yield
    finally:
        services.generate = original


def write_draft(kind: str, rules: RuleSet, job: dict, resume_text: str,
                evidence: list[dict]) -> dict:
    if kind == "resume":
        return rules.tailor_resume(job["description"], resume_text, evidence)
    letter = rules.write_cover_letter(job["description"], job["title"], job["company"] or "",
                                      resume_text, evidence)
    # The app keeps the short letter then. Here a lost connection must not decide the length.
    if letter["length"].get("expand_note", "").startswith("Could not lengthen"):
        raise RuntimeError("Could not lengthen the letter")
    return letter


def generate_case(path: Path, job: dict, part: str, report: Callable[[str], None]) -> bool:
    """Generate the drafts that the case at path does not have yet. False if one failed."""
    resume_text, evidence, _ = load_sources(job["description"], used_ids=set())

    def build(**drafts) -> dict:
        case, warnings = build_eval_case(path.stem, job, resume_text, evidence, load_profile(),
                                         load_positions(), **drafts)
        for warning in warnings:
            report(f"Warning: {warning}")
        return {**case, "part": part, "kind_of_role": job["kind_of_role"],
                "model": settings.model_for("tailor")}

    case = build()
    if path.exists():
        saved = json.loads(path.read_text())
        if {k: v for k, v in saved.items() if k not in DRAFTS.values()} != case:
            raise ValueError(f"{path.name} was made from other sources, another posting or "
                             "another model: move it away to generate it again")
        case = saved
    complete = True
    for kind, field in DRAFTS.items():
        if field in case:
            continue
        report(f"{path.stem}: {kind}")
        try:
            draft = write_draft(kind, PART_RULES[part], job, resume_text, evidence)
        except RuntimeError as exc:
            # The rest of the message may quote the draft.
            report(f"{path.stem}: {kind} failed: {str(exc).split(':')[0]}")
            complete = False
            continue
        case[field] = build(**{"draft" if kind == "resume" else "letter": draft})[field]
        # Never leave half a file when stopped.
        unfinished = path.with_suffix(".tmp")
        unfinished.write_text(json.dumps(case, indent=2) + "\n")
        unfinished.replace(path)
    return complete


def generate_pairs(folder: Path, database: Path, parts: list[str]) -> bool:
    """Every pair for the candidate in a database. False if a draft failed."""
    if not database.is_file():
        raise ValueError(f"No database at {database}")
    if database.resolve() == Path(settings.database_path).resolve():
        raise ValueError("This is the app's own database: use a separate one for the candidate")
    folder.mkdir(parents=True, exist_ok=True)
    with using_database(database), waiting_for_others():
        with connect() as conn:
            jobs = [dict(row) for row in conn.execute("SELECT * FROM jobs ORDER BY id")]
        jobs = [job for job in jobs if job["kind_of_role"] in SCORED_ROLES]
        if not jobs:
            raise ValueError(f"No jobs in {database} of kind {' or '.join(SCORED_ROLES)}")
        refuse_mixed_roles(job["kind_of_role"] for job in jobs)
        results = [generate_case(folder / f"{database.stem}-{job['id']}-{part}.json", job, part,
                                 lambda line: print(line, flush=True))
                   for job in jobs for part in parts]
    print(f"{sum(results)} of {len(results)} pairs complete")
    return all(results)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="where the cases go, in evals/cases/private/")
    parser.add_argument("--database", type=Path, required=True,
                        help="the fictional candidate's database")
    parser.add_argument("--part", choices=PART_RULES,
                        help="make only this part: natural is the first prompts, clean the "
                             "current ones (default: both)")
    args = parser.parse_args(argv)
    try:
        return 0 if generate_pairs(
            args.folder, args.database, [args.part] if args.part else list(PART_RULES)) else 1
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
