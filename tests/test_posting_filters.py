"""The filters on found postings, through the HTTP API with the job sites faked."""
import sqlite3

import pytest
from fastapi.testclient import TestClient
from backend.app.main import app
from tests.job_sites import (
    ASHBY_API, ASHBY_BOARD, GREENHOUSE_BOARD, GREENHOUSE_LIST, FakeSites, ashby_board,
    ashby_item, greenhouse_board, greenhouse_item,
)

NONE = {"title_includes": [], "title_excludes": [], "places": [], "remote_counts": False}


@pytest.fixture
def sites(monkeypatch):
    return FakeSites(monkeypatch)


def watch_titles(client, sites, *titles):
    sites.add(GREENHOUSE_LIST, greenhouse_board(*(
        greenhouse_item(n, title) for n, title in enumerate(titles, 1))))
    assert client.post("/watchlist", json={"link": GREENHOUSE_BOARD}).status_code == 201


def watch_places(client, sites, **places):
    """One posting for each title, with its places."""
    sites.add(ASHBY_API, ashby_board(*(
        ashby_item(n, title, location=names[0] if names else None,
                   secondaryLocations=[{"location": name} for name in names[1:]])
        for n, (title, names) in enumerate(places.items(), 1))))
    assert client.post("/watchlist", json={"link": ASHBY_BOARD}).status_code == 201


def set_filters(client, **filters):
    answer = client.patch("/posting-filters", json=filters)
    assert answer.status_code == 200, answer.json()
    return answer.json()


def passing(client):
    return {p["title"] for p in client.get("/found-postings").json() if not p["hidden"]}


def test_without_filters_everything_passes(client, sites):
    assert client.get("/posting-filters").json() == NONE
    watch_titles(client, sites, "Cook", "Pilot")
    assert passing(client) == {"Cook", "Pilot"}


def test_titles_are_included_and_excluded_by_words_and_phrases(client, sites):
    watch_titles(client, sites, "Data Analyst", "Senior Data Analyst", "Data Entry Clerk", "Ship Cook")
    set_filters(client, title_includes=["data analyst", "cook"])
    assert passing(client) == {"Data Analyst", "Senior Data Analyst", "Ship Cook"}
    set_filters(client, title_excludes=["senior", "ship"])
    assert passing(client) == {"Data Analyst"}
    set_filters(client, title_includes=[])
    assert passing(client) == {"Data Analyst", "Data Entry Clerk"}


@pytest.mark.parametrize("term, title, same", [
    ("intern", "Internal Auditor", False),
    ("intern", "Data Intern (Summer)", True),
    ("engineer", "Engineering Manager", False),
    ("ENGINEER", "software engineer", True),
    ("data analyst", "Data Quality Analyst", False),
    ("  data   analyst ", "Data Analyst", True),
    ("C++", "Engineer, C++/Python", True),
    ("c++", "Senior C++", True),
    ("C#", "C# Developer", True),
    ("C", "C++ Developer", False),
    ("C", "C# Developer", False),
    ("C", "C/C++ Developer", True),
    (".NET", ".NET Developer", True),
    (".net", "Developer (.NET)", True),
    (".NET", "Network Planner", False),
    ("R&D", "Head of R&D", True),
    ("a.b", "axb", False),
    ("économiste", "Économiste principal", True),
    ("conom", "Économiste principal", False),
    ("Zu\u0308rich", "Clerk Zürich", True),
    ("Zürich", "Clerk Zu\u0308rich", True),
    ("Zu", "Clerk Zu\u0308rich", False)])
def test_whole_words_are_compared_ignoring_case(client, sites, term, title, same):
    watch_titles(client, sites, title, "Pilot")
    set_filters(client, title_includes=[term])
    assert len(passing(client)) == same
    set_filters(client, title_includes=[], title_excludes=[term])
    assert len(passing(client)) == 2 - same


def test_a_posting_passes_if_one_of_its_places_does_or_none_is_given(client, sites):
    watch_places(client, sites, Cook=["Oslo", "Rotterdam, Netherlands"], Pilot=["Oslo"], Mate=[])
    set_filters(client, places=["rotterdam", "Lisbon"])
    assert passing(client) == {"Cook", "Mate"}
    set_filters(client, places=["Rotterdam, Netherlands"])
    assert passing(client) == {"Cook", "Mate"}
    set_filters(client, places=["Oslo Rotterdam"])  # a phrase does not span two places
    assert passing(client) == {"Mate"}


def test_remote_postings_pass_the_place_filter_only_if_remote_counts(client, sites):
    sites.add(ASHBY_API, ashby_board(
        ashby_item(1, "Marked", workplaceType="Remote"),
        ashby_item(2, "Said", secondaryLocations=[{"location": "Remote, Canada"}]),
        ashby_item(3, "Neither")))
    client.post("/watchlist", json={"link": ASHBY_BOARD})
    set_filters(client, remote_counts=True)
    assert passing(client) == {"Marked", "Said", "Neither"}  # no places, so nothing to pass
    set_filters(client, places=["Lisbon"])
    assert passing(client) == {"Marked", "Said"}
    set_filters(client, title_excludes=["said"])
    assert passing(client) == {"Marked"}
    set_filters(client, remote_counts=False)
    assert passing(client) == set()


def test_a_change_asks_no_site_and_only_hides(client, sites):
    watch_titles(client, sites, "Cook", "Pilot")
    before = client.get("/found-postings").json()
    sites.requests.clear()
    set_filters(client, title_includes=["cook"])
    hidden = client.get("/found-postings").json()
    assert sites.requests == []
    assert [{**p, "hidden": False} for p in hidden] == before
    set_filters(client, title_includes=[])
    assert client.get("/found-postings").json() == before


def test_filters_are_never_sent_to_a_site(client, sites):
    set_filters(client, title_includes=["secretword"], places=["secretplace"])
    watch_titles(client, sites, "Cook")
    client.post("/watchlist/1/check")
    assert len(sites.requests) == 2
    for request in sites.requests:
        assert "secret" not in f"{request.url} {request.headers} {request.body}"


def test_filters_are_cleaned_and_kept_after_a_restart(client, sites):
    saved = set_filters(client, title_includes=[" data  analyst ", "", "  ", "Data Analyst", "Cook"],
                        remote_counts=True)
    assert saved == {**NONE, "title_includes": ["data analyst", "Cook"], "remote_counts": True}
    with TestClient(app) as restarted:
        assert restarted.get("/posting-filters").json() == saved
    # Changing one filter leaves the others.
    assert set_filters(client, places=["Oslo"]) == {**saved, "places": ["Oslo"]}


@pytest.mark.parametrize("change", [
    {"places": None}, {"places": "Oslo"}, {"places": ["a" * 2001]}, {"places": ["a"] * 1001},
    {"remote_counts": None}, {"place": ["Oslo"]}])
def test_a_change_that_makes_no_sense_is_refused(client, change):
    assert client.patch("/posting-filters", json=change).status_code == 422
    assert client.get("/posting-filters").json() == NONE


def test_an_existing_database_gets_filters_without_losing_postings(client, database, sites):
    watch_titles(client, sites, "Cook", "Pilot")
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE posting_filters")
    with TestClient(app) as upgraded:
        assert upgraded.get("/posting-filters").json() == NONE
        set_filters(upgraded, title_excludes=["cook"])
        assert passing(upgraded) == {"Pilot"}
