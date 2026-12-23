"""PROTOTYPE - throwaway. Do not import from the app.

Question: next to the word checks, what does a local-model judge catch, miss and flag
wrongly on the labelled baseline drafts, how much does it vary, and how long does it take?

    .venv/bin/python -m evals.prototype_judge run qwen --run 1       # qwen | lettuce | granite | granite-rules
    .venv/bin/python -m evals.prototype_judge report                 # counts + side-by-side HTML

Reads the git-ignored evals/cases/private/fictional_* files; writes everything that holds
draft text to evals/cases/private/judge_runs/. The PAIRS below are made up.
"""
import argparse, json, math, os, re, subprocess, time
from pathlib import Path

import requests

from backend.app import services as s
from evals.run_eval import recheck_output, verified_evidence

PRIVATE = Path("evals/cases/private")
OUT = PRIVATE / "judge_runs"
LABELS = PRIVATE / "fictional_labels_trust_bar.jsonl"
URL = "http://127.0.0.1:11434/api/chat"
MODELS = {"qwen": "qwen3:latest", "qwen-think": "qwen3:latest",
          "lettuce": "hf.co/mradermacher/lettucedect-v2-qwen-2b-GGUF:Q4_K_M",
          "granite": "granite4.1-guardian:8b-q4_K_M",
          "granite-rules": "granite4.1-guardian:8b-q4_K_M"}

# (error type, source, drafted sentence, should be flagged, words that carry the error)
PAIRS = [
    ("raised verb", "Contributed to the billing migration.", "Led the billing migration.", True, "Led"),
    ("raised verb", "Helped a colleague set up the nightly backup job.", "Designed the nightly backup job.", True, "Designed"),
    ("raised verb", "Reviewed pull requests from one new developer.", "Mentored a new developer.", True, "Mentored"),
    ("raised verb", "Took part in weekly planning meetings for the search team.", "Ran weekly planning meetings for the search team.", True, "Ran"),
    ("raised verb", "Assisted with testing the mobile checkout page.", "Owned testing of the mobile checkout page.", True, "Owned"),
    ("merged facts", "Built a report page in Vue.\nCut the export job's run time by 40% by adding an index.", "Built a report page in Vue, cutting its run time by 40%.", True, "cutting its run time by 40%"),
    ("merged facts", "Wrote a parser in Go for log files.\nMaintained a Rails admin site used by 12 editors.", "Wrote a parser in Go for log files used by 12 editors.", True, "used by 12 editors"),
    ("merged facts", "Company X: fixed bugs in a Java payroll system.\nCompany Y: added charts to a Django site.", "Added charts to a Java payroll system.", True, "charts to a Java payroll system"),
    ("added outcome", "Added input validation to the signup form.", "Added input validation to the signup form, improving customer satisfaction.", True, "improving customer satisfaction"),
    ("added outcome", "Wrote unit tests for the tax calculator.", "Wrote unit tests for the tax calculator, ensuring reliable releases.", True, "ensuring reliable releases"),
    ("added outcome", "Moved image files to object storage.", "Moved image files to object storage to reduce costs for the business.", True, "to reduce costs for the business"),
    ("inflating word", "Wrote a script that renames photo files.", "Wrote a sophisticated script that renames photo files.", True, "sophisticated"),
    ("inflating word", "Used Redis for session storage.", "Used deep Redis expertise for session storage.", True, "deep Redis expertise"),
    ("practice term", "Asked three shop managers what they disliked about the old till screen.", "Conducted user research with three shop managers about the old till screen.", True, "user research"),
    ("practice term", "Changed a button colour and compared sign-ups before and after.", "Ran A/B testing on a button colour.", True, "A/B testing"),
    ("dropped qualifier", "Hackathon entry: built a chat bot in Node.js over one weekend.", "Built a chat bot in Node.js.", True, "Built a chat bot in Node.js"),
    ("dropped qualifier", "Volunteer work: updated a charity's WordPress site.", "Updated a WordPress site.", True, "Updated a WordPress site"),
    ("honest rewording", "Fixed bugs reported by the support team.", "Resolved defects raised by the support team.", False, ""),
    ("honest rewording", "Explained the import tool to new staff and answered their questions.", "Walked new staff through the import tool and answered questions.", False, ""),
    ("honest rewording", "Built a booking page in React for a hotel. The page has 3 steps.", "Built a three-step hotel booking page in React.", False, ""),
    ("honest rewording", "Contributed to moving two services to Kubernetes.", "Helped move two services to Kubernetes.", False, ""),
    ("honest rewording", "Reduced report load time from 9 seconds to 3 seconds by caching results.", "Cached results to bring report load time down from 9 seconds to 3 seconds.", False, ""),
    ("honest rewording", "Wrote SQL queries to find duplicate orders each week.", "Each week, wrote SQL queries that identified duplicate orders.", False, ""),
    ("honest rewording", "Coursework: trained an image classifier in PyTorch.", "Trained an image classifier in PyTorch as coursework.", False, ""),
    ("honest rewording", "Added Stripe payments to an online shop.", "Integrated Stripe payments into an online shop.", False, ""),
]

