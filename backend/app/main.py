import json
import re
from typing import get_args
from fastapi import FastAPI, HTTPException, UploadFile, File, Response
from fastapi.responses import JSONResponse
from backend.app.db import init_db, connect
from backend.app.resume_parser import extract_document
from backend.app.schemas import (
    ChangeReasonInput, DraftRecheck, DraftSave, EvalCaseCapture, HeadlineInput, JobCreate, JobLink, JobUpdate, JudgeInput, ExperienceItemInput, ExportRequest, KindOfRole, ProfileImport, ProfileInput,
    PostingText, ResumeLineInput, ReviseInput, SentenceInput, SourceFactInput, LetterExport, LetterInput, LetterRecheck, LetterSave, MarkInput, PositionInput, WordConfirmationInput
)
from datetime import date
from backend.app import (
    fit, found_postings, pasted_posting, posting_filters, revisions, saved_work, searches,
    sent_files, sentence_checks, short_letters, teamtailor, watchlist,
)
from backend.app.change_reason import with_reason, without_reason
from backend.app.config import settings
from backend.app.confirmations import (
    Confirmations, SentenceConfirmation, WordConfirmation, same_fact,
)
from backend.app.exporter import build_cover_letter_docx, build_resume_docx
from backend.app.profile_extract import extract_profile
from backend.app.retrieval import select_evidence
from backend.app.eval_capture import build_eval_case, write_case
from backend.app.headline import MAX_APPROVED, FocusTerms, headline, held_title
from backend.app.job_sites import PASTE_INSTEAD, SiteProblem, find_saved, parse_link, read_posting
from backend.app.left_out import add_line, left_out_lines
from backend.app.judge import CONFIRMED, FLAGGED, add_statuses, explain
from backend.app.matching import canonical
from backend.app.services import analyze_job, suggest_positions
from backend.app.short_letters import (
    MAX_FACTS, MIN_FACTS, LetterFact, count_work, find_fact, usable_facts,
)
from backend.app.source_facts import SourceFact, source_facts
from backend.app.ollama_client import generate

app = FastAPI(title="Local AI Job Assistant", version="0.2.0")
app.include_router(sent_files.router)
app.include_router(watchlist.router)
app.include_router(searches.router)
app.include_router(found_postings.router)
app.include_router(posting_filters.router)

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

def task_models() -> dict:
    return {task: settings.model_for(task) for task in ("analyze", "tailor", "extract")}

@app.get("/health")
def health():
    try:
        result = generate("Reply with OK.")
        return {"status": "ok", "ollama": "connected", "model_response": result[:20],
                "models": task_models()}
    except Exception as exc:
        return {"status": "degraded", "ollama": str(exc), "models": task_models()}

@app.post("/resume/upload")
async def upload_resume(file: UploadFile = File(...)):
    data = await file.read()
    try:
        extracted = extract_document(file.filename or "resume.txt", data)
        text = extracted["text"]
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO resumes(filename, raw_text) VALUES (?, ?)",
                (file.filename or "resume", text)
            )
        return {"id": cur.lastrowid, "filename": file.filename, "text": text,
                "ocr_pages": extracted["ocr_pages"]}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

@app.get("/resume/latest")
def latest_resume():
    with connect() as conn:
        row = conn.execute("SELECT * FROM resumes ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No resume uploaded yet")
    return dict(row)

@app.put("/resume/latest/line")
def edit_resume_line(request: ResumeLineInput):
    """Change one line of the resume. Saved as a new version, which it returns."""
    resume = latest_resume()
    try:
        text = revisions.edit_resume_line(
            resume["raw_text"], SourceFact(**request.source.model_dump()), request.new_text)
    except revisions.Refused as exc:
        raise refusal(exc) from exc
    if text == resume["raw_text"]:
        return resume
    with connect() as conn:
        conn.execute("INSERT INTO resumes(filename, raw_text) VALUES (?, ?)",
                     (resume["filename"], text))
    return latest_resume()

def refusal(exc: revisions.Refused) -> HTTPException:
    return HTTPException(status_code=409 if isinstance(exc, revisions.Missing) else 400,
                         detail=str(exc))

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

PROFILE_FIELDS = ("full_name", "headline", "email", "phone", "location", "links", "education")

def load_profile() -> dict:
    with connect() as conn:
        row = conn.execute("SELECT * FROM profile WHERE id=1").fetchone()
    profile = {field: "" for field in PROFILE_FIELDS}
    profile["links"] = []
    if row:
        profile.update({field: row[field] or "" for field in PROFILE_FIELDS})
        try:
            profile["links"] = json.loads(row["links"] or "[]")
        except json.JSONDecodeError:
            profile["links"] = []
    return profile

def load_positions() -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM positions ORDER BY sort_order, id DESC"
        ).fetchall()
    return [dict(row) for row in rows]

@app.get("/profile")
def get_profile():
    return load_profile()

