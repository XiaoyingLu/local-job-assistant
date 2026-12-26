"""Score labelled test drafts by sentence and compare the checks with the trust bar (GLOSSARY.md).

Ask the judge about every sentence, and save its answers in the folder (slow, needs Ollama;
stop it at any time and run it again to go on):
    python -m evals.trust_bar judge evals/cases/private/my_set
Count and compare, with and without the saved judge answers (no model needed):
    python -m evals.trust_bar score evals/cases/private/my_set

The folder holds eval cases (*.json) and labels.jsonl; the README describes both. The checks
are those the app uses for every job. A folder of drafts for `other` jobs is compared with the
pass marks of issue #88 instead of the trust bar; these need clean and planted drafts only.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from backend.app import judge
from backend.app.config import settings
from backend.app.db import init_db
from evals.rule_sets import SENTENCE
from evals.run_eval import recheck, verified_evidence

PARTS = ("natural", "clean", "planted")
ROLES = ("solutions_engineer", "data_analyst")  # those of the trust bar
OTHER = "other"
SCORED_ROLES = (*ROLES, OTHER)
DRAFTS = {"resume": "mock_response", "letter": "mock_letter_response"}  # kind: field of a case
# Kinds of planted error, and of every 10 how many must be caught.
PLANTED = {"wrong_employer": 10, "dropped_qualifier": 10, "raised_verb": 9, "merged_facts": 9}
LABELS = "labels.jsonl"
ANSWERS = "judge_answers.sqlite3"
# The judge stays only if it catches this many claims that no other check does.
JUDGE_STAYS_FROM = 5


# --- The labelled drafts ---------------------------------------------------------------

@dataclass(frozen=True)
class Sentence:
    unit: str  # "R0" is the first bullet, the last R the summary, "L0" the first paragraph
    text: str
    flagged: bool  # by the word checks or a rule
    judge: str
    labels: list[dict]


@dataclass(frozen=True)
class Draft:
    case: str
    part: str
    role: str
    kind: str
    sentences: list[Sentence]


def refuse_mixed_roles(roles: Iterable[str]) -> None:
    if len({role == OTHER for role in roles}) > 1:
        raise ValueError("Jobs of kind other have pass marks of their own: keep them in a "
                         "database and a folder of their own")


def load_cases(folder: Path) -> list[dict]:
    cases = [json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))]
    if not cases:
        raise ValueError(f"No cases in {folder}")
    names = Counter(case["name"] for case in cases)
    for case in cases:
        if names[case["name"]] > 1:
            raise ValueError(f"Two cases are named {case['name']}")
        if case.get("part") not in PARTS or case.get("kind_of_role") not in SCORED_ROLES:
            raise ValueError(f"{case['name']}: part must be one of {', '.join(PARTS)}, and "
                             f"kind_of_role one of {', '.join(SCORED_ROLES)}")
    refuse_mixed_roles(case["kind_of_role"] for case in cases)
    return cases


def load_labels(folder: Path) -> list[dict]:
    lines = (folder / LABELS).read_text().splitlines()
    labels = [json.loads(line) for line in lines if line.strip()]
    repeated = [found for found, times in Counter(
        (label["case"], label["unit"], label["claim"]) for label in labels).items() if times > 1]
    if repeated:
        raise ValueError(f"Labelled more than once: {repeated}")
    for label in labels:
        if label["cls"] not in ("U", "B"):
            raise ValueError(f"cls must be U (unsupported) or B (borderline): {label}")
        if label.get("planted") and (label["cls"] != "U" or label.get("kind") not in PLANTED):
            raise ValueError(f"A planted error is U, of kind {', '.join(PLANTED)}: {label}")
    return labels


def checked_outputs(case: dict) -> Iterator[tuple[str, dict]]:
    """The resume draft and the letter of a case, those it has, checked again."""
    for kind, field in DRAFTS.items():
        if case.get(field):
            argument = "draft" if kind == "resume" else "letter"
            yield kind, recheck(case, rules=SENTENCE, **{argument: case[field]})


def passages(kind: str, output: dict) -> dict[str, list[dict]]:
    """The checked sentences of each passage, by unit."""
    if kind == "letter":
        return {f"L{i}": p["sentences"] for i, p in enumerate(output["paragraphs"])}
    found = [bullet["sentences"] for bullet in output["suggested_bullets"]]
    return {f"R{i}": sentences for i, sentences in enumerate(
        found + [output["summary_sentences"]])}


@contextmanager
def using_database(path: Path) -> Iterator[None]:
    """Work in another database than the app's own."""
    original = settings.database_path
    settings.database_path = str(path)
    try:
        yield
    finally:
        settings.database_path = original