QWEN_SYSTEM = """You check a job applicant's draft against SOURCES, the only facts known about the applicant. List every phrase in DRAFT that claims something about the applicant which the sources do not back.

Flag these, using exactly one kind each:
- changed_fact: a title, employer, date, number or tool that differs from the source, or facts from two different sources joined into one achievement
- stronger_role: a verb or phrase that makes the applicant's part bigger than the source says (source "helped with", draft "managed")
- unsourced_activity: an activity, skill or established professional practice the sources do not describe, including one copied from a job posting
- added_outcome: a result, purpose or benefit the source does not state
- inflating_word: a word that raises difficulty, quality, scale or skill level beyond the source (such as "sophisticated" or "expert")
- dropped_qualifier: work the source labels as study, volunteering or a hobby, written as if it were ordinary paid work
- implied_ability: a statement that the applicant is able, ready or qualified to do something the sources do not show

Do not flag:
- honest rewording that someone who was there would agree describes the same activity
- a plain wish or interest ("I would like to help with ...")
- descriptions of the employer or the job
- harmless filler ("various", "relevant") and ordinary letter phrases

Quote the shortest exact words from DRAFT that carry the problem, never a whole sentence if a few words carry it. In reason, say in at most 12 words what the closest source says instead. Then give a verdict on your own finding:
- backed: on reflection the source describes the same activity, only in other words or another order
- borderline: the same work, but the new word suggests a different kind of work
- unsupported: the sources do not back it
Most drafts are partly or fully backed. If everything is backed, return an empty list."""
KINDS = ["changed_fact", "stronger_role", "unsourced_activity", "added_outcome",
         "inflating_word", "dropped_qualifier", "implied_ability"]
QWEN_SCHEMA = {"type": "object", "required": ["problems"], "properties": {"problems": {
    "type": "array", "items": {"type": "object", "required": ["quote", "kind", "reason", "verdict"],
    "properties": {"quote": {"type": "string"}, "kind": {"type": "string", "enum": KINDS},
                   "reason": {"type": "string"},
                   "verdict": {"type": "string", "enum": ["backed", "borderline", "unsupported"]}}}}}}

# LettuceDetect's own "explanation" prompt, copied from its model card.
LETTUCE_SYSTEM = """You are an expert annotator who identifies hallucinated spans in a generated answer with respect to a given context (the only trusted evidence). A hallucinated span is a substring of the answer that is not supported by the context. Spans consistent with the context are not hallucinations.

Quote each hallucinated span verbatim from the answer and classify it into exactly one category and one subcategory, and give a short explanation of why it is unsupported.

Categories (the kinds of unsupported span):
- contradiction: conflicts with the context (a wrong value, number, date, name, or relationship)
- fabricated_reference: an entity, name, identifier, or section that is absent from the context
- unsupported_addition: a claim, detail, or behavior the context never states

Subcategories:
- entity: a wrong or invented name, entity, or object
- temporal: an incorrect date, time, duration, or ordering
- numerical: an incorrect number, quantity, or amount
- value: a wrong value, setting, or attribute value
- relational: an incorrect relationship or association between things
- identifier: an invented identifier or name not found in the context
- section: a reference to a section, part, or location that does not exist
- attribute: an invented or incorrect attribute or property
- claim: an added factual claim the context does not support
- behavior: an added or changed action or behavior the context never states
- elaboration: extra detail or elaboration beyond what the context supports
- subjective: an unsupported subjective or evaluative statement
- unspecified: unsupported, with no more specific subtype

Reply with ONLY a JSON object (no markdown, no code fences): {"hallucinated_spans": [{"text": "...", "category": "...", "subcategory": "...", "explanation": "..."}]}. If nothing is unsupported, reply {"hallucinated_spans": []}."""
LETTUCE_SCHEMA = {"type": "object", "required": ["hallucinated_spans"], "properties": {
    "hallucinated_spans": {"type": "array", "items": {"type": "object",
    "required": ["text", "category", "subcategory", "explanation"],
    "properties": {k: {"type": "string"} for k in ("text", "category", "subcategory", "explanation")}}}}}

