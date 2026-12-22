import json
import re
from fastapi import FastAPI, HTTPException, UploadFile, File, Response
from backend.app.db import init_db, connect
from backend.app.resume_parser import extract_text
from backend.app.schemas import JobCreate, ExperienceItemInput, ExportRequest
from backend.app.exporter import build_resume_docx
from backend.app.services import analyze_job, baseline_match, tailor_resume
from backend.app.ollama_client import generate

app = FastAPI(title="Local AI Job Assistant", version="0.2.0")

@app.on_event("startup")
def startup():
    init_db()

def serialize_experience(row):
    item = dict(row)
    try:
        item["skills"] = json.loads(item.get("skills") or "[]")
    except (json.JSONDecodeError, TypeError):
        item["skills"] = [s.strip() for s in (item.get("skills") or "").split(",") if s.strip()]
    item["verified"] = bool(item.get("verified", 0))
    return item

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

@app.get("/experience")
def list_experience():
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM experience_items ORDER BY verified DESC, updated_at DESC, id DESC"
        ).fetchall()
    return [serialize_experience(row) for row in rows]

@app.get("/experience/{item_id}")
def get_experience(item_id: int):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM experience_items WHERE id=?", (item_id,)
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Experience item not found")
    return serialize_experience(row)

@app.post("/experience", status_code=201)
def create_experience(item: ExperienceItemInput):
    values = item.model_dump()
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO experience_items
            (category, content, skills, evidence_note, company, project, role,
             start_date, end_date, verified)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                values["category"], values["content"], json.dumps(values["skills"]),
                values["evidence_note"], values["company"], values["project"],
                values["role"], values["start_date"], values["end_date"],
                int(values["verified"])
            )
        )
        row = conn.execute(
            "SELECT * FROM experience_items WHERE id=?", (cur.lastrowid,)
        ).fetchone()
    return serialize_experience(row)

@app.put("/experience/{item_id}")
def update_experience(item_id: int, item: ExperienceItemInput):
    values = item.model_dump()
    with connect() as conn:
        cur = conn.execute(
            """UPDATE experience_items SET category=?, content=?, skills=?,
            evidence_note=?, company=?, project=?, role=?, start_date=?, end_date=?,
            verified=?, updated_at=CURRENT_TIMESTAMP WHERE id=?""",
            (
                values["category"], values["content"], json.dumps(values["skills"]),
                values["evidence_note"], values["company"], values["project"],
                values["role"], values["start_date"], values["end_date"],
                int(values["verified"]), item_id
            )
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Experience item not found")
        row = conn.execute(
            "SELECT * FROM experience_items WHERE id=?", (item_id,)
        ).fetchone()
    return serialize_experience(row)

@app.delete("/experience/{item_id}", status_code=204)
def delete_experience(item_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM experience_items WHERE id=?", (item_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Experience item not found")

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

@app.get("/jobs/{job_id}")
def get_job(job_id: int):
    return fetch_job(job_id)

@app.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")

@app.post("/jobs/{job_id}/export")
def export_docx(job_id: int, request: ExportRequest):
    job = fetch_job(job_id)
    if not request.summary and not any(b.strip() for b in request.bullets):
        raise HTTPException(status_code=400, detail="Nothing to export: add a summary or bullets")
    content = build_resume_docx(
        summary=request.summary,
        bullets=request.bullets,
        job_title=job["title"],
        company=job["company"] or "",
        keywords=request.keywords,
    )
    slug = re.sub(r"[^A-Za-z0-9]+", "-", job["title"]).strip("-").lower() or "resume"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="tailored-{slug}-{job_id}.docx"'},
    )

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
            """SELECT company, project, role, category, content, skills, evidence_note,
            verified FROM experience_items ORDER BY verified DESC, id"""
        ).fetchall()
    if not resume:
        raise HTTPException(status_code=400, detail="Upload a resume first")
    evidence_text = []
    for row in evidence:
        item = serialize_experience(row)
        # Only verified records may influence generated resume content. Unverified
        # records remain stored in the library for the user to validate later.
        if not item["verified"]:
            continue
        evidence_text.append(
            f"Company: {item['company']} | Project: {item['project']} | "
            f"Role: {item['role']} | Category: {item['category']} | "
            f"Details: {item['content']} | Skills: {', '.join(item['skills'])} | "
            f"Verification: {'verified' if item['verified'] else 'unverified'} | "
            f"Evidence note: {item['evidence_note']}"
        )
    try:
        return tailor_resume(job["description"], resume["raw_text"], evidence_text)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
