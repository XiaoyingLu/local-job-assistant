# Local AI Job Assistant

Local-first resume tailoring MVP: Streamlit + FastAPI + Ollama + SQLite.

## Prerequisites
- Python 3.11+
- Ollama installed and running
- A local model pulled in Ollama

```bash
ollama pull qwen3:latest
ollama serve
```

## Install and run
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```
In a second terminal:
```bash
streamlit run frontend/streamlit_app.py
```

## MVP features
- Import PDF, DOCX or TXT resume
- Store resume and job descriptions locally in SQLite
- Maintain a structured experience knowledge base with project, role, dates, skills, evidence notes and verification status
- Create, edit and delete experience records from Streamlit
- Analyze job requirements with Ollama
- Generate resume suggestions using the master resume and experience evidence
- Trace each suggested bullet to the experience records it cites, and flag claims that cannot be traced (see below)
- Optionally send only the most relevant verified records, ranked with a local embedding model
- Review suggested summary and bullets in Streamlit: keep or drop each bullet and edit its wording
- Export the reviewed draft as a single-column, ATS-safe DOCX

## Experience API
- `GET /experience` — list evidence records
- `GET /experience/{id}` — get one evidence record
- `POST /experience` — create an evidence record
- `PUT /experience/{id}` — update an evidence record
- `DELETE /experience/{id}` — delete an evidence record

## Jobs API
- `POST /jobs` / `GET /jobs` — save and list job descriptions
- `GET /jobs/{id}` — get one job, including its description
- `DELETE /jobs/{id}` — delete a job
- `POST /jobs/{id}/analyze` — extract requirements with Ollama
- `POST /jobs/{id}/tailor` — generate a tailored draft from verified evidence
- `POST /jobs/{id}/export` — build a DOCX from reviewed content: `{"summary": "...", "bullets": ["..."], "keywords": ["..."]}`

Mark a record verified only after checking it against a reliable source or your confirmed project knowledge. Only verified records are supplied to resume generation; unverified records remain in the library as notes until you confirm them.

## Evidence checks
Each verified record is sent to the model labelled `[E<id>]`, and every suggested bullet must list the ids it relies on (`evidence_ids`). After generation the backend checks each bullet and the summary without using the model:
- **Invalid evidence ids**: the bullet cites a record that was not supplied, such as an unverified one.
- **Unsupported numbers**: a number appears that is in neither your resume nor the cited records.
- **Unsupported job terms**: a word from the job description appears that is in none of your sources, which often means a requirement was copied into the claim.

Flagged bullets are unticked in the draft tab with the reasons shown. The term check is a word-level heuristic, so it can flag a reworded but accurate bullet: tick it again after checking.

## Semantic retrieval (optional)
By default every verified record goes to the model. With a large library, set a local embedding model in `.env`:
```bash
ollama pull nomic-embed-text
# .env
OLLAMA_EMBED_MODEL=nomic-embed-text
EVIDENCE_TOP_K=8
```
When you have more than `EVIDENCE_TOP_K` verified records, only the most relevant ones to the job are sent. Embeddings are cached in SQLite and recomputed only when a record changes. If embedding fails, all verified records are used and the draft notes why.

## Evaluation
`evals/cases/*.json` holds sample resumes, jobs and evidence with expected behaviour (terms that must not be claimed, gaps that should be reported).
```bash
python -m evals.run_eval          # live run against your Ollama model
python -m evals.run_eval --mock   # recorded responses, no Ollama
pytest                            # includes the recorded cases as regression tests
```
A case passes when the draft has bullets, reports the expected gap, and every forbidden term that appears is flagged by the evidence checks. Reports are written to `evals/results/`. Run the live eval after changing the model or the prompts.

## Important limitations
- Scanned PDFs need OCR; not included yet.
- Original document formatting is not preserved.
- Keyword overlap is a simple baseline, not an ATS score.
- Generated content must be reviewed; the model can still make mistakes.
- The experience library is local SQLite data. Back up the database file if you need to preserve it.

## Next milestones
1. Add selectable DOCX templates, including contact details and full work history.
2. Grow the evaluation set with real (anonymised) resumes and job descriptions.
3. Replace the word-level term check with synonym-aware matching to reduce false flags.
