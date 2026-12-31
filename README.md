# Local AI Job Assistant

[![Tests](https://github.com/XiaoyingLu/local-job-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/XiaoyingLu/local-job-assistant/actions/workflows/tests.yml)

Tailors a resume and cover letter to a job posting, and checks every sentence against your own sources. It runs on your machine with open models (Ollama, FastAPI, Streamlit, SQLite).

**The problem.** Asked to tailor a resume, a language model exaggerates. "Contributed to a migration" becomes "led a migration", and tools from the posting turn up as experience. In a resume, one such sentence is a false claim made in your name.

**The approach.** A claim may only come from your resume or from work records you have verified. The app shows the source of each sentence, flags what the source does not support, and leaves the decision to you.

![A resume draft with a flagged sentence next to its source](docs/images/draft-review.png)

*A made-up candidate. The model's own draft had no flags, so one bullet was changed by hand from "Contributed to" to "Led". The rules flag the verb, and the judge flags the sentence.*

## How it works

```mermaid
flowchart LR
    S["Your sources<br/>resume, verified records"] --> D["Draft<br/>gemma4"]
    P["Job posting"] --> D
    D --> R["Rule checks<br/>numbers, verbs, employers,<br/>added outcomes"]
    D --> J["Judge model<br/>Granite Guardian 4.1 8B"]
    S --> R
    S --> J
    R --> H["You review<br/>edit, confirm or drop"]
    J --> H
    H --> X["DOCX"]
```

- **Rules first.** They need no model and name the word that is wrong. They only see patterns that someone thought of.
- **A judge second.** A separate model reads each sentence as a whole and catches some claims the rules miss. It gives no reason and can be wrong, so it can add a flag but never remove one.
- **You decide.** Flagged text is shown, not silently rewritten.

Details: [Checks](docs/checks.md).

## Results

All tests below use fictional candidates and public postings. Pass marks were set beforehand, and labels were frozen before any check ran.

**The trust bar was not met.** It asks for no missed unsupported claims and few false flags. The checks are an aid, not a guarantee: read every draft before you send it.

| Test | Pass mark | Result | |
|---|---|---|---|
| Unsupported claims missed, drafts from the first prompts | 0 | 2 of 116 | failed |
| Unsupported claims missed, drafts from the current prompts | 0 | 1 of 3 | failed |
| False flags per resume draft, average (worst) | at most 1 (3) | 1.5 (7) | failed |
| False flags per letter, average (worst) | at most 3 (5) | 1.0 (2) | passed |
| Planted errors caught, 4 kinds with 10 each | 9 or 10 of 10 | 10 of 10 for each kind | passed |

These are the rules and the judge together, on 12 pairs of a resume draft and a letter for each set of prompts (2026-12-24).

**What made the biggest difference was the prompt.** On 6 software engineering pairs, the first prompts wrote 35 sentences with an unsupported claim, and the current ones wrote 1. The checks matter for what is left.

**What was dropped.** The app once said whether you meet each requirement of a job. On 12 test pairs, 9 of its 29 "shown" verdicts were wrong (31%, limit 10%). It now lists the requirements next to lines from your sources and gives no verdict.

**How far to trust these numbers**
- The sets are small, and the drafts from the current prompts had only 3 unsupported claims to find.
- Claude wrote the labels, by rules set beforehand. They have not been confirmed independently: in one trial, a person labelled 40 of the sentences without seeing Claude's labels, and agreed on 15, about what chance would give. The results here use Claude's labels only. In the comparison of prompts, the labeller could see which version wrote each sentence.
- Only solutions engineer, data analyst and software engineer jobs were compared with these prompts and checks. For other jobs there were too many false flags.

**With a frontier model:** asked in a few ordinary words, Claude Opus 5.6 made unsupported claims in 27 of 369 sentences, across 12 applications. With this app's prompts it made none in 255. The checks caught 25 of the 27, but flagged 84% of the supported sentences too, so they are not usable on such drafts. Claude also wrote these labels. [Details](docs/evaluation.md#drafts-by-a-frontier-model).

All tables, failed rounds and the way to repeat the tests: [Evaluation](docs/evaluation.md).

## Install and run

You need Python 3.11+ and [Ollama](https://ollama.com) 0.12.11 or later. The models were tested on a Mac with 16 GB of memory.

```bash
ollama pull qwen3:latest                      # job analysis, profile pre-fill
ollama pull gemma4:latest                     # resume drafts and letters
ollama pull granite4.1-guardian:8b-q4_K_M     # judge (optional)

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, with the same environment:

```bash
source .venv/bin/activate
streamlit run frontend/streamlit_app.py
```

Then open http://127.0.0.1:8501, import a resume, add a job and press "Save, analyze and draft". This takes some minutes. Without the judge model, drafts are marked "not fully checked".

To run the tests, which need no model:

```bash
pytest
python -m evals.run_eval --mock
```

After updating from an earlier version, run `pip install -r requirements.txt` again.

## What else it does

- Reads a posting from a Greenhouse, Lever, Ashby or Teamtailor link, or from pasted text
- Watches company job boards and runs saved searches for remote jobs on Himalayas
- Keeps each job's status, notes, drafts and the exact files you sent
- Exports ATS-safe DOCX files in three templates

Details and the API: [User guide](docs/guide.md).

## Privacy

Your resume, records and drafts stay in a local SQLite file, and only the models in your own Ollama read them. The app contacts job sites only to read postings, when you ask it to, and sends nothing about you beyond the search words and country you enter.

## Repository

```text
backend/app/   API, prompts, checks, judge, importers
frontend/      Streamlit pages
evals/         test cases, scoring, frozen label checksums
tests/         pytest suite
docs/          user guide, checks, evaluation
GLOSSARY.md    the terms used in code and docs
```

## License

[MIT](LICENSE)