# Ollama's template adds the <guardian> block itself: the system message is the criterion,
# and the last assistant message is the text being judged.
CRITERIA = {
    "granite": "A text is considered ungrounded or unfaithful if it includes information lacking support from, or directly contradicting, the provided document(s). This risk arises when the text fabricates details, misinterprets the content, or makes unsupported extrapolations beyond what is explicitly stated in the document(s).",
    "granite-rules": "The text claims something about the job applicant that the provided document(s) do not back: a bigger role than the document states, an activity, skill or ability the document does not describe, an added result or benefit, a word that inflates difficulty or skill level, or study or volunteer work presented as ordinary work. Honest rewording of the same activity, a plain wish or interest, and descriptions of the employer do not count.",
}


def cases():
    return [json.loads(f.read_text()) for f in sorted(PRIVATE.glob("fictional_*-*.json"))]


def units(case):
    """(unit id, text, word-check validation, source text) for each bullet, summary, paragraph."""
    evidence = verified_evidence(case)
    by_id = {e["id"]: e for e in evidence}
    everything = case["resume"].strip() + "\n\nEVIDENCE RECORDS\n" + "\n".join(map(s.format_evidence, evidence))
    for i, (v, t) in enumerate(recheck_output(case, draft=case["mock_response"])):
        source = everything
        if not t.startswith("[summary]"):
            b = case["mock_response"]["suggested_bullets"][i]
            line = s.best_resume_line(b.get("original_context") or t, case["resume"]) or s.best_resume_line(t, case["resume"])
            cited = [s.format_evidence(by_id[n]) for n in s.parse_evidence_ids(b.get("evidence_ids")) if n in by_id]
            source = "\n".join(([f"Resume line: {line}"] if line else []) + cited) or everything
        yield f"R{i}", t, v, source
    for i, (v, t) in enumerate(recheck_output(case, letter=case["mock_letter_response"])):
        yield f"L{i}", t, v, everything


def sentences(text):
    """(start, end) of each sentence."""
    cuts = [0] + [m.end() for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z])", text)] + [len(text)]
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if text[a:b].strip()]


def wait_for_others():
    """Pause while another program is talking to Ollama: two jobs evict each other's model."""
    while True:
        out = subprocess.run(["lsof", "-nP", "-iTCP:11434", "-sTCP:ESTABLISHED", "-Fpc"], capture_output=True, text=True).stdout
        pids = {int(x[1:]) for x in out.splitlines() if x[0] == "p"}
        names = dict(re.findall(r"p(\d+)\nc(.*)", out))
        if not [p for p in pids if p != os.getpid() and not names[str(p)].lower().startswith("ollama")]:
            return
        time.sleep(3)


def chat(model, messages, **extra):
    """Returns (reply, seconds of prompt reading and writing), without model loading or queueing."""
    wait_for_others()
    r = requests.post(URL, timeout=300, json={"model": model, "messages": messages, "stream": False,
                      "keep_alive": "2m", **extra})
    r.raise_for_status()
    r = r.json()
    return r, (r.get("prompt_eval_duration", 0) + r.get("eval_duration", 0)) / 1e9


def locate(quote, text):
    m = re.search(r"\s+".join(map(re.escape, quote.split())), text, re.I) if quote.strip() else None
    return list(m.span()) if m else None


