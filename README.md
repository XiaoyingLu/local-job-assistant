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
- Analyze job requirements with Ollama
- Generate evidence-grounded resume suggestions
- Review suggested summary and bullets in Streamlit

## Important limitations
- Scanned PDFs need OCR; not included yet.
- Original document formatting is not preserved.
- Keyword overlap is a simple baseline, not an ATS score.
- Always verify generated content before using it. The model must not invent tools, dates, metrics or responsibilities.

## Next milestones
1. Experience evidence editor and structured resume sections.
2. Per-claim provenance and deterministic factual validation.
3. DOCX export with selectable ATS templates.
4. Optional local embeddings for semantic retrieval.
5. Evaluation dataset and regression tests.
