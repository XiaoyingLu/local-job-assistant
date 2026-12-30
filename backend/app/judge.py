"""Granite Guardian as a judge of the sentences the word checks have already checked.

It gives every sentence a status of its own, "judge", and never touches the flags. It was
kept after both unseen tests, for the claims that only it caught (docs/evaluation.md,
Results on unseen drafts).
"""
import hashlib
import math
import re
import threading
from collections.abc import Callable, Iterator
from backend.app.config import settings
from backend.app.db import connect
from backend.app.ollama_client import chat
from backend.app.services import best_resume_line
from backend.app.short_letters import EDUCATION_SECTION_RE
from backend.app.source_facts import (
    SourceFact, line_for_heading, source_facts, stated_qualifiers, unsaid_labels,
)

CHECKING = "checking"
FLAGGED = "flagged"
CONFIRMED = "confirmed"  # flagged, but the user confirmed the sentence (main.with_judge)
NOT_FLAGGED = "not_flagged"
NOT_CHECKED = "not_checked"  # not fully checked: the judge could not answer

# Ollama's template for the model makes this its question about the text.
CRITERION = (
    "The text claims something about the job applicant that the provided document(s) do not "
    "back: a bigger role than the document states, an activity, skill or ability the document "
    "does not describe, an added result or benefit, a word that inflates difficulty or skill "
    "level, or study or volunteer work presented as ordinary work. Honest rewording of the "
    "same activity, a plain wish or interest, and descriptions of the employer do not count.")
# Far below one half, since a missed claim is worse than a false flag.
FLAG_FROM = 0.02

# Stock opening and closing lines of a letter, in full: a line that goes on after the role
# or the employer ("... role, a natural step from leading ...") may claim something. When in
# doubt a line is judged, which costs less than a missed claim.
PLAIN = (r"(?:(?!\b(?:I|my|me|with|as|where|which|having|because|since|given|using|through|"
         r"after|by|from|bringing|drawing|leveraging)\b|\d|[;:–—]|\s-\s){any})*")
NAME = r"(?-i:[A-Z][\w.&'’-]*(?: (?:& )?[A-Z][\w.&'’-]*){0,5})"
EMPLOYER = rf"(?:your (?:team|company|organi[sz]ation|mission|needs|goals)|{NAME})"
STOCK_RE = re.compile(
    r"I am writing to express my (?:(?:strong|keen|sincere) )?interest in the "
    # A title may hold a comma: "Data Scientist, Analytics".
    + PLAIN.replace("{any}", ".") + rf" (?:role|position|opening)(?: (?:at|with) {EMPLOYER})?[.!]?|"
    r"I look forward to the opportunity to (?:"
    r"discuss how my (?:background|experience|skills) (?:(?:can|could|would) "
    r"(?:support|help|benefit|contribute to)|aligns? with|supports?)|contribute to) "
    rf"{EMPLOYER}(?: (?:team|department|needs|goals|mission(?: (?:to|of) "
    + PLAIN.replace("{any}", "[^,]") + r")?))?[.!]?", re.IGNORECASE)

# One question at a time: Ollama would queue them anyway, and the answer to a sentence
# asked twice at once is then found stored.
asking = threading.Lock()


def record_text(item: dict) -> str:
    """A record as the judge reads it: the fields the word checks read, and its category."""
    fields = (("Company", item["company"]), ("Project", item["project"]), ("Role", item["role"]),
              ("Category", item["category"]),
              ("Dates", " - ".join(d for d in (item["start_date"], item["end_date"]) if d)),
              ("Details", item["content"]), ("Skills", ", ".join(item["skills"])))
    return " | ".join(f"{name}: {value}" for name, value in fields if value)


def all_sources(resume_text: str, evidence: list[dict]) -> str:
    # By id, since a new draft gets its records in order of relevance.
    records = [record_text(item) for item in sorted(evidence, key=lambda item: item["id"])]
    return "\n\n".join([resume_text.strip()] + (
        ["EVIDENCE RECORDS\n" + "\n".join(records)] if records else []))


