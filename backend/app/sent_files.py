"""The files the user says they sent for a job, kept byte for byte.

A sent file is a record, not a source: nothing here is read by drafting, the checks or the
judge.
"""
import io
import re
import unicodedata
import zipfile
import zlib
from datetime import date
from urllib.parse import quote

import pymupdf
from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from backend.app.db import connect

MAX_MB = 10
MAX_BYTES = MAX_MB * 1024 * 1024
MAX_NAME = 150  # characters, with the extension
MEDIA_TYPES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
}
# What a DOCX says its main part is. Templates and documents with macros say something else.
DOCX_MAIN_PART = MEDIA_TYPES["docx"].encode() + b".main+xml"
# Everything but the content, which only a download returns.
DETAILS = "id, job_id, filename, length(content) AS size, added_on"

router = APIRouter(prefix="/jobs/{job_id}/sent-files")


@router.post("", status_code=201)
def mark_as_sent(job_id: int, file: UploadFile = File(...)):
    """Keep a file as sent for this job. A saved job becomes applied, today unless it already
    has a date. A file that is already kept under the same name is not kept twice."""
    filename, extension = clean_name(file.filename or "")
    content = file.file.read(MAX_BYTES + 1)
    check_content(extension, content)
    today = date.today().isoformat()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # so that two clicks at once keep one file
        require_job(conn, job_id)
        kept = conn.execute(
            "SELECT id FROM sent_files WHERE job_id=? AND filename=? AND content=?",
            (job_id, filename, content)).fetchone()
        file_id = kept["id"] if kept else conn.execute(
            "INSERT INTO sent_files(job_id, filename, content, added_on) VALUES (?, ?, ?, ?)",
            (job_id, filename, content, today)).lastrowid
        conn.execute(
            "UPDATE jobs SET status='applied', date_applied=COALESCE(date_applied, ?) "
            "WHERE id=? AND status='saved'", (today, job_id))
        return dict(conn.execute(
            f"SELECT {DETAILS} FROM sent_files WHERE id=?", (file_id,)).fetchone())


@router.get("")
def list_sent_files(job_id: int):
    with connect() as conn:
        require_job(conn, job_id)
        rows = conn.execute(f"SELECT {DETAILS} FROM sent_files WHERE job_id=? ORDER BY id",
                            (job_id,)).fetchall()
    return [dict(row) for row in rows]


@router.get("/{file_id}")
def download_sent_file(job_id: int, file_id: int):
    with connect() as conn:
        row = conn.execute("SELECT filename, content FROM sent_files WHERE id=? AND job_id=?",
                           (file_id, job_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Sent file not found")
    return Response(content=row["content"],
                    media_type=MEDIA_TYPES[row["filename"].rpartition(".")[2]],
                    headers={"Content-Disposition": disposition(row["filename"]),
                             "X-Content-Type-Options": "nosniff"})


@router.delete("/{file_id}", status_code=204)
def delete_sent_file(job_id: int, file_id: int):
    """Delete a file added by mistake. The job's status and date stay as they are."""
    with connect() as conn:
        cur = conn.execute("DELETE FROM sent_files WHERE id=? AND job_id=?", (file_id, job_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Sent file not found")


def require_job(conn, job_id: int) -> None:
    if not conn.execute("SELECT 1 FROM jobs WHERE id=?", (job_id,)).fetchone():
        raise HTTPException(status_code=404, detail="Job not found")


def clean_name(name: str) -> tuple[str, str]:
    """A file name without folders or invisible characters, and its extension."""
    name = re.split(r"[/\\]", name)[-1]
    name = "".join(c for c in unicodedata.normalize("NFC", name) if c.isprintable())
    stem, _, extension = name.rpartition(".")
    extension = extension.lower()
    if extension not in MEDIA_TYPES:
        raise HTTPException(status_code=400, detail="Only a DOCX or PDF file can be kept as sent")
    stem = stem.strip(" .")[:MAX_NAME - len(extension) - 1] or "sent-file"
    return f"{stem}.{extension}", extension


def disposition(filename: str) -> str:
    """The download header: a plain name for every client, and the exact one, encoded."""
    plain = re.sub(r"[^A-Za-z0-9 ._()-]", "_", filename)
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(filename, safe='')}"


def check_content(extension: str, content: bytes) -> None:
    """Refuse a file that is too large, or is not what its name says."""
    if len(content) > MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"The file is larger than {MAX_MB} MB")
    if not content:
        raise HTTPException(status_code=400, detail="The file is empty")
    if not (is_pdf(content) if extension == "pdf" else is_docx(content)):
        raise HTTPException(status_code=400, detail=(
            f"This is not a {extension.upper()} file that can be opened, although its name "
            f"ends in .{extension}"))


def is_pdf(content: bytes) -> bool:
    if b"%PDF-" not in content[:1024]:
        return False
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            # The pages of a file with a password cannot be counted.
            return bool(document.is_pdf and (document.needs_pass or document.page_count))
    except (RuntimeError, ValueError):
        return False


def is_docx(content: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            with archive.open("[Content_Types].xml") as types:
                # Limited, since a small archive can hold a very large file.
                return DOCX_MAIN_PART in types.read(1024 * 1024)
    except (zipfile.BadZipFile, zlib.error, KeyError, RuntimeError, ValueError, OSError,
            EOFError):
        return False
