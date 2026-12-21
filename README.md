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

## Important limitations
- Scanned PDFs need OCR; not included yet.
- Original document formatting is not preserved.
- Keyword overlap is a simple baseline, not an ATS score.
- Generated content must be reviewed; the model can still make mistakes.
- The experience library is local SQLite data. Back up the database file if you need to preserve it.

## Next milestones
1. Add per-claim evidence references and deterministic factual validation.
2. Add selectable DOCX templates, including contact details and full work history.
3. Add optional local embeddings for semantic retrieval.
4. Add an evaluation dataset and regression tests.