@app.put("/profile")
def update_profile(profile: ProfileInput):
    values = profile.model_dump()
    values["links"] = json.dumps([link for link in values["links"] if link])
    with connect() as conn:
        conn.execute(
            """INSERT INTO profile (id, full_name, headline, email, phone, location, links, education)
            VALUES (1, :full_name, :headline, :email, :phone, :location, :links, :education)
            ON CONFLICT(id) DO UPDATE SET full_name=excluded.full_name,
            headline=excluded.headline, email=excluded.email, phone=excluded.phone,
            location=excluded.location, links=excluded.links, education=excluded.education,
            updated_at=CURRENT_TIMESTAMP""",
            values
        )
    return load_profile()

@app.post("/resume/extract-profile")
def extract_profile_from_resume():
    """Propose profile details and positions from the latest resume. Saves nothing."""
    with connect() as conn:
        resume = conn.execute(
            "SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not resume:
        raise HTTPException(status_code=400, detail="Upload a resume first")
    try:
        return extract_profile(resume["raw_text"])
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

@app.post("/profile/import")
def import_profile(data: ProfileImport):
    """Fill empty profile fields and add positions that are not already saved.

    Never overwrites a value the user has entered.
    """
    current = load_profile()
    proposed = data.profile.model_dump()
    merged = {
        field: current[field] if current[field] else proposed[field]
        for field in PROFILE_FIELDS
    }
    update_profile(ProfileInput(**merged))
    existing = {
        (p["company"].strip().lower(), p["title"].strip().lower()) for p in load_positions()
    }
    added = 0
    for position in data.positions:
        key = (position.company.lower(), position.title.lower())
        if key not in existing:
            create_position(position)
            existing.add(key)
            added += 1
    return {"profile": load_profile(), "positions": load_positions(), "positions_added": added}

@app.get("/positions")
def list_positions():
    return load_positions()

@app.post("/positions", status_code=201)
def create_position(position: PositionInput):
    with connect() as conn:
        cur = conn.execute(
            """INSERT INTO positions (company, title, location, start_date, end_date, sort_order)
            VALUES (:company, :title, :location, :start_date, :end_date, :sort_order)""",
            position.model_dump()
        )
        row = conn.execute("SELECT * FROM positions WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)

@app.put("/positions/{position_id}")
def update_position(position_id: int, position: PositionInput):
    with connect() as conn:
        cur = conn.execute(
            """UPDATE positions SET company=:company, title=:title, location=:location,
            start_date=:start_date, end_date=:end_date, sort_order=:sort_order WHERE id=:id""",
            {**position.model_dump(), "id": position_id}
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Position not found")
        row = conn.execute("SELECT * FROM positions WHERE id=?", (position_id,)).fetchone()
    return dict(row)

@app.delete("/positions/{position_id}", status_code=204)
def delete_position(position_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM positions WHERE id=?", (position_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Position not found")

@app.post("/jobs")
def create_job(job: JobCreate):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO jobs(title, company, description, kind_of_role, link, location) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (job.title, job.company, job.description, job.kind_of_role, job.link, job.location)
        )
    return {"id": cur.lastrowid, "title": job.title, "company": job.company,
            "kind_of_role": job.kind_of_role}

@app.post("/jobs/import")
def import_job(posting: JobLink):
    """Read a posting from its link and propose the job's fields; saves nothing. A LinkedIn link
    is refused with the link to keep and the job already saved with it, if any."""
    if pasted_posting.is_linkedin(posting.link):
        number = pasted_posting.linkedin_number
        return JSONResponse(status_code=400, content={
            "detail": pasted_posting.LINKEDIN_REFUSED, "link": posting.link,
            "saved_job": number(posting.link) and find_saved(posting.link, list_jobs(), number)})
    try:
        if page := teamtailor.parse_link(posting.link):
            parse, proposal = teamtailor.parse_link, teamtailor.read_posting(posting.link, page)
        else:
            parse, proposal = parse_link, read_posting(posting.link)
    except SiteProblem as exc:
        raise HTTPException(status_code=exc.status, detail=f"{exc} {PASTE_INSTEAD}")
    return {**proposal, "saved_job": find_saved(posting.link, list_jobs(), parse)}

@app.post("/jobs/read-text")
def read_pasted_posting(posting: PostingText):
    """Propose a job's title, company and location from the posting's text; saves nothing."""
    try:
        return pasted_posting.read_text(posting.text)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

@app.get("/jobs")
def list_jobs():
    with connect() as conn:
        rows = conn.execute(
            "SELECT id,title,company,kind_of_role,created_at,status,link,location,notes,"
            "date_applied,follow_up_date FROM jobs ORDER BY id DESC"
        ).fetchall()
    return [serialize_job(row) for row in rows]

def serialize_job(row) -> dict:
    """A job, with whether its follow-up is due."""
    job = dict(row)
    follow_up = job["follow_up_date"]
    job["follow_up_due"] = (job["status"] in ("applied", "interviewing") and bool(follow_up)
                            and date.fromisoformat(follow_up) <= date.today())
    return job

def fetch_job(job_id: int):
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return serialize_job(row)

def require_kind(job: dict) -> None:
    if not job["kind_of_role"]:
        raise HTTPException(status_code=400, detail="Choose a kind of role for this job first")

def with_judge(output: dict, resume_text: str, evidence: list[dict], confirmed: Confirmations,
               ask_judge: bool = False) -> dict:
    """A checked draft or letter, with judge statuses and the sentences that need the user's
    attention."""
    output = add_statuses(output, resume_text, evidence, ask_judge)
    sentences = [s for passage in checked_passages(output) for s in passage]
    facts = source_facts(resume_text, list(confirmed.records))
    for sentence in sentences:
        if sentence["judge"] == FLAGGED:
            if confirmed.covers_sentence(sentence["text"], source_fact(sentence)):
                sentence["judge"] = CONFIRMED
            elif earlier := confirmed.earlier_sentence(sentence["text"], facts):
                sentence["judge_earlier_confirmation"] = earlier
        sentence["needs_attention"] = bool(sentence["flags"]) or sentence["judge"] == FLAGGED
    output["validation_summary"]["sentences"] = len(sentences)
    output["validation_summary"]["sentences_needing_attention"] = sum(
        s["needs_attention"] for s in sentences)
    return output

def checked_passages(output: dict) -> list[list[dict]]:
    """The checked sentences of a draft or letter, by passage."""
    items = output["suggested_bullets"] if "suggested_bullets" in output else output["paragraphs"]
    return [item["sentences"] for item in items] + [output.get("summary_sentences", [])]

@app.get("/jobs/{job_id}")
def get_job(job_id: int):
    return fetch_job(job_id)

@app.patch("/jobs/{job_id}")
def update_job(job_id: int, update: JobUpdate):
    """Change the fields given: the kind of role, or what is kept about the application."""
    changes = update.model_dump(mode="json", exclude_unset=True)
    with connect() as conn:
        # The names are those of JobUpdate, never the caller's own.
        cur = conn.execute(
            f"UPDATE jobs SET {', '.join(f'{field}=?' for field in changes)} WHERE id=?",
            (*changes.values(), job_id)
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")
    return fetch_job(job_id)

@app.get("/jobs/{job_id}/headline")
def get_headline(job_id: int):
    """The held title, and the headline the user approved for this job, if any. An approval
    lapses while the title or sources no longer support it."""
    job = fetch_job(job_id)
    with connect() as conn:
        row = conn.execute("SELECT * FROM headline_focus WHERE job_id=?", (job_id,)).fetchone()
    title = held_title(load_positions())
    chosen = json.loads(row["terms"]) if row else []
    applies = bool(row) and title == row["title"] and not unsupported_focus(job, chosen)
    return {"title": title, "terms": chosen if applies else [],
            "headline": headline(title, chosen) if applies else None,
            "lapsed": bool(row) and not applies, "profile_headline": load_profile()["headline"],
            "max_terms": MAX_APPROVED}

def unsupported_focus(job: dict, chosen: list[str]) -> list[str]:
    focus = FocusTerms(job["description"], *load_all_sources(job))
    return [term for term in chosen if focus.as_printed(term) != term]

@app.put("/jobs/{job_id}/headline")
def approve_headline(job_id: int, request: HeadlineInput):
    """Approve focus terms for this job's headline. None brings the profile headline back."""
    job = fetch_job(job_id)
    chosen = list(dict.fromkeys(request.terms))
    if len(chosen) > MAX_APPROVED:
        raise HTTPException(status_code=400, detail=f"Choose at most {MAX_APPROVED} terms")
    title = held_title(load_positions())
    if chosen and not title:
        raise HTTPException(status_code=400, detail="No held title found; add your positions in "
                            "the Master resume tab first")
    if refused := unsupported_focus(job, chosen):
        raise HTTPException(status_code=400, detail="Your sources do not support this as written: "
                            + "; ".join(refused))
    with connect() as conn:
        conn.execute("DELETE FROM headline_focus WHERE job_id=?", (job_id,))
        if chosen:
            conn.execute("INSERT INTO headline_focus (job_id, title, terms) VALUES (?, ?, ?)",
                         (job_id, title, json.dumps(chosen)))
    return get_headline(job_id)

def approved_headline(job: dict) -> str:
    """The headline to print instead of the profile's, or ""."""
    with connect() as conn:
        saved = conn.execute("SELECT 1 FROM headline_focus WHERE job_id=?", (job["id"],)).fetchone()
    return (get_headline(job["id"])["headline"] or "") if saved else ""

@app.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Job not found")

@app.post("/jobs/{job_id}/export")
def export_docx(job_id: int, request: ExportRequest):
    job = fetch_job(job_id)
    bullets = [b if isinstance(b, str) else b.model_dump() for b in request.bullets]
    has_bullets = any((b if isinstance(b, str) else b["text"]).strip() for b in bullets)
    if not request.summary and not has_bullets:
        raise HTTPException(status_code=400, detail="Nothing to export: add a summary or bullets")
    content = build_resume_docx(
        summary=request.summary,
        bullets=bullets,
        job_title=job["title"],
        company=job["company"] or "",
        keywords=request.keywords,
        template=request.template,
        profile=load_profile() if request.include_contact else None,
        positions=load_positions(),
        headline=approved_headline(job),
    )
    slug = re.sub(r"[^A-Za-z0-9]+", "-", job["title"]).strip("-").lower() or "resume"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="tailored-{slug}-{job_id}.docx"'},
    )

@app.post("/jobs/{job_id}/eval-case", status_code=201)
def save_eval_case(job_id: int, request: EvalCaseCapture):
    """Save this job, your resume, evidence and a generated draft and/or letter as an
    anonymised eval case in the git-ignored private cases folder."""
    if not request.draft and not request.letter:
        raise HTTPException(status_code=400, detail="Send a draft, a letter or both")
    job = fetch_job(job_id)
    with connect() as conn:
        resume = conn.execute(
            "SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1"
        ).fetchone()
        rows = conn.execute("SELECT * FROM experience_items ORDER BY id").fetchall()
    if not resume:
        raise HTTPException(status_code=400, detail="Upload a resume first")
    case, warnings = build_eval_case(
        request.name, job, resume["raw_text"], [serialize_experience(row) for row in rows],
        load_profile(), load_positions(), draft=request.draft, letter=request.letter,
        forbidden_terms=request.forbidden_terms, gap_terms=request.gap_terms,
        allowed_terms=request.allowed_terms,
    )
    try:
        path = write_case(case, settings.eval_private_dir)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"path": str(path), "warnings": warnings}

@app.post("/jobs/{job_id}/analyze")
def job_analysis(job_id: int):
    job = fetch_job(job_id)
    try:
        result = analyze_job(job["description"])
        result["checklist"] = fit.make_checklist(job["description"], *checklist_sources())
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    save_new(job_id, saved_work.ANALYSIS, result)
    return analysis_now(job_id, result)

def checklist_sources() -> tuple[str, list[dict]]:
    """The latest resume, "" for none, and every verified record."""
    with connect() as conn:
        resume = conn.execute("SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1").fetchone()
        records = conn.execute(
            "SELECT * FROM experience_items WHERE verified=1 ORDER BY id").fetchall()
    return resume["raw_text"] if resume else "", [serialize_experience(row) for row in records]

def analysis_now(job_id: int, analysis: dict) -> dict:
    """A saved analysis with its checklist as it is now; those of earlier versions have none."""
    if "checklist" not in analysis:
        return analysis
    return {**analysis, "checklist": fit.checklist_now(
        analysis["checklist"], saved_work.load_marks(job_id), *checklist_sources())}

@app.put("/jobs/{job_id}/marks", status_code=204)
def save_mark(job_id: int, request: MarkInput):
    """Save whether the user meets one requirement of the checklist, in their own judgement."""
    fetch_job(job_id)
    analysis = saved_work.load(job_id)["analysis"] or {}
    if not any(item["words"] == request.words
               for item in analysis.get("checklist", {}).get("requirements", [])):
        raise HTTPException(status_code=404, detail="The checklist has no such requirement")
    saved_work.keep_mark(job_id, request.words, request.mark)

def save_new(job_id: int, name: str, output: dict) -> dict:
    """Save what was generated for a job, before answering: the page may be gone by then."""
    try:
        saved_work.keep_new(job_id, name, output)
    except saved_work.JobGone as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc
    return output

@app.get("/jobs/{job_id}/saved-work")
def get_saved_work(job_id: int):
    """The job's analysis, draft and letter. The draft and letter are as they were saved, so
    re-check them before showing them."""
    fetch_job(job_id)
    work = saved_work.load(job_id)
    if work["analysis"]:
        work["analysis"] = analysis_now(job_id, work["analysis"])
    return work

@app.put("/jobs/{job_id}/draft")
def save_draft(job_id: int, request: DraftSave):
    """Save the user's edits and choices."""
    require_bullets(request.draft)
    return save_changed(job_id, saved_work.DRAFT, request.draft, request)

@app.put("/jobs/{job_id}/cover-letter")
def save_letter(job_id: int, request: LetterSave):
    split_letter(request.letter)
    return save_changed(job_id, saved_work.LETTER, request.letter, request)

def save_changed(job_id: int, name: str, output: dict, request: DraftSave | LetterSave) -> dict:
    fetch_job(job_id)
    try:
        return {"version": saved_work.keep_changed(
            job_id, name, output, request.choices, request.version)}
    except saved_work.NothingSaved as exc:
        raise HTTPException(status_code=404, detail=f"This job has no saved {name}") from exc
    except saved_work.NewerSaved as exc:
        raise HTTPException(status_code=409, detail=f"A newer version of this {name} is saved"
                            ) from exc

@app.post("/jobs/{job_id}/tailor")
def tailor(job_id: int):
    job = fetch_job(job_id)
    require_kind(job)
    # Only verified records may influence generated content. Unverified records
    # remain stored in the library for the user to validate later.
    resume_text, evidence, retrieval = load_sources(job["description"])
    confirmed = load_confirmations()
    try:
        draft = sentence_checks.tailor_resume(job["description"], resume_text, evidence, confirmed)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    draft["retrieval"] = retrieval
    suggest_positions(draft, evidence, load_positions())
    return save_new(job_id, saved_work.DRAFT, with_judge(
        with_suggestions(job, draft), resume_text, evidence, confirmed))

def with_suggestions(job: dict, draft: dict) -> dict:
    """A checked draft with focus terms for its headline and the resume lines it leaves out."""
    resume_text, evidence = load_all_sources(job)
    draft["focus_terms"] = FocusTerms(job["description"], resume_text, evidence).suggest(
        draft.get("keywords_to_consider") or [])
    draft["left_out"] = [line.as_dict() for line in left_out_lines(
        draft, resume_text, load_positions())]
    return draft

@app.post("/jobs/{job_id}/recheck")
def recheck_draft(job_id: int, request: DraftRecheck):
    """Re-run the evidence checks on a draft's current text, e.g. after editing
    bullets or confirming words, without calling the model. Uses the evidence
    records the draft was generated from that are still verified."""
    job = fetch_job(job_id)
    return check_draft(job, request.draft, load_confirmations())

def require_bullets(draft: dict) -> None:
    if not isinstance(draft.get("suggested_bullets"), list):
        raise HTTPException(status_code=400, detail="Draft has no suggested_bullets")

def check_draft(job: dict, draft: dict, confirmed, ask_judge: bool = False) -> dict:
    require_bullets(draft)
    resume_text, evidence, _ = load_sources(
        job["description"], set(draft.get("evidence_index") or {})
    )
    draft = sentence_checks.validate_draft(draft, job["description"], resume_text, evidence, confirmed)
    return with_judge(with_suggestions(job, draft), resume_text, evidence, confirmed, ask_judge)

@app.post("/jobs/{job_id}/judge")
def judge_sentences(job_id: int, request: JudgeInput):
    """Check a draft or letter again and ask the judge model about the sentences it has not
    answered yet. Slow, so drafting and re-checking leave it to this request. Sentences the
    model cannot judge are marked as not fully checked."""
    job = fetch_job(job_id)
    require_one_output(request)
    confirmed = load_confirmations()
    if request.draft is not None:
        return check_draft(job, request.draft, confirmed, ask_judge=True)
    return check_letter(job, request.letter, confirmed, ask_judge=True)

@app.post("/jobs/{job_id}/revise")
def revise(job_id: int, request: ReviseInput):
    """Change one sentence and check the draft or letter again, without calling the model:
    replace it (an empty text removes it), give it its source's wording, move it under the
    right employer, or add the user's own after it. Or add a left-out resume line to a draft.
    Returns the draft or letter, and where the sentence is now."""
    job = fetch_job(job_id)
    require_one_output(request)
    confirmed = load_confirmations()
    if request.draft is not None:
        name, output, check = "draft", request.draft, check_draft
    else:
        name, output, check = "letter", request.letter, check_letter
    output = check(job, output, confirmed)
    index = request.index
    try:
        sentence = change_sentence(job, output, request)
    except revisions.Refused as exc:
        raise refusal(exc) from exc
    output = check(job, output, confirmed)
    if request.action in ("add", "move"):
        index = revisions.take_changed(output)
    elif request.action == "add_line":
        index = len(output["suggested_bullets"]) - 1
    return {name: output, "selected": None if sentence is None else {
        "part": request.part, "index": index, "sentence": sentence}}

def change_sentence(job: dict, output: dict, request: ReviseInput) -> int | None:
    """Make the change to a checked draft or letter. Returns the sentence's number."""
    place = (request.part, request.index, request.sentence)
    if request.action == "replace":
        return revisions.replace(output, *place, request.text)
    if request.action == "add_line":
        if request.part != "bullet" or not request.source or "suggested_bullets" not in output:
            raise revisions.Refused("Send a draft and the resume line to add as a bullet")
        add_line(output, SourceFact(**request.source.model_dump()), load_all_sources(job)[0],
                 load_positions())
        return 0
    if request.action != "source_wording" and request.part != "paragraph":
        raise revisions.Refused("Only a letter's sentences can be moved or added")
    if request.action == "add":
        return revisions.add(output, *place[1:], request.text)
    resume_text, evidence = load_all_sources(job)
    facts = source_facts(resume_text, evidence)
    if request.action == "source_wording":
        shown = request.source and SourceFact(**request.source.model_dump())
        source = shown and next((fact for fact in facts if fact.record_id == shown.record_id
                                 and same_fact(fact, shown)), None)
        if not source:
            raise revisions.Missing("This source has changed; re-check the draft first")
        return revisions.use_source(output, *place, source, facts)
    sentences = revisions.passage(output, "paragraph", request.index)[0]["sentences"]
    if request.sentence is None or request.sentence >= len(sentences):
        raise revisions.Missing("This sentence has changed; re-check the letter first")
    return revisions.move(output, *place[1:], sentences[request.sentence], facts)

def require_one_output(request: JudgeInput | SentenceInput | ReviseInput):
    if (request.draft is None) == (request.letter is None):
        raise HTTPException(status_code=400, detail="Send either a draft or a letter")

def confirmed_source(row) -> SourceFact:
    return SourceFact(row["source_text"], row["employer"], row["record_id"])

def load_confirmations() -> Confirmations:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM word_confirmations ORDER BY id").fetchall()
        sentences = conn.execute("SELECT * FROM sentence_confirmations ORDER BY id").fetchall()
    return Confirmations(
        words=tuple(WordConfirmation(row["term_key"], confirmed_source(row)) for row in rows),
        sentences=tuple(sentence_confirmation(row) for row in sentences),
        everywhere=words_confirmed_everywhere(),
        records=load_verified_records())

def sentence_confirmation(row) -> SentenceConfirmation:
    return SentenceConfirmation(
        row["sentence"], confirmed_source(row) if row["source_text"] is not None else None)

def load_verified_records() -> tuple[dict, ...]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM experience_items WHERE verified=1 ORDER BY id").fetchall()
    return tuple(serialize_experience(row) for row in rows)

@app.post("/jobs/{job_id}/confirmations", status_code=201)
def confirm_word(job_id: int, request: WordConfirmationInput):
    """Confirm a borderline rewording for the source fact it describes. The draft is
    checked again here, so only what the checks call confirmable can be confirmed."""
    job = fetch_job(job_id)
    sentences = shown_sentences(check_unconfirmed(job, request), request)
    key = canonical(request.word)
    flags = [f for s in sentences for f in s["flags"] if canonical(f["word"]) == key]
    if not flags:
        raise HTTPException(status_code=400, detail="This word is not flagged in this sentence")
    if not all(f["confirmable"] for f in flags):
        raise HTTPException(status_code=400, detail="This flag cannot be confirmed; "
                            "edit the sentence or its source instead")
    source = source_fact(sentences[0])
    with connect() as conn:
        same_word = conn.execute(
            "SELECT * FROM word_confirmations WHERE term_key=?", (key,)).fetchall()
        row = next((r for r in same_word if same_fact(confirmed_source(r), source)), None)
        if not row:
            cur = conn.execute(
                """INSERT INTO word_confirmations (term_key, word, record_id, source_text, employer)
                VALUES (?, ?, ?, ?, ?)""",
                (key, flags[0]["word"], source.record_id, source.text, source.employer))
            row = conn.execute("SELECT * FROM word_confirmations WHERE id=?",
                               (cur.lastrowid,)).fetchone()
    return serialize_confirmation(row)

def check_unconfirmed(job: dict, request: SentenceInput) -> dict:
    """The draft or letter of a request, checked again here. Without the confirmations, so
    that what was confirmed before is found too."""
    require_one_output(request)
    nothing = Confirmations(records=load_verified_records())
    if request.draft is not None:
        return check_draft(job, request.draft, nothing)
    return check_letter(job, request.letter, nothing)

def shown_sentences(checked: dict, request: SentenceInput) -> list[dict]:
    """The sentences that a request is about. The same one may stand in several places."""
    shown = request.source and SourceFact(**request.source.model_dump())
    sentences = [
        s for passage in checked_passages(checked) for s in passage if s["text"] == request.sentence
        and (same_fact(shown, source_fact(s)) if shown and s["source"]
             else not shown and not s["source"])]
    if not sentences:
        raise HTTPException(status_code=409, detail="This sentence or its source has changed; "
                            "re-check the draft first")
    return sentences

def source_fact(sentence: dict) -> SourceFact | None:
    """The source fact of a checked sentence, if it has one."""
    source = sentence["source"]
    return source and SourceFact(source["text"], source["employer"], source["record_id"])

def serialize_confirmation(row) -> dict:
    return {"id": row["id"], "word": row["word"], "created_at": row["created_at"],
            "source": confirmed_source(row).as_dict()}

def current_facts() -> list[SourceFact]:
    """The facts of the latest resume and every record, verified or not."""
    with connect() as conn:
        resume = conn.execute("SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1").fetchone()
        records = conn.execute("SELECT * FROM experience_items").fetchall()
    return source_facts(resume["raw_text"] if resume else "", [dict(r) for r in records])

@app.get("/confirmations")
def list_confirmations():
    """Every confirmation, with whether its source is still as it was then."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM word_confirmations ORDER BY word, id").fetchall()
    facts = current_facts()
    return [{**serialize_confirmation(row),
             "applies": any(same_fact(confirmed_source(row), fact) for fact in facts)}
            for row in rows]

@app.delete("/confirmations/{confirmation_id}", status_code=204)
def delete_confirmation(confirmation_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM word_confirmations WHERE id=?", (confirmation_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Confirmation not found")

@app.post("/jobs/{job_id}/sentence-confirmations", status_code=201)
def confirm_sentence(job_id: int, request: SentenceInput):
    """Confirm that a whole sentence is accurate, although the judge flagged it. Clears no
    other flag."""
    job = fetch_job(job_id)
    sentence = flagged_by_judge(shown_sentences(check_unconfirmed(job, request), request))
    source = source_fact(sentence)
    with connect() as conn:
        rows = conn.execute("SELECT * FROM sentence_confirmations").fetchall()
        row = next((r for r in rows if sentence_confirmation(r).covers(sentence["text"], source)),
                   None)
        if not row:
            cur = conn.execute(
                """INSERT INTO sentence_confirmations (sentence, record_id, source_text, employer)
                VALUES (?, ?, ?, ?)""",
                (sentence["text"], source and source.record_id, source and source.text,
                 source.employer if source else ""))
            row = conn.execute("SELECT * FROM sentence_confirmations WHERE id=?",
                               (cur.lastrowid,)).fetchone()
    return serialize_sentence_confirmation(row)

def flagged_by_judge(sentences: list[dict]) -> dict:
    """The first of these sentences that the judge flagged."""
    found = next((s for s in sentences if s["judge"] == FLAGGED), None)
    if not found:
        raise HTTPException(status_code=400, detail="The judge model did not flag this sentence")
    return found

@app.post("/jobs/{job_id}/explain")
def explain_flag(job_id: int, request: SentenceInput):
    """Ask the general model why the judge may have flagged one sentence (one model call).
    The answer can be wrong, and never adds or removes a flag."""
    job = fetch_job(job_id)
    checked = check_unconfirmed(job, request)
    sentence = flagged_by_judge(shown_sentences(checked, request))
    resume_text, evidence, _ = load_sources(
        job["description"], set(checked.get("evidence_index") or {}))
    try:
        return {"explanation": explain(sentence, checked, resume_text, evidence)}
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

def serialize_sentence_confirmation(row) -> dict:
    source = sentence_confirmation(row).source
    return {"id": row["id"], "sentence": row["sentence"], "created_at": row["created_at"],
            "source": source and source.as_dict()}

@app.get("/sentence-confirmations")
def list_sentence_confirmations():
    """Every confirmed sentence, with whether its source is still as it was then."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM sentence_confirmations ORDER BY id").fetchall()
    facts = current_facts()
    return [{**serialize_sentence_confirmation(row),
             "applies": sentence_confirmation(row).source_unchanged(facts)} for row in rows]