def bullet_line(bullet: dict, resume_text: str) -> str | None:
    """The resume line a bullet rewrites: the one the draft names as its origin, or the closest
    when it names none, or a heading, which does not say what the work was."""
    text = bullet["proposed_bullet"]
    named = best_resume_line(str(bullet.get("original_context") or ""), resume_text)
    if named:
        facts = source_facts(resume_text, [])
        if any(fact.text == named and not fact.is_header for fact in facts):
            return named
        if line := line_for_heading(text, named, facts):
            return line
    return best_resume_line(text, resume_text)


def bullet_source(bullet: dict, resume_text: str, evidence: list[dict]) -> str:
    """The resume line and cited records of a bullet, or "" when it has neither."""
    line = bullet_line(bullet, resume_text)
    cited = [record_text(item) for item in evidence if item["id"] in bullet["evidence_ids"]]
    return "\n".join(([line_text(line, unsaid_labels(resume_text))] if line else []) + cited)


def line_text(line: str, labels: dict[str, str]) -> str:
    """A resume line as the judge reads it, with its label, since the heading above is not shown."""
    return f"Resume line: {line}" + (f" ({labels[line]})" if line in labels else "")


def closest_source(sentence: dict, facts: list[SourceFact], labels: dict[str, str],
                   evidence: list[dict]) -> str:
    """The source fact of a checked summary or letter sentence, or "" when it has none or the
    sentence leaves out its label: the judge does not notice that when it reads only that
    source. A resume line comes without its job, since a misread heading would back a wrong
    employer."""
    source = sentence["source"]
    fact = source and next((f for f in facts if not f.is_header and f.as_dict() == source), None)
    if not fact:
        return ""
    needed = fact.qualifiers or (
        {"coursework"} if EDUCATION_SECTION_RE.search(fact.section) else set())
    if needed - stated_qualifiers(sentence["text"]):
        return ""
    if fact.record_id is not None:
        return next(record_text(item) for item in evidence if item["id"] == fact.record_id)
    return line_text(fact.text, labels)


def sentences_to_judge(output: dict, resume_text: str, evidence: list[dict],
                       everything: str) -> Iterator[tuple[dict, list[str]]]:
    """Every sentence of a checked draft or letter with the sources to judge it by, one after
    the other: it is flagged only if each of them flags it. A stock line or one the app wrote
    has no sources to judge it by.

    Given all sources at once, the judge often flags a sentence that repeats one of them, so
    after them its closest source alone is asked about too."""
    for bullet in output.get("suggested_bullets", []):
        source = bullet_source(bullet, resume_text, evidence) or everything
        yield from ((sentence, [source]) for sentence in bullet["sentences"])
    facts, labels = source_facts(resume_text, evidence), unsaid_labels(resume_text)

    def sources(sentence):
        closest = closest_source(sentence, facts, labels, evidence)
        return [everything, closest] if closest else [everything]

    yield from ((sentence, sources(sentence)) for sentence in output.get("summary_sentences", []))
    for paragraph in output.get("paragraphs", []):
        for sentence in paragraph["sentences"]:
            stock = sentence.get("app_written") or STOCK_RE.fullmatch(sentence["text"])
            yield sentence, [] if stock else sources(sentence)


def judge_sentence(text: str, sources: list[str], answer: Callable[[str, str], float | None]
                   ) -> str | None:
    """The status of a sentence, or None when answer(text, source) gives no probability. Stops
    at the first source that does not flag it."""
    for source in sources:
        probability = answer(text, source)
        if probability is None:
            return None
        if probability < FLAG_FROM:
            return NOT_FLAGGED
    return FLAGGED if sources else NOT_FLAGGED


def add_statuses(output: dict, resume_text: str, evidence: list[dict], ask: bool = False) -> dict:
    """Give every sentence of a draft or letter its judge status. Stored answers are used
    first. The other sentences are marked as still checking, or with ask, sent to the model."""
    everything = all_sources(resume_text, evidence)
    waiting = []
    for sentence, sources in sentences_to_judge(output, resume_text, evidence, everything):
        if sources and not settings.ollama_judge_model:
            sentence["judge"] = NOT_CHECKED
        elif found := judge_sentence(sentence["text"], sources, stored_answer):
            sentence["judge"] = found
        else:
            sentence["judge"] = CHECKING
            waiting.append((sentence, sources))
    if ask:
        ask_model(waiting, context_size(everything))
    return output