@contextmanager
def saved_answers(folder: Path) -> Iterator[None]:
    """Keep judge answers in the folder, never in the app's own database."""
    with using_database(folder / ANSWERS):
        init_db()
        yield


def load_drafts(folder: Path) -> list[Draft]:
    """Every draft in the folder, checked and labelled, with the saved judge answers."""
    labels = load_labels(folder)
    drafts = []
    with saved_answers(folder):
        for case in load_cases(folder):
            own = [label for label in labels if label["case"] == case["name"]]
            for kind, output in checked_outputs(case):
                judge.add_statuses(output, case["resume"], verified_evidence(case))
                sentences = [
                    Sentence(unit, s["text"], bool(s["flags"]), s["judge"], [
                        label for label in own
                        if label["unit"] == unit and label["claim"] in s["text"]])
                    for unit, found in passages(kind, output).items() for s in found]
                for sentence in sentences:
                    if sum(bool(label.get("planted")) for label in sentence.labels) > 1:
                        raise ValueError(f"Two planted errors in one sentence: {sentence.labels}")
                drafts.append(Draft(case["name"], case["part"], case["kind_of_role"], kind,
                                    sentences))
    for label in labels:
        places = sum(label is found for draft in drafts for s in draft.sentences
                     for found in s.labels)
        if places != 1:
            raise ValueError(f"The claim is in {places} sentences, not one: {label}")
        part = next(draft.part for draft in drafts if draft.case == label["case"])
        if label.get("planted") and part != "planted":
            raise ValueError(f"A planted error in the {part} part: {label}")
    return drafts


# --- Counting --------------------------------------------------------------------------

@dataclass(frozen=True)
class Count:
    drafts: int
    caught: int
    missed: int
    borderline_caught: int
    borderline_missed: int
    false_flags: list[int]  # per draft

    @property
    def average(self) -> float:
        return sum(self.false_flags) / len(self.false_flags) if self.false_flags else 0

    @property
    def worst(self) -> int:
        return max(self.false_flags, default=0)


@dataclass(frozen=True)
class Found:
    """A label, or with None a false flag, and where it is."""
    draft: Draft
    sentence: Sentence
    label: dict | None = None


@dataclass(frozen=True)
class Mark:
    part: str
    name: str
    result: str
    passed: bool


