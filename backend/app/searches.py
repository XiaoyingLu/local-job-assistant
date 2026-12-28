"""Saved searches: the words and country the user asked the app to look up on Himalayas, and the
postings found. A search is only run when it is saved, changed or checked."""
import json
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException
from backend.app import himalayas
from backend.app.db import NEXT_DECISION, connect
from backend.app.doubles import know_doubles
from backend.app.job_sites import HIMALAYAS, PASTE_INSTEAD, SiteProblem, find_saved
from backend.app.posting_filters import comparable, finder
from backend.app.schemas import SearchChange, SearchCreate

router = APIRouter()

# What decides which postings a search finds. A change of these starts it anew.
CRITERIA = ("words", "country", "worldwide", "all_titles")
# Whether posting p has not reached its expiry date. The dates are stored in the same form.
CURRENT = "(p.expires IS NULL OR p.expires > strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now'))"
# Whether posting p, found by search s as f, is open and the user has not decided on it.
# A double of a posting on a watched board is left out. Needs know_jobs_and_boards.
TO_DECIDE = f"""(f.open AND NOT s.paused AND p.not_interested IS NULL AND {CURRENT}
    AND NOT is_saved(p.link, p.guid) AND NOT is_double(p.company, p.title))"""
# Whether the app first saw posting p in the latest complete run of search s, and that was not
# its first run. A posting that another search found before is not new.
NEW = "(p.first_seen = s.last_read AND s.last_read <> s.first_read)"
FINDS = """search_postings p JOIN search_finds f ON f.posting = p.id
    JOIN saved_searches s ON s.id = f.search"""
SEARCHES = f"""
    SELECT s.*, count(p.id) AS open_postings, coalesce(sum({NEW}), 0) AS new_postings
    FROM saved_searches s LEFT JOIN (search_finds f JOIN search_postings p ON p.id = f.posting)
    ON f.search = s.id AND {TO_DECIDE}"""


def know_jobs_and_boards(conn) -> None:
    """Let queries on this connection ask is_saved(link, guid), whether a job has the link of
    that posting, and is_double (see doubles.py)."""
    saved = {himalayas.posting_key(row["link"])
             for row in conn.execute("SELECT link FROM jobs WHERE link <> ''")}
    conn.create_function("is_saved", 2, lambda *names: any(
        himalayas.posting_key(name) in saved for name in names))
    know_doubles(conn)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@router.get("/searches")
def list_searches():
    with connect() as conn:
        know_jobs_and_boards(conn)
        rows = conn.execute(
            f"{SEARCHES} GROUP BY s.id ORDER BY s.words COLLATE NOCASE, s.id").fetchall()
    return [serialize_search(row) for row in rows]


@router.post("/searches", status_code=201)
def save_search(request: SearchCreate):
    """Save a search and run it. It is kept if that fails, with the reason as "problem"."""
    with connect() as conn:
        search_id = conn.execute(
            """INSERT INTO saved_searches(words, country, worldwide, all_titles, changed_at)
            VALUES (?, ?, ?, ?, ?)""",
            (request.words, request.country, request.worldwide, request.all_titles, now())).lastrowid
    return run(search_id)