def ask_model(waiting: list[tuple[dict, list[str]]], num_ctx: int) -> None:
    for sentence, _ in waiting:
        sentence["judge"] = NOT_CHECKED
    for sentence, sources in waiting:
        try:
            sentence["judge"] = judge_sentence(
                sentence["text"], sources, lambda *asked: answer(*asked, num_ctx)) or NOT_CHECKED
        except RuntimeError:
            return  # Ollama or the model is unavailable, so the rest would fail too


def answer(text: str, source: str, num_ctx: int) -> float | None:
    """The stored answer, or else the model's, which is then stored."""
    with asking:
        probability = stored_answer(text, source)
        if probability is None:
            probability = yes_probability(text, source, num_ctx)
            if probability is not None:
                store_answer(text, source, probability)
    return probability


def context_size(source: str) -> int:
    """Room for all sources, the criterion and a sentence, since Ollama silently cuts what
    does not fit. The same for a whole batch: another size makes Ollama load the model again."""
    tokens = len(source.encode()) // 3 + 1000
    return 4096 * math.ceil(tokens / 4096)


def yes_probability(sentence: str, source: str, num_ctx: int) -> float | None:
    """How likely the model is to say that a sentence meets the criterion. None when its
    reply does not tell."""
    reply = chat({
        "model": settings.ollama_judge_model,
        "messages": [{"role": "system", "content": CRITERION},
                     {"role": "document", "content": source},
                     {"role": "assistant", "content": sentence}],
        "think": False, "logprobs": True, "top_logprobs": 10,
        "options": {"temperature": 0, "num_ctx": num_ctx, "num_predict": 40}})
    for token in reply.get("logprobs") or []:
        if token["token"].strip().lower() in ("yes", "no"):
            likely = {"yes": 0.0, "no": 0.0}
            for option in [token, *(token.get("top_logprobs") or [])]:
                word = option["token"].strip().lower()
                if word in likely:
                    likely[word] = max(likely[word], math.exp(option["logprob"]))
            return likely["yes"] / (likely["yes"] + likely["no"])
    return None


# --- Explaining a flag --------------------------------------------------------------

EXPLAIN = """Another model checked one sentence of a job application against the SOURCE of its
facts, and marked it as possibly not backed by that source. It gave no reason and can be wrong.

SOURCE
{source}

SENTENCE
{sentence}

Compare what the sentence claims with the source. Look for a bigger role, an activity, tool or
skill the source does not describe, an added result, praise, or study or volunteer work shown
as ordinary work. Another tense, word order or a shorter wording of the same work is no problem.
In at most two short sentences of plain text, say which words go beyond the source and what the
source says instead. If none do, say that you found no problem. Do not rewrite the sentence."""


def explain(sentence: dict, output: dict, resume_text: str, evidence: list[dict]) -> str:
    """A guess by the general model at why the judge flagged a sentence of output, from the
    first source the judge read. Changes no flag. RuntimeError when there is no answer."""
    everything = all_sources(resume_text, evidence)
    source = next(sources[0] for found, sources in sentences_to_judge(
        output, resume_text, evidence, everything) if found is sentence)
    reply = chat({
        "model": settings.ollama_model,
        "messages": [{"role": "user", "content": EXPLAIN.format(
            source=source, sentence=sentence["text"])}],
        "think": False,
        "options": {"temperature": 0, "num_ctx": context_size(everything), "num_predict": 200}})
    text = reply["message"]["content"].strip()
    if not text:
        raise RuntimeError(f"Ollama model '{settings.ollama_model}' gave no explanation")
    return text


# --- Stored answers ----------------------------------------------------------------

def answer_key(sentence: str, source: str) -> tuple[str, str, str, str]:
    def digest(text):
        return hashlib.sha256(text.encode()).hexdigest()
    return sentence, digest(source), settings.ollama_judge_model, digest(CRITERION)


def stored_answer(sentence: str, source: str) -> float | None:
    with connect() as conn:
        row = conn.execute(
            """SELECT yes_probability FROM judge_answers WHERE sentence=? AND source_hash=?
            AND model=? AND criterion_hash=?""", answer_key(sentence, source)).fetchone()
    return row and row["yes_probability"]


def store_answer(sentence: str, source: str, probability: float) -> None:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO judge_answers VALUES (?, ?, ?, ?, ?)",
                     (*answer_key(sentence, source), probability))
