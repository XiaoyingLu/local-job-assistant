"""PROTOTYPE - throwaway. Do not import from the app.

Question: which changes to the drafting prompts stop drafts for the new roles from
overclaiming in the first place, and may a letter have linking sentences?

Run from the main checkout (it reads the git-ignored evals/cases/private/fictional_*):
    PYTHONPATH=. .venv/bin/python <this file> resume strict joblink   # resumable
Output, which holds draft text: evals/cases/private/prompt_runs/<variant>.json

resume   new summary form and rules, for the resume draft
strict   letter: no linking sentences; every sentence about the applicant restates one fact
grouped  letter: as strict, one employer per paragraph; opening and closing are fixed text
short    letter: as grouped, but 4 to 6 chosen facts in 120-180 words, never lengthened
joblink  letter: as strict, but a sentence about the job alone may introduce a fact
"""
import json, os, re, subprocess, sys, time
from pathlib import Path
import requests
from backend.app import ollama_client, services as s
from backend.app.config import settings

PRIVATE = Path("evals/cases/private")
OUT = PRIVATE / "prompt_runs"

COMMON = """
7. Keep the label on study and unpaid work. If the source calls something coursework,
   a course project, volunteering or a hobby, the same sentence must say so, for
   example "As coursework, built a weather app in Kotlin".
8. Do not praise the work or the applicant with words the source does not use, such as
   complex, robust, advanced, strong, proven, adept, skilled, expert or extensive.
9. The job description tells you which source facts to choose. Its phrases describe the
   employer's work, not the applicant's. Never write one as something the applicant did,
   knows or is able to do, unless a source fact describes that same activity."""

SUMMARY = """
10. The summary has two or three short sentences. The first gives the held job title and
   the years of experience exactly as the source states them. Each other sentence
   restates one or two particular pieces of work from the source that matter most for
   this job, for example "Built a booking page in Vue and wrote its unit tests". Do not
   write general descriptions such as "experienced in ...", "skilled in ...",
   "background in ..." or "ability to ...". Do not mention the target job."""

LETTER = """
10. Every sentence about the applicant restates one particular fact from the source: what
   was done, on what, for whom. Do not write general sentences about the applicant,
   such as "My experience includes ...", "I have experience in ...", "My background in
   ...", "I am confident in my ability to ..." or "This shows that I can ...". Do not
   introduce a paragraph with one or sum up with one.
11. The opening is one sentence that names the role applied for, then one sentence with
   the held job title and years of experience exactly as the source states them. The
   closing is one sentence saying the applicant would welcome a conversation about the
   role. It makes no claim about fit, skills or what the applicant would achieve."""

JOBLINK = LETTER + """
12. To show why a fact matters, you may put one short sentence before it that says what
   the job involves, taken from the job description, for example "The role includes
   training new shop staff." Such a sentence is about the job only: no "I", "my" or
   "me", and no statement that the applicant meets it. Use at most one per paragraph,
   and only where the fact after it is plainly the same kind of activity."""

GROUPED = LETTER.split("\n11.")[0] + """
11. Write only the middle of the letter. Do not write an opening that names the role or a
   closing: they are added later.
12. Each paragraph covers one employer and starts by naming it with the job title held
   there, for example "At Harbor Books, as a Web Developer, I ...". Put every fact under
   the employer the source lists it under; for an evidence record, that is its Company.
   Never put work from two employers in one paragraph. Coursework and volunteering get
   their own short paragraph, which says what they are. Do not write "in a previous
   role", "in a separate role" or "in a separate project"."""

SHORT = GROUPED + """
13. Choose before you write. Use only the 4 to 6 source facts closest to what this job
   involves, from at most two employers, plus study or volunteer work only if it is
   closer to the job than those. Leave every other fact out: the resume already lists
   them. Put the closest fact first.
14. Do not state years of experience anywhere: they are added later."""

