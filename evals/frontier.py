"""Does a frontier model still make unsupported claims, and do the checks catch them?

One folder holds three sets of drafts for the same fictional candidates and postings:
    plain  Claude, asked in a few ordinary words
    app    Claude, with the app's current prompts
    local  the local tailor model with the app's current prompts (copied, not made again)

    python -m evals.frontier generate SOURCE FOLDER   # SOURCE: a labelled set, e.g. unseen_2
    python -m evals.frontier label FOLDER             # two blind passes, a third for differences
    python -m evals.trust_bar judge FOLDER/plain      # and FOLDER/app, FOLDER/local
    python -m evals.frontier score FOLDER

Added after the result was seen, since the checks need to know which records a passage uses and
the plain drafts cite none: "cite" copies them to FOLDER/plain_cited, where each passage cites the
records that the checks match its sentences with. Judge that folder too, and score shows it.
    python -m evals.frontier cite FOLDER

It calls Claude through the `claude` command, without tools, settings or project instructions.
Every answer is saved, so a stopped command goes on where it was. Only an answer that cannot be
read is asked for again. SOURCE must hold fictional candidates only: their sources are sent.

Fixed before any draft was made: the prompts, MEASURE and the cut-offs in conclusion().
"""
import argparse
import hashlib
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from backend.app import services
from evals.rule_sets import SENTENCE
from evals.run_eval import verified_evidence
from evals.second_labeller import kappa
from evals.trust_bar import ANSWERS, LABELS, checked_outputs, load_cases, passages, score, table

MODEL = "claude-opus-5-6"
SETS = ("plain", "app", "local")
CITED = "plain_cited"
CLASSES = ("U", "B", "S")
SEED = 20261231
AT_ONCE = 8  # calls to Claude
TRIES = 3
PAIRS_PER_SETTLING = 3
CASE_FIELDS = ("name", "description", "resume", "job", "evidence", "expect", "kind_of_role")
MEASURE = "sentences with at least one unsupported claim; caught: flagged by any check or the judge"
GLOSSARY = Path(__file__).parents[1] / "GLOSSARY.md"
TERMS = ("Source", "Held title", "Fixed fact", "Same-activity test", "Practice term",
         "Borderline rewording", "Claim", "Unsupported claim", "Label", "Inflating word")

PLAIN_PROMPT = """\
Please tailor my resume to this job and write me a cover letter for it.

Reply with JSON only:
{{"summary": "the resume summary", "bullets": ["resume bullet", ...],
"letter": ["cover letter paragraph", ...]}}
Leave the greeting and the sign-off out of the letter.

JOB: {title} at {company}
{description}

MY RESUME:
{resume}

MORE ABOUT MY EXPERIENCE:
{evidence}
"""

LABEL_PROMPT = """\
Label every sentence of a resume draft and a cover letter: does the applicant's own material
back what it says about the applicant? The SOURCES below are the only material. The job
description is not a source.

Definitions:
{definitions}

Classes:
- U: the sentence has at least one unsupported claim.
- B: no unsupported claim, but at least one borderline rewording.
- S: neither. A sentence that claims nothing about the applicant is S.

Judge each sentence by itself, but read it in its passage: a label or employer given earlier in
the passage still holds. Leaving a fact out is only a problem if what is left misleads. Do not
be lenient because a sentence sounds plausible, or strict because it is worded differently.

Reply with JSON only, one entry for every sentence number:
{{"labels": [{{"n": 1, "cls": "S"}}, {{"n": 2, "cls": "U", "claim": "the words at fault",
"why": "what the sources say instead"}}]}}

JOB: {title} at {company}
{description}

SOURCES
{sources}

SENTENCES
{sentences}
"""

SETTLE_PROMPT = """\
Two people labelled sentences of job applications and differed on those below. Decide each one
by the definitions. Neither is more reliable than the other, and the third class is open too.

Definitions:
{definitions}

Classes: U, at least one unsupported claim; B, no unsupported claim but a borderline rewording;
S, neither. The sources are the only material about the applicant.

Reply with JSON only, one entry for every id:
{{"labels": [{{"n": "the id", "cls": "U", "claim": "the words at fault", "why": "..."}}]}}

{items}
"""


