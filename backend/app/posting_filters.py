"""The filters on found postings: one set for all companies and searches. They only hide postings, and
are never sent to a site."""
import json
import re
import unicodedata
from fastapi import APIRouter
from backend.app.db import connect
from backend.app.job_sites import HIMALAYAS
from backend.app.schemas import PostingFilters, PostingFiltersChange

router = APIRouter()


@router.get("/posting-filters")
def get_filters() -> PostingFilters:
    with connect() as conn:
        return load_filters(conn)


@router.patch("/posting-filters")
def change_filters(request: PostingFiltersChange) -> PostingFilters:
    """Change the filters that are given and leave the others."""
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        filters = load_filters(conn).model_copy(update=request.model_dump(exclude_unset=True))
        for name in ("title_includes", "title_excludes", "places"):
            setattr(filters, name, without_repeats(getattr(filters, name)))
        conn.execute("INSERT OR REPLACE INTO posting_filters(id, filters) VALUES (1, ?)",
                     (filters.model_dump_json(),))
    return filters


def load_filters(conn) -> PostingFilters:
    row = conn.execute("SELECT filters FROM posting_filters").fetchone()
    return PostingFilters(**json.loads(row["filters"])) if row else PostingFilters()


def without_repeats(terms: list[str]) -> list[str]:
    """The terms that are not empty, once each, as the user wrote them."""
    kept = {}
    for term in terms:
        if words := " ".join(term.split()):
            kept.setdefault(comparable(words), words)
    return list(kept.values())


def comparable(text: str) -> str:
    """Text without differences in case, spaces or the way an accented letter is stored."""
    return " ".join(unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold()).split())


def finder(terms: list[str]):
    """A function that says whether a text has one of the terms as whole words, or None without
    terms. "\\b" would not do, since a term can start or end with punctuation, as ".NET" does.
    The word "C" is not in "C++" or "C#"."""
    if not terms:
        return None
    either = "|".join(re.escape(comparable(term)) for term in terms)
    search = re.compile(rf"(?<!\w)(?:{either})(?!\w|\+\+|#)").search
    return lambda text: search(comparable(text)) is not None


def make_filter(conn):
    """A function that says whether the user's filters hide a posting."""
    filters = load_filters(conn)
    included, excluded, near = map(
        finder, (filters.title_includes, filters.title_excludes, filters.places))

    def hides(posting: dict) -> bool:
        title = posting["title"]
        # A posting found by a search has countries instead: the search says where.
        places = [] if posting["source"] == HIMALAYAS else posting["places"]
        if (included and not included(title)) or (excluded and excluded(title)):
            return True
        # Without a place, the site just did not say where it is.
        return bool(near and places and not (filters.remote_counts and posting["remote"])
                    and not any(near(place) for place in places))
    return hides