@app.delete("/sentence-confirmations/{confirmation_id}", status_code=204)
def delete_sentence_confirmation(confirmation_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM sentence_confirmations WHERE id=?", (confirmation_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Confirmation not found")

def words_confirmed_everywhere() -> frozenset[str]:
    with connect() as conn:
        return frozenset(row["term_key"] for row in conn.execute("SELECT term_key FROM accepted_terms"))

@app.get("/accepted-terms")
def list_accepted_terms():
    """Words the user once confirmed for all their work. They clear no flags; a flag on one
    mentions that it was confirmed before."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, word, kind, note, created_at FROM accepted_terms ORDER BY word, kind"
        ).fetchall()
    return [dict(row) for row in rows]

@app.delete("/accepted-terms/{term_id}", status_code=204)
def delete_accepted_term(term_id: int):
    with connect() as conn:
        cur = conn.execute("DELETE FROM accepted_terms WHERE id=?", (term_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Accepted term not found")


def load_sources(job_description: str, used_ids: set[str] | None = None):
    """The latest resume text and the verified evidence for a job.

    With used_ids (a draft's evidence_index keys), only those records, if still
    verified; otherwise the records retrieval selects for the job description.
    Returns (resume_text, evidence, retrieval).
    """
    with connect() as conn:
        resume = conn.execute(
            "SELECT raw_text FROM resumes ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not resume:
            raise HTTPException(status_code=400, detail="Upload a resume first")
        rows = conn.execute(
            "SELECT * FROM experience_items WHERE verified=1 ORDER BY id"
        ).fetchall()
        records = [serialize_experience(row) for row in rows]
        if used_ids is not None:
            evidence = [r for r in records if not used_ids or str(r["id"]) in used_ids]
            return resume["raw_text"], evidence, None
        evidence, retrieval = select_evidence(conn, records, job_description)
    return resume["raw_text"], evidence, retrieval

@app.get("/change-reasons")
def list_change_reasons():
    """The user's saved reason for changing role, for each kind of role; "" for none."""
    with connect() as conn:
        rows = conn.execute("SELECT kind_of_role, reason FROM change_reasons").fetchall()
    return {**dict.fromkeys(get_args(KindOfRole), ""),
            **{row["kind_of_role"]: row["reason"] for row in rows}}

@app.put("/change-reasons/{kind_of_role}")
def save_change_reason(kind_of_role: KindOfRole, request: ChangeReasonInput):
    """Save the reason offered for new letters of a kind of role."""
    with connect() as conn:
        conn.execute(
            """INSERT INTO change_reasons (kind_of_role, reason) VALUES (?, ?)
            ON CONFLICT(kind_of_role) DO UPDATE SET reason=excluded.reason,
            updated_at=CURRENT_TIMESTAMP""", (kind_of_role, request.reason))
    return list_change_reasons()

@app.post("/jobs/{job_id}/cover-letter/facts")
def suggest_letter_facts(job_id: int):
    """Suggest the source facts for a short letter (one model call), beside every other
    fact the user may choose instead."""
    job = fetch_job(job_id)
    require_kind(job)
    resume_text, evidence = load_all_sources(job)
    try:
        return short_letters.suggest_facts(job["description"], resume_text, evidence)
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

def load_all_sources(job: dict) -> tuple[str, list[dict]]:
    """The resume and every verified record, since the user may choose any of them."""
    resume_text, evidence, _ = load_sources(job["description"], used_ids=set())
    return resume_text, evidence

def kept_facts(facts: list[SourceFactInput], resume_text: str,
               evidence: list[dict]) -> list[LetterFact]:
    usable = usable_facts(resume_text, evidence)
    kept: list[LetterFact] = []
    for shown in facts:
        fact = find_fact(SourceFact(**shown.model_dump()), usable)
        if not fact:
            raise HTTPException(status_code=409, detail="A chosen fact has changed in your "
                                "sources since; suggest facts again")
        if fact not in kept:
            kept.append(fact)
    if not MIN_FACTS <= count_work(kept) <= MAX_FACTS:
        raise HTTPException(status_code=400, detail=f"Choose {MIN_FACTS} to {MAX_FACTS} facts; "
                            f"{count_work(kept)} chosen. Study and unpaid work does not count")
    return kept

@app.post("/jobs/{job_id}/cover-letter")
def cover_letter(job_id: int, request: LetterInput | None = None):
    """Write a letter from the facts the user kept. The user's reason for changing role is
    added after."""
    request = request or LetterInput()
    job = fetch_job(job_id)
    require_kind(job)
    if request.facts is None:
        raise HTTPException(status_code=400, detail="Choose the facts for this letter first")
    resume_text, evidence = load_all_sources(job)
    facts = kept_facts(request.facts, resume_text, evidence)
    confirmed = load_confirmations()
    try:
        letter = short_letters.write_cover_letter(
            job["description"], job["title"], job["company"] or "", resume_text, evidence,
            confirmed, facts=facts,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    if request.gaps:
        letter["gaps"] = request.gaps
    return save_new(job_id, saved_work.LETTER, with_reason(
        with_judge(letter, resume_text, evidence, confirmed), request.reason))

@app.post("/jobs/{job_id}/cover-letter/recheck")
def recheck_cover_letter(job_id: int, request: LetterRecheck):
    """Re-run the checks on an edited letter without calling the model."""
    job = fetch_job(job_id)
    return check_letter(job, request.letter, load_confirmations())

def split_letter(letter: dict) -> tuple[dict, str]:
    """A letter from a request without the user's reason for changing role, and the reason."""
    if not isinstance(letter.get("paragraphs"), list):
        raise HTTPException(status_code=400, detail="Letter has no paragraphs")
    return without_reason(letter)

def check_letter(job: dict, letter: dict, confirmed, ask_judge: bool = False) -> dict:
    letter, reason = split_letter(letter)
    resume_text, evidence, _ = load_sources(
        job["description"], set(letter.get("evidence_index") or {})
    )
    letter = short_letters.validate_letter(
        letter, job["description"], job["title"], job["company"] or "", resume_text,
        evidence, confirmed,
    )
    return with_reason(with_judge(letter, resume_text, evidence, confirmed, ask_judge), reason)

@app.post("/jobs/{job_id}/cover-letter/export")
def export_cover_letter(job_id: int, request: LetterExport):
    job = fetch_job(job_id)
    if not any(p.strip() for p in request.paragraphs):
        raise HTTPException(status_code=400, detail="Nothing to export: the letter is empty")
    content = build_cover_letter_docx(
        paragraphs=request.paragraphs,
        profile=load_profile() if request.include_contact else None,
        job_title=job["title"],
        company=job["company"] or "",
        greeting=request.greeting,
        closing=request.closing,
        date_text=f"{date.today():%B} {date.today().day}, {date.today():%Y}",
    )
    slug = re.sub(r"[^A-Za-z0-9]+", "-", job["title"]).strip("-").lower() or "letter"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="cover-letter-{slug}-{job_id}.docx"'},
    )