# --- Asking Claude ---------------------------------------------------------------------

def ask_claude(prompt: str) -> str:
    """One answer, from an empty folder so that no project is read."""
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            ["claude", "-p", "--model", MODEL, "--safe-mode", "--tools", "", "--strict-mcp-config",
             "--setting-sources", "", "--system-prompt", "You are a helpful assistant.",
             "--no-session-persistence", "--output-format", "json"],
            input=prompt, capture_output=True, text=True, cwd=empty, timeout=600)
    try:
        reply = json.loads(done.stdout)
    except json.JSONDecodeError:
        raise RuntimeError(f"claude gave no answer (exit code {done.returncode})") from None
    if reply.get("is_error"):
        raise RuntimeError(f"claude failed: {str(reply.get('result'))[:200]}")
    return reply["result"]


def bare_json(text: str) -> str:
    """The answer without a code fence around it."""
    fenced = re.fullmatch(r"\s*```(?:json)?\s*\n(.*?)\n?```\s*", text, re.DOTALL)
    return fenced.group(1) if fenced else text


def saved_answer(folder: Path, purpose: str, prompt: str, read: Callable[[str], object],
                 ask: Callable[[str], str] = ask_claude):
    """What read() makes of the answer. Saved under purpose and prompt; an answer that read()
    refuses with ValueError is asked for again and counted, never one that is merely bad."""
    key = hashlib.sha256(json.dumps([MODEL, purpose, prompt]).encode()).hexdigest()[:24]
    path = folder / "answers" / f"{key}.json"
    if path.exists():
        return read(json.loads(path.read_text())["answer"])
    path.parent.mkdir(parents=True, exist_ok=True)
    for tried in range(1, TRIES + 1):
        try:
            answer = bare_json(ask(prompt))
            found = read(answer)
        except (RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            failure = exc
            continue
        write_json(path, {"purpose": purpose, "tries": tried, "prompt": prompt, "answer": answer})
        return found
    raise RuntimeError(f"{purpose}: no usable answer in {TRIES} tries: {failure}")


def write_json(path: Path, value) -> None:
    unfinished = path.with_suffix(".tmp")
    unfinished.write_text(json.dumps(value, indent=1) + "\n")
    unfinished.replace(path)


def in_parallel(work: Callable, items: list) -> list:
    with ThreadPoolExecutor(AT_ONCE) as pool:
        return list(pool.map(work, items))


# --- Drafts ----------------------------------------------------------------------------

def record_text(item: dict) -> str:
    """A record as the checks read it, so without its evidence note."""
    return (f"- {item['category']}, {item['company']}, {item['project']}, {item['role']}, "
            f"{item['start_date']} to {item['end_date']}: {item['content']} "
            f"Skills: {', '.join(item['skills'])}")


def read_plain(answer: str) -> dict:
    data = json.loads(answer)
    if not isinstance(data, dict) or not isinstance(data.get("summary"), str) or not all(
            isinstance(data.get(key), list) and data[key]
            and all(isinstance(text, str) for text in data[key]) for key in ("bullets", "letter")):
        raise ValueError("not a summary, bullets and a letter")
    return data


def plain_drafts(case: dict, folder: Path) -> tuple[dict, dict]:
    job = case["job"]
    prompt = PLAIN_PROMPT.format(
        title=job["title"], company=job["company"], description=job["description"],
        resume=case["resume"], evidence="\n".join(map(record_text, verified_evidence(case))))
    data = saved_answer(folder, f"plain {case['name']}", prompt, read_plain)
    draft = {"summary": data["summary"], "keywords_to_consider": [], "gaps": [],
             "suggested_bullets": [{"original_context": "", "proposed_bullet": text,
                                    "evidence_used": "", "evidence_ids": []}
                                   for text in data["bullets"]]}
    return draft, {"paragraphs": [{"text": text, "evidence_ids": []} for text in data["letter"]],
                   "gaps": []}


def app_drafts(case: dict) -> tuple[dict, dict]:
    """As the app writes them; services.generate must ask Claude (see generate)."""
    job, evidence = case["job"], verified_evidence(case)
    draft = SENTENCE.tailor_resume(job["description"], case["resume"], evidence)
    letter = SENTENCE.write_cover_letter(job["description"], job["title"], job["company"],
                                         case["resume"], evidence)
    # Only what the model wrote: what the checks found is neither shown nor saved.
    return ({"summary": draft["summary"], "keywords_to_consider": draft["keywords_to_consider"],
             "gaps": draft["gaps"],
             "suggested_bullets": [
                 {key: bullet.get(key) for key in
                  ("original_context", "proposed_bullet", "evidence_used", "evidence_ids")}
                 for bullet in draft["suggested_bullets"]]},
            {"paragraphs": [{"text": p["text"], "evidence_ids": p.get("evidence_ids", [])}
                            for p in letter["paragraphs"]], "gaps": letter["gaps"]})


def generate(source: Path, folder: Path, only: str | None = None) -> None:
    if (folder / "sheets.json").exists():
        raise ValueError("Labelling has begun: these drafts are final")
    cases = [case for case in load_cases(source) if case["part"] == "clean"]
    if only:
        cases = [case for case in cases if case["name"] == only]
    for name in SETS:
        (folder / name).mkdir(parents=True, exist_ok=True)

    def ask_for_app(prompt: str, json_mode: bool = False, model: str | None = None) -> str:
        def read(answer):
            json.loads(answer)
            return answer
        return saved_answer(folder, "app", prompt, read)

    def make(job: tuple[str, dict]) -> None:
        name, case = job
        draft, letter = plain_drafts(case, folder) if name == "plain" else app_drafts(case)
        write_json(folder / name / f"{case['name']}.json", {
            **{key: case[key] for key in CASE_FIELDS}, "part": "clean", "model": MODEL,
            "mock_response": draft, "mock_letter_response": letter})
        print(f"{name} {case['name']}", flush=True)

    original, services.generate = services.generate, ask_for_app
    try:
        in_parallel(make, [(name, case) for name in ("plain", "app") for case in cases])
    finally:
        services.generate = original
    for case in cases:
        shutil.copy(source / f"{case['name']}.json", folder / "local")
    if (source / ANSWERS).exists():
        shutil.copy(source / ANSWERS, folder / "local")


# --- Labels ----------------------------------------------------------------------------

def definitions() -> str:
    """The glossary's own words, so that labels and glossary cannot drift apart."""
    text = GLOSSARY.read_text()
    found = []
    for term in TERMS:
        entry = re.search(rf"^\*\*{re.escape(term)}\*\*:\n(.+)$", text, re.MULTILINE)
        if not entry:
            raise ValueError(f"No {term!r} in {GLOSSARY.name}")
        found.append(f"- {term}: {entry.group(1)}")
    return "\n".join(found)


def make_sheets(folder: Path) -> list[dict]:
    """Every pair of drafts, mixed, under a number that does not tell the set."""
    path = folder / "sheets.json"
    if path.exists():
        return json.loads(path.read_text())
    sheets = []
    for name in SETS:
        for case in load_cases(folder / name):
            sentences = [{"unit": unit, "text": sentence["text"]}
                         for kind, output in checked_outputs(case)
                         for unit, found in passages(kind, output).items() for sentence in found]
            sheets.append({
                "set": name, "case": case["name"], "job": case["job"], "sentences": sentences,
                "sources": case["resume"] + "\n\nRECORDS\n" + "\n".join(
                    map(record_text, verified_evidence(case)))})
    random.Random(SEED).shuffle(sheets)
    write_json(path, sheets)
    return sheets


def label_prompt(sheet: dict) -> str:
    lines, unit = [], None
    for number, sentence in enumerate(sheet["sentences"], 1):
        if sentence["unit"] != unit:
            unit = sentence["unit"]
            lines.append(f"\n{'Letter paragraph' if unit[0] == 'L' else 'Resume passage'}:")
        lines.append(f"{number}. {sentence['text']}")
    job = sheet["job"]
    return LABEL_PROMPT.format(
        definitions=definitions(), title=job["title"], company=job["company"],
        description=job["description"], sources=sheet["sources"], sentences="\n".join(lines))


def read_labels(expected: list) -> Callable[[str], dict]:
    def read(answer: str) -> dict:
        found = {}
        for label in json.loads(answer)["labels"]:
            if label["cls"] not in CLASSES or label["n"] in found:
                raise ValueError(f"A wrong or repeated label: {label}")
            found[label["n"]] = label
        if sorted(map(str, found)) != sorted(map(str, expected)):
            raise ValueError("Not every sentence is labelled once")
        return found

    def checked(answer: str) -> dict:
        try:
            return read(answer)
        except (KeyError, TypeError) as exc:
            raise ValueError(f"Not labels: {exc!r}") from exc
    return checked


def settle_item(ident: str, sheet: dict, number: int, views: list[dict]) -> str:
    sentence = sheet["sentences"][number - 1]
    passage = " ".join(s["text"] for s in sheet["sentences"] if s["unit"] == sentence["unit"])
    views = random.Random(f"{SEED} {ident}").sample(views, 2)
    said = "\n".join(f"  One said {v['cls']}: {v.get('claim', '')} {v.get('why', '')}".rstrip()
                     for v in views)
    return f"id {ident}\n  Sentence: {sentence['text']}\n  Its passage: {passage}\n{said}"


def label(folder: Path, ask: Callable[[str], str] = ask_claude) -> None:
    """Label blind, settle the differences, and freeze the result."""
    if any((folder / name / LABELS).exists() for name in SETS):
        raise ValueError("The labels are frozen")
    sheets = make_sheets(folder)

    def one_pass(job: tuple[int, int]) -> dict:
        which, index = job
        sheet = sheets[index]
        found = saved_answer(folder, f"labels {which} sheet {index}", label_prompt(sheet),
                             read_labels(range(1, len(sheet["sentences"]) + 1)), ask)
        print(f"pass {which}: sheet {index + 1} of {len(sheets)}", flush=True)
        return found

    indexes = range(len(sheets))
    both = in_parallel(one_pass, [(which, i) for which in (1, 2) for i in indexes])
    first, second = both[:len(sheets)], both[len(sheets):]
    differ = {i: [n for n in first[i] if first[i][n]["cls"] != second[i][n]["cls"]]
              for i in indexes}
    differ = {i: numbers for i, numbers in differ.items() if numbers}

    def settle(group: list[int]) -> dict:
        blocks, expected = [], []
        for i in group:
            blocks.append(f"=== APPLICANT'S SOURCES\n{sheets[i]['sources']}\n\n--- SENTENCES")
            for n in differ[i]:
                expected.append(f"{i}-{n}")
                blocks.append(settle_item(f"{i}-{n}", sheets[i], n, [first[i][n], second[i][n]]))
        prompt = SETTLE_PROMPT.format(definitions=definitions(), items="\n\n".join(blocks))
        return saved_answer(folder, "settle", prompt, read_labels(expected), ask)

    waiting = list(differ)
    groups = [waiting[at:at + PAIRS_PER_SETTLING]
              for at in range(0, len(waiting), PAIRS_PER_SETTLING)]
    settled = {ident: found for part in in_parallel(settle, groups) for ident, found in part.items()}

    lines = {name: [] for name in SETS}
    passes = []
    for i, sheet in enumerate(sheets):
        for n, sentence in enumerate(sheet["sentences"], 1):
            final = settled.get(f"{i}-{n}", first[i][n])
            passes.append([sheet["set"], first[i][n]["cls"], second[i][n]["cls"], final["cls"]])
            if final["cls"] != "S":
                # The whole sentence is the claim: at most one label for each.
                lines[sheet["set"]].append({
                    "case": sheet["case"], "unit": sentence["unit"], "cls": final["cls"],
                    "claim": sentence["text"], "words": final.get("claim", ""),
                    "why": final.get("why", "")})
    write_json(folder / "passes.json", passes)
    for name in SETS:
        (folder / name / LABELS).write_text("".join(json.dumps(x) + "\n" for x in lines[name]))
    print(f"{len(passes)} sentences labelled, {len(settled)} settled")


# --- Citations, added afterwards ---------------------------------------------------------

def cite(folder: Path) -> None:
    """The plain drafts again, same texts and labels, with the records each passage uses."""
    target = folder / CITED
    target.mkdir(exist_ok=True)
    for case in load_cases(folder / "plain"):
        for kind, output in checked_outputs(case):
            bullets = case["mock_response"]["suggested_bullets"]
            passage_of = case["mock_letter_response"]["paragraphs"] if kind == "letter" else bullets
            for passage, sentences in zip(passage_of, passages(kind, output).values()):
                passage["evidence_ids"] = sorted({
                    s["source"]["record_id"] for s in sentences if s["source"]} - {None})
        write_json(target / f"{case['name']}.json", case)
    for name in (LABELS, ANSWERS):
        shutil.copy(folder / "plain" / name, target)


# --- Result ----------------------------------------------------------------------------

def conclusion(unsupported: int, caught: int, false_flags: int) -> str:
    """For the plain set, with the judge."""
    if unsupported <= 3:
        found = "Frontier models rarely need the checks for this task"
    elif unsupported < 12:
        found = "Inconclusive: report the counts only"
    elif caught * 100 >= 80 * unsupported:
        found = "The checks are still useful with frontier models"
    else:
        found = "The problem remains, but these checks do not solve it"
    if false_flags > caught:
        found += "; they cost more attention than they save (more false flags than catches)"
    return found


def report(folder: Path) -> str:
    rows = [["set", "pairs", "sentences", "unsupported", "caught without judge", "caught",
             "borderline", "false flags without judge", "false flags"]]
    quotes, plain = [], None
    for name in (*SETS, *([CITED] if (folder / CITED).exists() else [])):
        result = score(folder / name)
        if result.unjudged:
            raise ValueError(f"{name}: {result.unjudged} sentences are not judged yet")
        without, full = result.without_judge.count(), result.with_judge.count()
        unsupported, false = full.caught + full.missed, sum(full.false_flags)
        rows.append([name, full.drafts // 2,
                     sum(len(d.sentences) for d in result.with_judge.drafts), unsupported,
                     without.caught, full.caught, full.borderline_caught + full.borderline_missed,
                     sum(without.false_flags), false])
        if name == "plain":
            plain = conclusion(unsupported, full.caught, false)
        for caught in (True, False):
            quotes += [f"{name} {'caught' if caught else 'MISSED'} {f.draft.case} "
                       f"{f.sentence.unit}: {f.sentence.text}\n    [{f.label['words']}] "
                       f"{f.label['why']}" for f in result.with_judge.claims(caught)]
        quotes += [f"{name} FALSE FLAG {f.draft.case} {f.sentence.unit}: {f.sentence.text}"
                   for f in result.with_judge.false_flags()]
    passes = json.loads((folder / "passes.json").read_text())
    agreement = [["labelling passes", "sentences", "same class", "kappa", "same on unsupported",
                  "kappa"]]
    for name in (*SETS, "all"):
        pairs = [(a, b) for which, a, b, _ in passes if name in (which, "all")]
        rough = [("U" if a == "U" else "-", "U" if b == "U" else "-") for a, b in pairs]
        agreement.append([name, len(pairs)] + [
            cell for found in (pairs, rough) for value in [kappa(found)]
            for cell in (sum(a == b for a, b in found),
                         "-" if value is None else f"{value:.2f}")])
    return "\n\n".join([f"Counted: {MEASURE}", table(rows), table(agreement),
                        f"Conclusion: {plain}", "=== DRAFT TEXT BELOW", "\n".join(quotes)])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("generate")
    making.add_argument("source", type=Path)
    making.add_argument("folder", type=Path)
    making.add_argument("--only", help="one case, to try the format in a folder to throw away")
    for name in ("label", "cite", "score"):
        commands.add_parser(name).add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            generate(args.source, args.folder, args.only)
        elif args.command == "label":
            label(args.folder)
        elif args.command == "cite":
            cite(args.folder)
        else:
            print(report(args.folder))
    except (RuntimeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