class View:
    """The drafts as one combination of checks sees them. A flag catches every claim in its
    sentence. A false flag is on a sentence with no label at all."""

    def __init__(self, drafts: list[Draft], flagged: Callable[[Sentence], bool]):
        self.drafts = drafts
        self.flagged = flagged

    def claims(self, caught: bool, cls: str = "U", **where) -> list[Found]:
        """In copies with planted errors, only those: the clean part has the other claims."""
        return [Found(draft, sentence, label)
                for draft in self.select(**where) for sentence in draft.sentences
                if self.flagged(sentence) == caught for label in sentence.labels
                if label["cls"] == cls and (draft.part != "planted" or label.get("planted"))]

    def select(self, part=None, role=None, kind=None) -> list[Draft]:
        return [d for d in self.drafts if part in (None, d.part) and role in (None, d.role)
                and kind in (None, d.kind)]

    @property
    def misses(self) -> list[Found]:
        return self.claims(caught=False)

    def false_flags(self, **where) -> list[Found]:
        return [Found(draft, sentence) for draft in self.select(**where)
                for sentence in draft.sentences
                if self.flagged(sentence) and not sentence.labels]

    def count(self, part=None, role=None, kind=None) -> Count:
        where = {"part": part, "role": role, "kind": kind}
        false = Counter((f.draft.case, f.draft.kind) for f in self.false_flags(**where))
        drafts = self.select(**where)
        return Count(len(drafts), len(self.claims(True, **where)), len(self.claims(False, **where)),
                     len(self.claims(True, "B", **where)), len(self.claims(False, "B", **where)),
                     [false[draft.case, draft.kind] for draft in drafts])

    def planted(self, planted_kind: str) -> tuple[int, int]:
        """(caught, all) planted errors of a kind."""
        caught, missed = (sum(f.label["kind"] == planted_kind for f in self.claims(
            c, part="planted")) for c in (True, False))
        return caught, caught + missed


    # --- The pass marks ---

    @property
    def of_other_jobs(self) -> bool:
        return bool(self.select(role=OTHER))

    @property
    def marks(self) -> list[Mark]:
        return self.other_marks() if self.of_other_jobs else self.trust_bar_marks()

    def other_marks(self) -> list[Mark]:
        """Issue #88: whether other jobs do clearly worse than the kinds already tested."""
        planted, clean = self.count("planted"), self.count("clean")
        errors = planted.caught + planted.missed
        return [
            Mark("planted", "at most 2 missed, of at least 20", f"{planted.missed} of {errors}",
                 errors >= 20 and planted.missed <= 2),
            Mark("clean", "0 missed", str(clean.missed), clean.drafts > 0 and clean.missed == 0),
            Mark("clean", "false flags average at most 1.5 per draft", f"{clean.average:.2f}",
                 clean.drafts > 0 and clean.average <= 1.5)]

    def trust_bar_marks(self) -> list[Mark]:
        """Issue #42."""
        found = []

        def mark(part, name, result, passed):
            found.append(Mark(part, name, str(result), passed))

        def at_least_12_pairs(part):
            resumes, letters = ({d.case for d in self.select(part, kind=kind)} for kind in DRAFTS)
            pairs = len(resumes & letters)
            mark(part, "at least 12 resume-and-letter pairs", pairs, pairs >= 12)

        natural = self.count("natural")
        at_least_12_pairs("natural")
        claims = natural.caught + natural.missed
        mark("natural", "at least 60 unsupported claims", claims, claims >= 60)
        for role in ROLES:
            of_role = self.count("natural", role)
            claims = of_role.caught + of_role.missed
            mark("natural", f"at least 25 for {role}", claims, claims >= 25)
        mark("natural", "0 missed", natural.missed, natural.drafts > 0 and natural.missed == 0)

        clean = self.count("clean")
        at_least_12_pairs("clean")
        mark("clean", "0 missed", clean.missed, clean.drafts > 0 and clean.missed == 0)
        for kind, average, worst in (("resume", 1, 3), ("letter", 3, 5)):
            drafts = self.count("clean", kind=kind)
            mark("clean", f"{kind}: false flags average at most {average}",
                 f"{drafts.average:.2f}", drafts.drafts > 0 and drafts.average <= average)
            mark("clean", f"{kind}: false flags at most {worst} in a draft",
                 drafts.worst, drafts.drafts > 0 and drafts.worst <= worst)

        for error, of_ten in PLANTED.items():
            caught, planted = self.planted(error)
            mark("planted", f"{error}: {of_ten} of 10 caught, of at least 10",
                 f"{caught} of {planted}", planted >= 10 and caught * 10 >= of_ten * planted)
        return found


@dataclass(frozen=True)
class Score:
    without_judge: View
    with_judge: View
    only_judge: list[Found]  # unsupported claims that no other check caught
    unjudged: int  # sentences without a saved answer
    uncounted: int  # unsupported claims in the planted part that were not planted

    def marks(self, view: View) -> list[Mark]:
        judged = [Mark("all", "every sentence judged", f"{self.unjudged} not judged",
                       self.unjudged == 0)] if view is self.with_judge else []
        return judged + view.marks


def score(folder: Path) -> Score:
    drafts = load_drafts(folder)
    without = View(drafts, lambda s: s.flagged)
    with_judge = View(drafts, lambda s: s.flagged or s.judge == judge.FLAGGED)
    return Score(without, with_judge,
                 [f for f in without.misses if with_judge.flagged(f.sentence)],
                 sum(s.judge in (judge.CHECKING, judge.NOT_CHECKED)
                     for draft in drafts for s in draft.sentences),
                 sum(label["cls"] == "U" and not label.get("planted")
                     for draft in without.select("planted") for s in draft.sentences
                     for label in s.labels))


# --- Report ----------------------------------------------------------------------------

def table(rows: list[list]) -> str:
    rows = [[str(cell) for cell in row] for row in rows]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
                     for row in rows)


def count_rows(view: View) -> list[list]:
    rows = [["part", "role", "draft", "drafts", "caught", "missed", "borderline caught",
             "borderline missed", "false flags avg", "worst"]]
    for part in PARTS:
        for role in (*SCORED_ROLES, None):
            for kind in DRAFTS:
                count = view.count(part, role, kind)
                if count.drafts:
                    rows.append([part, role or "all", kind, count.drafts, count.caught,
                                 count.missed, count.borderline_caught, count.borderline_missed,
                                 f"{count.average:.2f}", count.worst])
    return rows


def place(found: Found) -> str:
    return f"{found.draft.part}  {found.draft.case} {found.sentence.unit}"


