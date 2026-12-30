"""Make checklists for fictional candidates and score them against labels.

Ask the model, and save every answer in the folder (slow, needs Ollama; stop it at any time and
run it again to go on):
    python -m evals.fit_test run evals/cases/private/my_fit --database robin.sqlite3 [--jobs 1 2]
Count (no model needed):
    python -m evals.fit_test score evals/cases/private/my_fit [--details]

docs/evaluation.md describes labels.jsonl. --details quotes postings and sources: keep it local.
"""
import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path
from backend.app import fit
from backend.app.config import settings
from backend.app.db import connect
from backend.app.main import load_all_sources
from evals.trust_bar import using_database, wait_for_others

LABELS, RESULTS, ANSWERS = "labels.jsonl", "results", "answers"
LABELLED = ("shown", "related", "not_shown", "check")
OVERLAP = 0.5  # of the shorter quote, for a result to be about a label


# --- Running ---------------------------------------------------------------------------

class SavingModel(fit.Model):
    """The model, with every answer kept in a folder under its whole request."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.seconds, self.calls = 0.0, 0
        folder.mkdir(parents=True, exist_ok=True)

    def chat(self, prompt: str, options: dict, **request) -> dict:
        key = json.dumps([settings.model_for("tailor"), prompt, options, request], sort_keys=True)
        path = self.folder / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"
        if not path.exists():
            wait_for_others()
            start = time.monotonic()
            reply = super().chat(prompt, options, **request)
            unfinished = path.with_suffix(".tmp")
            unfinished.write_text(json.dumps(
                {"reply": {name: reply[name] for name in ("message", "logprobs") if name in reply},
                 "seconds": round(time.monotonic() - start, 1)}))
            unfinished.replace(path)
        saved = json.loads(path.read_text())
        self.seconds += saved["seconds"]
        self.calls += 1
        return saved["reply"]


def run(folder: Path, database: Path, only: list[int] | None) -> None:
    if not database.is_file():
        raise ValueError(f"No database at {database}")
    if database.resolve() == Path(settings.database_path).resolve():
        raise ValueError("This is the app's own database: use a separate one for the candidate")
    with using_database(database):
        with connect() as conn:
            jobs = [dict(row) for row in conn.execute("SELECT * FROM jobs ORDER BY id")]
        for job in jobs:
            if only and job["id"] not in only:
                continue
            model = SavingModel(folder / ANSWERS)
            resume_text, evidence = load_all_sources(job)
            found = fit.make_checklist(job["description"], resume_text, evidence, model)
            (folder / RESULTS).mkdir(exist_ok=True)
            (folder / RESULTS / f"{database.stem}-{job['id']}.json").write_text(json.dumps(
                {"candidate": database.stem, "job": job["id"], "posting": fit.flat(job["description"]),
                 "seconds": round(model.seconds, 1), "requirements": found["requirements"]}, indent=1))
            print(f"{database.stem}-{job['id']}: {len(found['requirements'])} requirements, "
                  f"{model.calls} calls, {model.seconds:.0f} s", flush=True)


# --- Scoring ---------------------------------------------------------------------------

def span(words: str, posting: str) -> tuple[int, int]:
    words = fit.flat(words)
    if posting.count(words) == 0:
        raise ValueError(f"Not in the posting: {words[:80]}")
    start = posting.index(words)
    return start, start + len(words)


def about(label: dict, item: dict, posting: str) -> bool:
    a, b = span(label["words"], posting), span(item["words"], posting)
    shared = min(a[1], b[1]) - max(a[0], b[0])
    return shared >= OVERLAP * min(a[1] - a[0], b[1] - b[0])


def right_lines(label: dict, item: dict) -> bool:
    return any(quote in line["text"] for quote in label["lines"] for line in item["lines"])


def score_pair(pair: dict, labels: list[dict]) -> dict:
    """The counts of one candidate and job, and every error in words."""
    posting, items = pair["posting"], pair["requirements"]
    counts, errors = Counter(), []

    def error(kind, words, lines=()):
        counts[kind] += 1
        errors.append((kind, words, " | ".join(line["text"][:80] for line in lines)))

    for label in labels:
        if label.get("optional"):
            continue
        found = [item for item in items if about(label, item, posting)]
        counts["labelled"] += 1
        if not found:
            error("left_out", label["words"])
        elif set(label["results"]) <= {"shown", "related"}:
            counts["backed"] += 1
            if not any(right_lines(label, item) for item in found):
                error("no_right_line", label["words"], [x for item in found for x in item["lines"]])
    for item in items:
        own = [label for label in labels if about(label, item, posting)]
        counts["requirements"] += 1
        if not own:
            error("not_a_requirement", item["words"])
        if item["lines"]:
            counts["with_lines"] += 1
            if not any(right_lines(label, item) for label in own):
                error("only_wrong_lines", item["words"], item["lines"])
    return {"counts": counts, "errors": errors}


def load_labels(folder: Path) -> list[dict]:
    labels = [json.loads(line) for line in (folder / LABELS).read_text().splitlines() if line]
    for label in labels:
        if not label["results"] or not set(label["results"]) <= set(LABELLED):
            raise ValueError(f"Unknown result: {label}")
        if "shown" in label["results"] and not label["lines"]:
            raise ValueError(f"No line for: {label['words']}")
    return labels


def score(folder: Path, details: bool = False) -> bool:
    labels, total, seconds = load_labels(folder), Counter(), []
    pairs = [json.loads(path.read_text()) for path in sorted((folder / RESULTS).glob("*.json"))]
    wanted = {(label["candidate"], label["job"]) for label in labels}
    missing = wanted - {(pair["candidate"], pair["job"]) for pair in pairs}
    for pair in pairs:
        scored = score_pair(pair, [label for label in labels if (
            label["candidate"], label["job"]) == (pair["candidate"], pair["job"])])
        total += scored["counts"]
        seconds.append(pair["seconds"])
        if details:
            print(f"\n{pair['candidate']}-{pair['job']}")
            for kind, words, detail in scored["errors"]:
                print(f"  {kind}: {words[:110]}\n      {detail}")
    if details:
        print("\nThe lines above quote private material: KEEP LOCAL\n")
    def share(part: int, whole: int) -> str:
        return f"{part} of {whole} ({part / whole if whole else 0:.0%})"

    right = total["with_lines"] - total["only_wrong_lines"]
    print(f"{len(pairs)} pairs, {total['requirements']} requirements, "
          f"{sum(seconds) / max(len(seconds), 1):.0f} s per job on average")
    print(f"Left out: {share(total['left_out'], total['labelled'])} labelled requirements")
    print(f"No requirement: {share(total['not_a_requirement'], total['requirements'])} listed")
    print(f"Suggestions with a right line: {share(right, total['with_lines'])}")
    print(f"Requirements the sources back, without a right line: "
          f"{share(total['no_right_line'], total['backed'])}")
    if missing:
        print(f"NOT COMPLETE: no result for {len(missing)} pairs")
    return not missing


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    running = commands.add_parser("run")
    running.add_argument("folder", type=Path)
    running.add_argument("--database", type=Path, required=True)
    running.add_argument("--jobs", type=int, nargs="*")
    scoring = commands.add_parser("score")
    scoring.add_argument("folder", type=Path)
    scoring.add_argument("--details", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            run(args.folder, args.database, args.jobs)
            return 0
        return 0 if score(args.folder, args.details) else 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
