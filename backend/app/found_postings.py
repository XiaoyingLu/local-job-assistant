"""The postings that the watched boards and the saved searches found, in one list."""
from fastapi import APIRouter
from backend.app import searches, watchlist
from backend.app.db import connect
from backend.app.posting_filters import make_filter

router = APIRouter()


@router.get("/found-postings")
def list_found_postings():
    """The open postings that the user has not decided on: new ones first, then by date. Those
    that the user's filters hide are marked, not left out."""
    with connect() as conn:
        hides = make_filter(conn)
        postings = watchlist.to_decide(conn) + searches.to_decide(conn)
    # Those without a date come last. Otherwise equal ones stay in the order they came in.
    postings.sort(key=lambda posting: (posting["new"], posting["date"] or ""), reverse=True)
    return [{**posting, "hidden": hides(posting)} for posting in postings]


@router.get("/not-interested")
def list_not_interested():
    """The postings marked "Not interested", also closed ones, the latest decision first."""
    with connect() as conn:
        decided = watchlist.decided(conn) + searches.decided(conn)
    return [posting for _, posting in sorted(decided, key=lambda item: item[0], reverse=True)]
