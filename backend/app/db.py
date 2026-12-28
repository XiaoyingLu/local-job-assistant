import sqlite3
from pathlib import Path
from backend.app.config import settings

# The number of the user's next "Not interested". The postings of boards and those of searches
# share the numbers, since both are listed in the order of the decisions.
NEXT_DECISION = """(1 + max(coalesce((SELECT max(id) FROM not_interested), 0),
    coalesce((SELECT max(not_interested) FROM search_postings), 0)))"""

def connect():
    path = Path(settings.database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def add_missing_columns(conn, table: str, columns: dict[str, str]):
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    for column, definition in columns.items():
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

def init_db():
    with connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS resumes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            raw_text TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            company TEXT DEFAULT '',
            description TEXT NOT NULL,
            kind_of_role TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS experience_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            content TEXT NOT NULL,
            skills TEXT DEFAULT '[]',
            evidence_note TEXT DEFAULT '',
            company TEXT DEFAULT '',
            project TEXT DEFAULT '',
            role TEXT DEFAULT '',
            start_date TEXT DEFAULT '',
            end_date TEXT DEFAULT '',
            verified INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            full_name TEXT DEFAULT '',
            headline TEXT DEFAULT '',
            email TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            location TEXT DEFAULT '',
            links TEXT DEFAULT '[]',
            education TEXT DEFAULT '',
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL,
            title TEXT NOT NULL,
            location TEXT DEFAULT '',
            start_date TEXT DEFAULT '',
            end_date TEXT DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS accepted_terms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            term_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            word TEXT NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (term_key, kind)
        );
        CREATE TABLE IF NOT EXISTS word_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            term_key TEXT NOT NULL,
            word TEXT NOT NULL,
            record_id INTEGER,  -- NULL for a resume line; kept when the record is deleted
            source_text TEXT NOT NULL,
            employer TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sentence_confirmations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sentence TEXT NOT NULL,
            record_id INTEGER,  -- as in word_confirmations
            source_text TEXT,  -- NULL when no source matched the sentence
            employer TEXT DEFAULT '',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS change_reasons (
            kind_of_role TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS headline_focus (
            job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE,
            title TEXT NOT NULL,  -- the held title it was approved with
            terms TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS saved_work (
            job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            name TEXT NOT NULL,  -- analysis, draft or letter
            output TEXT NOT NULL,
            choices TEXT,  -- what the user chose for a draft or letter; NULL while it is new
            version INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (job_id, name)
        );
        CREATE TABLE IF NOT EXISTS requirement_marks (
            job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            words TEXT NOT NULL,  -- the requirement, as in the posting
            mark TEXT NOT NULL,  -- yes, partly or no: the user's own answer
            PRIMARY KEY (job_id, words)
        );
        CREATE TABLE IF NOT EXISTS sent_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            content BLOB NOT NULL,
            added_on TEXT NOT NULL  -- YYYY-MM-DD
        );
        CREATE INDEX IF NOT EXISTS sent_files_by_job ON sent_files(job_id);
        CREATE TABLE IF NOT EXISTS judge_answers (
            sentence TEXT NOT NULL,
            source_hash TEXT NOT NULL,
            model TEXT NOT NULL,
            criterion_hash TEXT NOT NULL,
            yes_probability REAL NOT NULL,
            PRIMARY KEY (sentence, source_hash, model, criterion_hash)
        );
        CREATE TABLE IF NOT EXISTS experience_embeddings (
            item_id INTEGER NOT NULL REFERENCES experience_items(id) ON DELETE CASCADE,
            model TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            vector TEXT NOT NULL,
            PRIMARY KEY (item_id, model)
        );
        CREATE TABLE IF NOT EXISTS watched_companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            site TEXT NOT NULL,
            board_key TEXT NOT NULL,  -- the same for every way to write the board's link
            board TEXT NOT NULL,  -- as the user's link wrote it
            eu INTEGER NOT NULL,
            name TEXT NOT NULL,
            first_read TEXT,  -- the first and the latest complete check, in UTC
            last_read TEXT,
            problem TEXT NOT NULL DEFAULT '',  -- why the latest check failed, if it did
            UNIQUE (site, board_key)
        );
        CREATE TABLE IF NOT EXISTS board_postings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_id INTEGER NOT NULL REFERENCES watched_companies(id) ON DELETE CASCADE,
            posting_id TEXT NOT NULL,
            title TEXT NOT NULL,
            places TEXT NOT NULL,  -- a JSON list
            remote INTEGER NOT NULL,
            date TEXT,  -- the site's, in UTC; NULL if it gives none
            first_seen TEXT NOT NULL,  -- the last_read of the check that found it
            open INTEGER NOT NULL,  -- whether the last complete check still had it
            UNIQUE (company_id, posting_id)
        );
        CREATE TABLE IF NOT EXISTS not_interested (
            id INTEGER PRIMARY KEY AUTOINCREMENT,  -- NEXT_DECISION
            posting INTEGER NOT NULL UNIQUE REFERENCES board_postings(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS saved_searches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            words TEXT NOT NULL,
            country TEXT NOT NULL,
            worldwide INTEGER NOT NULL,  -- whether jobs open worldwide count too
            all_titles INTEGER NOT NULL,  -- whether titles that lack some of the words do
            paused INTEGER NOT NULL DEFAULT 0,
            changed_at TEXT NOT NULL,  -- when it was saved or last asked for something else
            first_read TEXT,  -- the first and the latest complete run since then, in UTC
            last_read TEXT,
            left_out INTEGER NOT NULL DEFAULT 0,  -- by the latest run, because of the title
            problem TEXT NOT NULL DEFAULT ''  -- why the latest run failed, if it did
        );
        CREATE TABLE IF NOT EXISTS search_postings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guid TEXT NOT NULL UNIQUE,  -- the site's own id
            title TEXT NOT NULL,
            company TEXT NOT NULL,
            countries TEXT NOT NULL,  -- a JSON list; empty for a job open worldwide
            date TEXT,  -- the site's, in UTC; NULL if it gives none
            expires TEXT,  -- likewise
            link TEXT NOT NULL,
            first_seen TEXT NOT NULL,  -- the last_read of the run that found it
            not_interested INTEGER  -- NEXT_DECISION when the user marked it, or NULL
        );
        CREATE TABLE IF NOT EXISTS search_finds (
            search INTEGER NOT NULL REFERENCES saved_searches(id) ON DELETE CASCADE,
            posting INTEGER NOT NULL REFERENCES search_postings(id) ON DELETE CASCADE,
            open INTEGER NOT NULL,  -- 0 once a run no longer had it
            PRIMARY KEY (search, posting)
        );
        CREATE TABLE IF NOT EXISTS posting_filters (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            filters TEXT NOT NULL  -- as JSON; no row while the user has set none
        );
        """)
        # Upgrade databases created by earlier versions without losing existing data.
        add_missing_columns(conn, "experience_items", {
            "company": "TEXT DEFAULT ''",
            "project": "TEXT DEFAULT ''",
            "role": "TEXT DEFAULT ''",
            "start_date": "TEXT DEFAULT ''",
            "end_date": "TEXT DEFAULT ''",
            "verified": "INTEGER NOT NULL DEFAULT 0",
            "updated_at": "TEXT DEFAULT CURRENT_TIMESTAMP",
        })
        # Jobs saved before this column have no kind of role until the user picks one.
        add_missing_columns(conn, "jobs", {"kind_of_role": "TEXT"})
        add_missing_columns(conn, "jobs", {
            "status": "TEXT NOT NULL DEFAULT 'saved'",
            "link": "TEXT NOT NULL DEFAULT ''",
            "location": "TEXT NOT NULL DEFAULT ''",
            "notes": "TEXT NOT NULL DEFAULT ''",
            "date_applied": "TEXT",  # dates are YYYY-MM-DD, NULL for none
            "follow_up_date": "TEXT",
        })
        # Normalize legacy comma-separated skills into JSON-compatible text on read.