@router.patch("/searches/{search_id}")
def change_search(search_id: int, request: SearchChange):
    """Change what is given. Another search than before forgets its postings. It is run if any
    of its fields is given, changed or not, unless it is paused; pausing and going on do neither."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        before = fetch_row(conn, search_id)
        after = {**{name: before[name] for name in (*CRITERIA, "paused")},
                 **request.model_dump(exclude_unset=True)}
        conn.execute("""UPDATE saved_searches SET words=:words, country=:country,
            worldwide=:worldwide, all_titles=:all_titles, paused=:paused WHERE id=:id""",
                     {**after, "id": search_id})
        changed = any(after[name] != before[name] for name in CRITERIA)
        if changed:
            conn.execute("""UPDATE saved_searches SET first_read=NULL, last_read=NULL, problem='',
                left_out=0, changed_at=? WHERE id=?""", (now(), search_id))
            conn.execute("DELETE FROM search_finds WHERE search=?", (search_id,))
            forget_unfound(conn)
        if after["paused"] or not request.model_fields_set.intersection(CRITERIA):
            return fetch_search(conn, search_id)
    return run(search_id)


@router.post("/searches/{search_id}/check")
def check_search(search_id: int):
    """Run a search again. If that fails, its postings stay as they were and the answer gives
    the reason as "problem"."""
    with connect() as conn:
        if fetch_row(conn, search_id)["paused"]:
            raise HTTPException(status_code=409, detail="This search is paused")
    return run(search_id)


@router.delete("/searches/{search_id}", status_code=204)
def remove_search(search_id: int):
    """Forget a search and the undecided postings that only it found. Decisions stay."""
    with connect() as conn:
        fetch_row(conn, search_id)
        conn.execute("DELETE FROM saved_searches WHERE id=?", (search_id,))
        forget_unfound(conn)


def run(search_id: int) -> dict:
    with connect() as conn:
        asked = fetch_row(conn, search_id)
    try:
        postings, complete = himalayas.search(
            asked["words"], asked["country"], bool(asked["worldwide"]))
        problem = ""
    except SiteProblem as exc:
        problem = str(exc)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        search = fetch_row(conn, search_id)  # it may have been removed while the site answered
        if search["paused"] or search["changed_at"] != asked["changed_at"]:
            pass  # or changed, and then this is the answer to another search
        elif problem:
            conn.execute("UPDATE saved_searches SET problem=? WHERE id=?", (problem, search_id))
        else:
            keep_postings(conn, search, postings, complete)
        return fetch_search(conn, search_id)


def keep_postings(conn, search, postings, complete: bool) -> None:
    """Store what a run found. An earlier posting that is not among it only counts as closed if
    the run read all results. Closed ones are kept, so that one that reopens is not taken for new."""
    moment = now()
    fits = title_check(search["words"])
    kept = [p for p in postings if search["all_titles"] or fits(p.title)]
    if complete:
        conn.execute("UPDATE search_finds SET open=0 WHERE search=?", (search["id"],))
    else:  # those read again are open only if their title still fits
        conn.executemany("""UPDATE search_finds SET open=0 WHERE search=? AND posting IN
            (SELECT id FROM search_postings WHERE guid=?)""",
                         [(search["id"], p.guid) for p in postings])
    for p in kept:
        conn.execute(
            """INSERT INTO search_postings
            (guid, title, company, countries, date, expires, link, first_seen)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guid) DO UPDATE SET title=excluded.title, company=excluded.company,
            countries=excluded.countries, date=excluded.date, expires=excluded.expires,
            link=excluded.link""",
            (p.guid, p.title, p.company, json.dumps(p.countries), p.date, p.expires, p.link, moment))
        conn.execute(
            """INSERT INTO search_finds(search, posting, open)
            SELECT ?, id, 1 FROM search_postings WHERE guid=?
            ON CONFLICT(search, posting) DO UPDATE SET open=1""", (search["id"], p.guid))
    conn.execute(
        """UPDATE saved_searches SET last_read=?, first_read=COALESCE(first_read, ?), problem='',
        left_out=? WHERE id=?""", (moment, moment, len(postings) - len(kept), search["id"]))


def title_check(words: str):
    """A function that says whether a title has every word of the search as a whole word, in any
    order, ignoring case and a final "s"."""
    stems = []
    for word in comparable(words).split():
        word = word.strip(",;:!?\"“”„'‘’()[]")
        if any(c.isalnum() for c in word):  # not a sign by itself, such as "&"
            stems.append(word[:-1] if len(word) > 1 and word.endswith("s") else word)
    checks = [finder([stem, stem + "s"]) for stem in stems]
    return lambda title: all(check(title) for check in checks)


def forget_unfound(conn) -> None:
    """Forget the postings that no search has found and the user has not decided on."""
    conn.execute("""DELETE FROM search_postings WHERE not_interested IS NULL
        AND id NOT IN (SELECT posting FROM search_finds)""")


def fetch_row(conn, search_id: int):
    """The search as it is stored, without counting its postings."""
    row = conn.execute("SELECT * FROM saved_searches WHERE id=?", (search_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="This search is not saved")
    return row


def fetch_search(conn, search_id: int) -> dict:
    know_jobs_and_boards(conn)
    return serialize_search(conn.execute(
        f"{SEARCHES} WHERE s.id=? GROUP BY s.id", (search_id,)).fetchone())


def serialize_search(row) -> dict:
    return {**{name: row[name] for name in (
        "id", "words", "country", "last_read", "problem", "left_out", "open_postings",
        "new_postings", "changed_at")},
        **{name: bool(row[name]) for name in ("worldwide", "all_titles", "paused")}}


# --- Postings ---------------------------------------------------------------------------------

def to_decide(conn) -> list[dict]:
    """The open postings that the user has not decided on, once each, with the searches that
    found them. In the order in which they were first seen."""
    know_jobs_and_boards(conn)
    postings = {}
    for row in conn.execute(f"""SELECT p.*, s.words, s.country, {NEW} AS new FROM {FINDS}
                                WHERE {TO_DECIDE} ORDER BY p.id, s.id"""):
        found = postings.setdefault(row["id"], {**serialize_posting(row), "searches": [], "new": False})
        found["searches"].append({"words": row["words"], "country": row["country"]})
        found["new"] = found["new"] or bool(row["new"])
    return list(postings.values())


def decided(conn) -> list[tuple[int, dict]]:
    """The postings marked "Not interested", also closed ones, with the number of the decision."""
    postings = {}
    for row in conn.execute(f"""
            SELECT p.*, f.open AS found_open, s.words, s.country, {CURRENT} AS current
            FROM search_postings p LEFT JOIN search_finds f ON f.posting = p.id
            LEFT JOIN saved_searches s ON s.id = f.search
            WHERE p.not_interested IS NOT NULL ORDER BY p.id, s.id"""):
        # Without a search that finds it, nothing says that it has closed.
        is_open = bool(row["current"]) and row["found_open"] != 0
        _, found = postings.setdefault(row["id"], (row["not_interested"], {
            **serialize_posting(row), "searches": [], "new": False, "open": False}))
        found["open"] = found["open"] or is_open
        if row["words"] is not None:
            found["searches"].append({"words": row["words"], "country": row["country"]})
    return list(postings.values())


def serialize_posting(row) -> dict:
    return {**{name: row[name] for name in ("title", "company", "date", "link")},
            "id": f"s{row['id']}",  # the postings of boards have numbers of their own
            "countries": json.loads(row["countries"]), "remote": True, "source": HIMALAYAS}


@router.put("/found-postings/s{posting:int}/not-interested", status_code=204)
def mark_not_interested(posting: int):
    """Hide a posting for good, also if its search is changed or removed."""
    with connect() as conn:
        require_posting(conn, posting)
        conn.execute(f"""UPDATE search_postings SET not_interested={NEXT_DECISION}
            WHERE id=? AND not_interested IS NULL""", (posting,))


@router.delete("/found-postings/s{posting:int}/not-interested", status_code=204)
def undo_not_interested(posting: int):
    with connect() as conn:
        require_posting(conn, posting)
        conn.execute("UPDATE search_postings SET not_interested=NULL WHERE id=?", (posting,))
        forget_unfound(conn)


@router.post("/found-postings/s{posting:int}/review")
def review_posting(posting: int):
    """Read a posting again and propose the job's fields; saves no job. One that has closed
    leaves the list, until a run finds it again."""
    with connect() as conn:
        guid = require_posting(conn, posting)["guid"]
    try:
        proposal = himalayas.read_posting(guid)
    except SiteProblem as exc:
        if exc.status != himalayas.CLOSED:
            raise HTTPException(status_code=exc.status, detail=f"{exc} {PASTE_INSTEAD}")
        with connect() as conn:
            conn.execute("UPDATE search_finds SET open=0 WHERE posting=?", (posting,))
        raise HTTPException(status_code=exc.status, detail=str(exc))
    with connect() as conn:
        jobs = conn.execute("SELECT id, title, company, link FROM jobs ORDER BY id DESC").fetchall()
    return {**proposal, "saved_job": find_saved(guid, jobs, himalayas.posting_key)}


def require_posting(conn, posting: int):
    row = conn.execute("SELECT * FROM search_postings WHERE id=?", (posting,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No search finds this posting any more")
    return row