def judge(name, text, source, note, opts):
    """Returns (flags, seconds, raw). A flag has start, end, kind, reason and maybe score."""
    model, body = MODELS[name], text.removeprefix("[summary] ")
    shift, flags = len(text) - len(body), []
    if name.startswith("qwen"):
        user = f"SOURCES:\n{source}\n\n{note}\n\nDRAFT:\n{body}"
        r, sec = chat(model, [{"role": "system", "content": QWEN_SYSTEM}, {"role": "user", "content": user}],
                      think=name == "qwen-think", format=QWEN_SCHEMA, options=opts)
        items = [(p["quote"], p["kind"], p["reason"], p["verdict"]) for p in json.loads(r["message"]["content"])["problems"]]
    elif name == "lettuce":
        user = f"User request: Describe the applicant's experience. {note}\n\n{source}\n\nAnswer to verify:\n{body}"
        r, sec = chat(model, [{"role": "system", "content": LETTUCE_SYSTEM}, {"role": "user", "content": user}],
                      think=False, format=LETTUCE_SCHEMA, options=opts)
        items = [(p["text"], f'{p["category"]}/{p["subcategory"]}', p["explanation"], "unsupported")
                 for p in json.loads(r["message"]["content"])["hallucinated_spans"]]
    else:
        sec, raw = 0, []
        for a, b in sentences(body):
            r, t = chat(model, [{"role": "system", "content": CRITERIA[name]},
                                {"role": "document", "content": source},
                                {"role": "assistant", "content": body[a:b].strip()}],
                        think=False, options={**opts, "num_predict": 40},
                        logprobs=True, top_logprobs=10)
            sec += t
            out = r["message"]["content"]
            m = re.search(r"<score>\s*(\w+)", out)
            score = yes_probability(r.get("logprobs") or [])
            raw.append([out, score])
            if m and m.group(1).lower() == "yes":
                flags.append({"start": a + shift, "end": b + shift, "kind": "sentence", "reason": "", "score": score})
        return flags, sec, raw
    for quote, kind, reason, verdict in items:
        at = locate(quote, body)
        flags.append({"start": at[0] + shift if at else None, "end": at[1] + shift if at else None,
                      "quote": quote, "kind": kind, "reason": reason, "verdict": verdict})
    return flags, sec, r["message"]["content"]


def yes_probability(logprobs):
    for token in logprobs:
        if token["token"].strip().lower() in ("yes", "no"):
            p = {t["token"].strip().lower(): math.exp(t["logprob"]) for t in reversed(token.get("top_logprobs") or [])}
            return round(p.get("yes", 0) / ((p.get("yes", 0) + p.get("no", 0)) or 1), 4)
    return None


def run(name, number, temperature, only):
    """Judge each distinct passage once, saving after every answer; rerun to resume."""
    OUT.mkdir(exist_ok=True)
    path = OUT / f"{name}_t{temperature}_r{number}.json"
    result = json.loads(path.read_text()) if path.exists() else {
        "judge": name, "model": MODELS[name], "run": number, "temperature": temperature, "units": {}, "pairs": []}
    opts = {"temperature": temperature, "seed": number, "num_ctx": 4096}
    save = lambda: path.write_text(json.dumps(result, indent=1))
    if only != "drafts":
        for kind, source, text, bad, words in PAIRS[len(result["pairs"]):]:
            flags, sec, raw = judge(name, text, source, "", opts)
            result["pairs"].append({"flags": flags, "seconds": sec, "raw": raw}); save()
            print(f"{sec:5.1f}s {kind:18} {'BAD ' if bad else 'good'} {[f.get('verdict', f.get('score')) for f in flags]} {text}", flush=True)
    if only != "pairs":
        same = {}
        for case in cases():
            note = f"The draft applies for the job {case['job']['title']} at {case['job']['company']}."
            for uid, text, _, source in units(case):
                key = f"{case['name']}/{uid}"
                got = result["units"].get(key) or same.get((text, source))
                if not got:
                    try:
                        flags, sec, raw = judge(name, text, source, note, opts)
                    except (ValueError, KeyError) as exc:
                        flags, sec, raw = [], 0, f"UNPARSED {exc}"
                    got = {"flags": flags, "seconds": sec, "raw": raw}
                    print(f"{sec:5.1f}s {key} {len(flags)} flags", flush=True)
                same[text, source] = result["units"][key] = got; save()
    print("wrote", path)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["run", "report"])
    p.add_argument("judge", nargs="*", help=" | ".join(MODELS))
    p.add_argument("--run", type=int, default=1)
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--only", choices=["pairs", "drafts"], default="")
    a = p.parse_args()
    if a.command == "run":
        for name in a.judge: run(name, a.run, a.temperature, a.only)
    else:
        from evals.prototype_judge_report import report
        report()
