"""The watchlist: the companies whose boards the user asked the app to read, and the postings
found there. A board is only read when its company is added or checked."""
import json
import sqlite3
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from backend.app.boards import find_board, name_of, read_board
from backend.app.db import connect
from backend.app.job_sites import Board, PostingLink, SiteProblem, parse_link
from backend.app.posting_filters import make_filter
from backend.app.schemas import COMPANY_MAX, CompanyLink, CompanyName

router = APIRouter()

# Whether posting p was first seen in the latest complete check of its company c, and that was
# not the first check.
NEW = "(p.first_seen = c.last_read AND c.last_read <> c.first_read)"
# Whether posting p of company c is open and the user has not decided on it. Needs know_saved.
TO_DECIDE = """(p.open AND p.id NOT IN (SELECT posting FROM not_interested)
    AND NOT is_saved(c.site, c.board_key, p.posting_id))"""
COMPANIES = f"""
    SELECT c.*, count(p.id) AS open_postings, coalesce(sum({NEW}), 0) AS new_postings
    FROM watched_companies c LEFT JOIN board_postings p ON p.company_id = c.id AND {TO_DECIDE}"""


def know_saved(conn) -> None:
    """Let queries on this connection ask is_saved(site, board_key, posting_id): whether a job
    has the link of that posting, however it is written."""
    links = {parse_link(row["link"]) for row in conn.execute("SELECT link FROM jobs WHERE link <> ''")}
    saved = {(link.board.site, link.board.key, link.posting_id) for link in links if link}
    conn.create_function("is_saved", 3, lambda *posting: posting in saved)


@router.post("/watchlist", status_code=201)
def add_company(request: CompanyLink):
    """Watch the company of a board, after reading that board once."""
    try:
        board = find_board(request.link)
        with connect() as conn:
            refuse_known(conn, board)
        given_name, postings = read_board(board)
    except SiteProblem as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        refuse_known(conn, board)  # it may have been added while the site answered
        company_id = conn.execute(
            "INSERT INTO watched_companies(site, board_key, board, eu, name) VALUES (?, ?, ?, ?, ?)",
            (board.site, board.key, board.name, board.eu,
             name_of(board, given_name)[:COMPANY_MAX].strip())).lastrowid
        keep_postings(conn, company_id, postings)
        return {**fetch_company(conn, company_id), "name_guessed": not given_name}


@router.post("/watchlist/{company_id}/check")
def check_company(company_id: int):
    """Read the company's board again. If that fails, its postings stay as they were and the
    answer gives the reason as "problem"."""
    with connect() as conn:
        board = board_of(fetch_row(conn, company_id))
    try:
        _, postings = read_board(board)
        problem = ""
    except SiteProblem as exc:
        problem = str(exc)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        fetch_row(conn, company_id)  # it may have been removed while the site answered
        if problem:
            conn.execute("UPDATE watched_companies SET problem=? WHERE id=?", (problem, company_id))
        else:
            keep_postings(conn, company_id, postings)
        return fetch_company(conn, company_id)


@router.patch("/watchlist/{company_id}")
def rename_company(company_id: int, request: CompanyName):
    with connect() as conn:
        conn.execute("UPDATE watched_companies SET name=? WHERE id=?", (request.name, company_id))
        return fetch_company(conn, company_id)


def refuse_known(conn, board: Board) -> None:
    known = conn.execute("SELECT name FROM watched_companies WHERE site=? AND board_key=?",
                         (board.site, board.key)).fetchone()
    if known:
        raise HTTPException(status_code=409, detail=(
            f"This board is already on your watchlist, as “{known['name']}”."))


def keep_postings(conn, company_id: int, postings) -> None:
    """Replace the company's open postings with those just read. Closed ones are kept, so that
    one that reopens is not taken for new."""
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    conn.execute("UPDATE board_postings SET open=0 WHERE company_id=?", (company_id,))
    conn.executemany(
        """INSERT INTO board_postings
        (company_id, posting_id, title, places, remote, date, first_seen, open)
        VALUES (?, ?, ?, ?, ?, ?, ?, 1)
        ON CONFLICT(company_id, posting_id) DO UPDATE SET title=excluded.title,
        places=excluded.places, remote=excluded.remote, date=excluded.date, open=1""",
        [(company_id, p.posting_id, p.title, json.dumps(p.places), p.remote, p.date, now)
         for p in postings])
    conn.execute(
        "UPDATE watched_companies SET last_read=?, first_read=COALESCE(first_read, ?), problem='' "
        "WHERE id=?", (now, now, company_id))


