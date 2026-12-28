"""The analysis, resume draft and letter that are kept for each job: one of each.

What is kept is JSON as the API returned it or as the page sent it. A draft or letter has a
version that grows with every save, so a page holding an older one cannot overwrite a newer.
"""
import json
import sqlite3
from backend.app.db import connect

ANALYSIS, DRAFT, LETTER = "analysis", "draft", "letter"


class JobGone(Exception):
    """The job was deleted while its work was being made."""


class NothingSaved(Exception):
    """There is no draft or letter to change."""


class NewerSaved(Exception):
    """The draft or letter was changed or replaced since the version that was given."""


def keep_new(job_id: int, name: str, output: dict) -> None:
    """Keep new work in place of the old, without the choices the user made for that."""
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO saved_work (job_id, name, output) VALUES (?, ?, ?)
                ON CONFLICT(job_id, name) DO UPDATE SET output=excluded.output, choices=NULL,
                version=version+1, updated_at=CURRENT_TIMESTAMP""",
                (job_id, name, json.dumps(output)))
    except sqlite3.IntegrityError as exc:
        raise JobGone from exc


def keep_changed(job_id: int, name: str, output: dict, choices: dict | None, version: int) -> int:
    """Keep the user's changes to this version. Returns the new version."""
    with connect() as conn:
        changed = conn.execute(
            """UPDATE saved_work SET output=?, choices=?, version=version+1,
            updated_at=CURRENT_TIMESTAMP WHERE job_id=? AND name=? AND version=?""",
            (json.dumps(output), json.dumps(choices), job_id, name, version)).rowcount
        if not changed:
            exists = conn.execute("SELECT 1 FROM saved_work WHERE job_id=? AND name=?",
                                  (job_id, name)).fetchone()
            raise NewerSaved if exists else NothingSaved
    return version + 1


def load(job_id: int) -> dict:
    """The job's work by name; None for what it does not have."""
    with connect() as conn:
        rows = {row["name"]: row for row in conn.execute(
            "SELECT * FROM saved_work WHERE job_id=?", (job_id,))}
    work = {ANALYSIS: json.loads(rows[ANALYSIS]["output"]) if ANALYSIS in rows else None}
    for name in (DRAFT, LETTER):
        row = rows.get(name)
        work[name] = row and {name: json.loads(row["output"]), "version": row["version"],
                              "choices": json.loads(row["choices"] or "null")}
    return work


# --- The user's marks on the checklist ---------------------------------------------------
# Kept apart from the analysis, so that they stay when the job is analyzed again.

def keep_mark(job_id: int, words: str, mark: str | None) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM requirement_marks WHERE job_id=? AND words=?", (job_id, words))
        if mark:
            conn.execute("INSERT INTO requirement_marks VALUES (?, ?, ?)", (job_id, words, mark))


def load_marks(job_id: int) -> dict[str, str]:
    with connect() as conn:
        return {row["words"]: row["mark"] for row in conn.execute(
            "SELECT words, mark FROM requirement_marks WHERE job_id=?", (job_id,))}