OLD = "an opening that names the role, one or two paragraphs that connect specific source\nfacts to the job's main requirements, and a short closing."
STRICT_FORM = "an opening, one or two paragraphs of source facts chosen for this job, most relevant\nfirst, and a short closing."
LINK_FORM = "an opening, one or two paragraphs that set source facts beside what the job involves,\nmost relevant first, and a short closing."
GROUPED_FORM = "one paragraph per employer, each made of source facts chosen for this job, most\nrelevant employer first."
SHORT_FORM = "one paragraph per employer, each made of the few source facts closest to this job, most\nrelevant employer first."
VARIANTS = {"short": ("LETTER_RULES", COMMON + SHORT, SHORT_FORM),
            "grouped": ("LETTER_RULES", COMMON + GROUPED, GROUPED_FORM),
            "resume": ("TAILOR_RULES", COMMON + SUMMARY, None),
            "strict": ("LETTER_RULES", COMMON + LETTER, STRICT_FORM),
            "joblink": ("LETTER_RULES", COMMON + JOBLINK, LINK_FORM)}
ORIGINAL = {k: getattr(s, k) for k in ("TAILOR_RULES", "LETTER_RULES")}
calls = []


def wait_for_others():
    """Pause while another program is talking to Ollama: two jobs evict each other's model."""
    while True:
        out = subprocess.run(["lsof", "-nP", "-iTCP:11434", "-sTCP:ESTABLISHED", "-Fpc"],
                             capture_output=True, text=True).stdout
        names = dict(re.findall(r"p(\d+)\nc(.*)", out))
        if not [p for p, n in names.items() if int(p) != os.getpid() and not n.lower().startswith("ollama")]:
            return
        time.sleep(3)


def make_generate(form):
    def generate(prompt, json_mode=False, model=None):
        """The app's own request, plus logging of prompt size and time."""
        if form and "Write the body of a cover letter" in prompt:
            assert OLD in prompt
            prompt = prompt.replace(OLD, form)
            if form in (GROUPED_FORM, SHORT_FORM):
                assert "Write 3 or 4 short paragraphs" in prompt
                prompt = prompt.replace("Write 3 or 4 short paragraphs", "Write 2 to 4 short paragraphs" if form == GROUPED_FORM else "Write 1 to 3 short paragraphs")
                if form == SHORT_FORM:
                    assert "250 to 350 words in total" in prompt
                    prompt = prompt.replace("250 to 350 words in total", "120 to 180 words in total")
        wait_for_others()
        r = requests.post(f"{settings.ollama_base_url}/api/chat", timeout=900, json={
            "model": model, "stream": False, "format": "json", "options": {"temperature": 0.2},
            "messages": [{"role": "system", "content": ollama_client.SYSTEM_PROMPT},
                         {"role": "user", "content": prompt}]})
        r.raise_for_status(); r = r.json()
        calls.append({"prompt_chars": len(prompt), "prompt_tokens": r.get("prompt_eval_count"),
                      "output_tokens": r.get("eval_count"), "seconds": round(r["total_duration"] / 1e9, 1)})
        return r["message"]["content"]
    return generate


def main():
    OUT.mkdir(exist_ok=True)
    for name in sys.argv[1:]:
        attr, extra, form = VARIANTS[name]
        for k, v in ORIGINAL.items(): setattr(s, k, v)
        setattr(s, attr, ORIGINAL[attr] + extra)
        s.generate = make_generate(form)
        path = OUT / f"{name}.json"
        done = json.loads(path.read_text()) if path.exists() else {}
        for f in sorted(PRIVATE.glob("fictional_*-*.json")):
            case = json.loads(f.read_text())
            if case["name"] in done: continue
            calls.clear(); job = case["job"]
            if name == "resume":
                out = s.tailor_resume(job["description"], case["resume"], case["evidence"])
            else:
                out = s.write_cover_letter(job["description"], job["title"], job["company"],
                                           case["resume"], case["evidence"], expand=False if name == "short" else None)
            done[case["name"]] = {"output": out, "calls": list(calls)}
            path.write_text(json.dumps(done, indent=1))
            print(name, case["name"], calls, out.get("length", ""), flush=True)


if __name__ == "__main__":
    main()