@router.get("/watchlist")
def list_companies():
    with connect() as conn:
        know_saved(conn)
        rows = conn.execute(f"{COMPANIES} GROUP BY c.id ORDER BY c.name COLLATE NOCASE, c.id").fetchall()
    return [serialize_company(row) for row in rows]


def fetch_company(conn, company_id: int) -> dict:
    return serialize_company(fetch_row(conn, company_id))


def fetch_row(conn, company_id: int):
    know_saved(conn)
    row = conn.execute(f"{COMPANIES} WHERE c.id=? GROUP BY c.id", (company_id,)).fetchone()
    if not row:
        raise not_watched()
    return row


def not_watched():
    return HTTPException(status_code=404, detail="This company is not on your watchlist")


def board_of(row) -> Board:
    return Board(row["site"], row["board_key"], row["board"], bool(row["eu"]))


def serialize_company(row) -> dict:
    return {**{name: row[name] for name in (
        "id", "name", "site", "last_read", "problem", "open_postings",
        "new_postings")},
        "link": board_of(row).link}


@router.delete("/watchlist/{company_id}", status_code=204)
def remove_company(company_id: int):
    """Stop watching a company and forget its postings and what was decided on them. Saved jobs stay."""
    with connect() as conn:
        if not conn.execute("DELETE FROM watched_companies WHERE id=?", (company_id,)).rowcount:
            raise not_watched()


@router.get("/found-postings")
def list_found_postings():
    """The open postings of all watched companies that the user has not decided on: new ones
    first, then by date. Those that the user's filters hide are marked, not left out."""
    with connect() as conn:
        know_saved(conn)
        hides = make_filter(conn)
        rows = conn.execute(f"""
            SELECT p.*, c.name AS company, c.site, c.board_key, c.board, c.eu,
                {NEW} AS new
            FROM board_postings p JOIN watched_companies c ON c.id = p.company_id
            WHERE {TO_DECIDE} ORDER BY new DESC, p.date DESC, p.id""").fetchall()
    postings = [serialize_posting(row) for row in rows]
    return [{**posting, "hidden": hides(posting)} for posting in postings]


@router.get("/not-interested")
def list_not_interested():
    """The postings marked "Not interested", also closed ones, the latest decision first."""
    with connect() as conn:
        rows = conn.execute(f"""
            SELECT p.*, c.name AS company, c.site, c.board_key, c.board, c.eu, {NEW} AS new
            FROM not_interested n JOIN board_postings p ON p.id = n.posting
                JOIN watched_companies c ON c.id = p.company_id
            ORDER BY n.id DESC""").fetchall()
    return [{**serialize_posting(row), "open": bool(row["open"])} for row in rows]


@router.put("/found-postings/{posting}/not-interested", status_code=204)
def mark_not_interested(posting: int):
    """Hide a posting for good, also if it closes and reopens."""
    with connect() as conn:
        require_posting(conn, posting)
        conn.execute("INSERT OR IGNORE INTO not_interested(posting) VALUES (?)", (posting,))


@router.delete("/found-postings/{posting}/not-interested", status_code=204)
def undo_not_interested(posting: int):
    with connect() as conn:
        require_posting(conn, posting)
        conn.execute("DELETE FROM not_interested WHERE posting=?", (posting,))


def require_posting(conn, posting: int) -> None:
    if not conn.execute("SELECT 1 FROM board_postings WHERE id=?", (posting,)).fetchone():
        raise HTTPException(status_code=404, detail="The company of this posting is no longer watched")


def serialize_posting(row) -> dict:
    return {**{name: row[name] for name in ("id", "company_id", "company", "title", "date")},
            "places": json.loads(row["places"]), "remote": bool(row["remote"]),
            "new": bool(row["new"]),
            "link": PostingLink(board_of(row), row["posting_id"]).link}
