from fastapi import FastAPI, HTTPException, UploadFile, File
from backend.app.db import init_db, connect
from backend.app.resume_parser import extract_text
from backend.app.schemas import JobCreate
from backend.app.services import analyze_job, baseline_match, tailor_resume
from backend.app.ollama_client import generate

app = FastAPI(title="Local AI Job Assistant", version="0.1.0")

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    try:
        result = generate("Reply with OK.")
        return {"status": "ok", "ollama": "connected", "model_response": result[:20]}
    except Exception as exc:
        return {"status": "degraded", "ollama": str(exc)}

@app.post("/resume/upload")
async def upload_resume(file: UploadFile = File(...)):
    data = await file.read()
    try:
        text = extract_text(file.filename or "resume.txt", data)
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO resumes(filename, raw_text) VALUES (?, ?)",
                (file.filename or "resume", text)
            )
        return {"id": cur.lastrowid, "filename": file.filename, "text": text}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.get("/resume/latest")
def latest_resume():
    with connect() as conn:
        row = conn.execute("SELECT * FROM resumes ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No resume uploaded yet")
    return dict(row)

@app.post("/jobs")
def create_job(job: JobCreate):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO jobs(title, company, description) VALUES (?, ?, ?)",
            (job.title, job.company, job.description)
        )
    return {"id": cur.lastrowid, "title": job.title, "company": job.company}

@app.get("/jobs")
def list_jobs():
    with connect() as conn:
        rows = conn.execute(
            "SELECT id,title,company,created_at FROM jobs ORDER BY id DESC"
        ).fetchall()
    return [dict(row) for row in rows]

def fetch_job(job_id: int):
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return dict(row)

@app.post("/jobs/{job_id}/analyze")
def job_analysis(job_id: int):
    job = fetch_job(job_id)
    try:
        result = analyze_job(job["description"])
        with connect() as conn:
            resume = conn.execute(
                "SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if resume:
            result["baseline_match"] = baseline_match(job["description"], resume["raw_text"])
        return result
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

@app.post("/jobs/{job_id}/tailor")
def tailor(job_id: int):
    job = fetch_job(job_id)
    with connect() as conn:
        resume = conn.execute(
            "SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1"
        ).fetchone()
        evidence = conn.execute(
            "SELECT content FROM experience_items ORDER BY id"
        ).fetchall()
    if not resume:
        raise HTTPException(status_code=400, detail="Upload a resume first")
    try:
        return tailor_resume(
            job["description"], resume["raw_text"], [r["content"] for r in evidence]
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