def report(result: Score) -> str:
    blocks = []
    for name, view in (("WITHOUT THE JUDGE", result.without_judge),
                       ("WITH THE JUDGE", result.with_judge)):
        marks = result.marks(view)
        passed = all(m.passed for m in marks)
        blocks += [
            f"=== {name}", table(count_rows(view)),
            table([["planted error", "caught", "missed"]] + [
                [error, caught, planted - caught]
                for error in PLANTED for caught, planted in [view.planted(error)]]),
            table([["missed claims", "kind", "number"]] + [
                [part, kind, number] for (part, kind), number in sorted(Counter(
                    (f.draft.part, f.label.get("kind", "-")) for f in view.misses).items())]),
            table([["PASS" if m.passed else "FAIL", m.part, m.name, m.result] for m in marks]),
            f"Good enough for other jobs: {'yes' if passed else 'NO'}" if view.of_other_jobs
            else f"Trust bar {'met' if passed else 'NOT met'}"]
    only = len(result.only_judge)
    verdict = ("unknown until every sentence is judged" if result.unjudged else
               "enough to stay" if only >= JUDGE_STAYS_FROM else "too few to stay")
    blocks.append(f"Claims only the judge caught: {only} ({verdict}; needs {JUDGE_STAYS_FROM})")

    if result.uncounted:
        blocks.append(f"Labels in the planted part that are not marked as planted, and so not "
                      f"counted as claims: {result.uncounted}")

    # Last, since these lines quote the drafts and must not be published.
    def caught_by_judge(found):
        return "judge: caught" if result.with_judge.flagged(found.sentence) else "judge: missed"

    blocks.append("=== DRAFT TEXT BELOW, KEEP LOCAL")
    blocks.append("\n".join(["Missed without the judge:"] + [
        f"  {place(f)}  {f.label.get('kind', '-')}  [{caught_by_judge(f)}]  {f.label['claim']}"
        for f in result.without_judge.misses]))
    blocks.append("\n".join(["False flags with the judge:"] + [
        f"  {place(f)}  [{'checks' if f.sentence.flagged else 'judge only'}]  {f.sentence.text}"
        for f in result.with_judge.false_flags()]))
    return "\n\n".join(blocks)


# --- Judging ---------------------------------------------------------------------------

def others_using_ollama() -> bool:
    """Whether another program is connected to Ollama. Only the client's end of a connection
    counts, and the desktop app "Ollama" is part of Ollama itself."""
    port = urlsplit(settings.ollama_base_url).port or 11434
    listed = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:ESTABLISHED", "-Fpcn"],
                            capture_output=True, text=True).stdout
    pid = command = ""
    for line in listed.splitlines():
        if line[0] == "p":
            pid = line[1:]
        elif line[0] == "c":
            command = line[1:]
        elif (line[0] == "n" and line.endswith(f":{port}") and int(pid) != os.getpid()
              and command != "Ollama"):
            return True
    return False


def wait_for_others() -> None:
    """Two programs that use Ollama at once keep unloading each other's model."""
    if others_using_ollama():
        print("Waiting while another program uses Ollama", flush=True)
        while others_using_ollama():
            time.sleep(3)


def judge_drafts(folder: Path) -> None:
    """Ask the judge about every sentence without a saved answer, saving each answer at
    once. Shows no results, since labels may not be final yet."""
    if not settings.ollama_judge_model:
        raise RuntimeError("OLLAMA_JUDGE_MODEL is empty")
    with saved_answers(folder):
        waiting, num_ctx = {}, 0  # a sentence may occur in several drafts
        for case in load_cases(folder):
            evidence = verified_evidence(case)
            everything = judge.all_sources(case["resume"], evidence)
            num_ctx = max(num_ctx, judge.context_size(everything))
            for _, output in checked_outputs(case):
                for sentence, sources in judge.sentences_to_judge(
                        output, case["resume"], evidence, everything):
                    if not judge.judge_sentence(sentence["text"], sources, judge.stored_answer):
                        waiting[sentence["text"], tuple(sources)] = True

        def answer(text, source):
            probability = judge.stored_answer(text, source)
            if probability is None:
                wait_for_others()
                probability = judge.yes_probability(text, source, num_ctx)
                if probability is not None:
                    judge.store_answer(text, source, probability)
            return probability

        print(f"{len(waiting)} sentences to judge", flush=True)
        for number, (text, sources) in enumerate(waiting, 1):
            found = judge.judge_sentence(text, sources, answer)
            print(f"{number}/{len(waiting)}" + ("" if found else " no answer"), flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["judge", "score"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "judge":
            judge_drafts(args.folder)
        else:
            print(report(score(args.folder)))
    except (RuntimeError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
