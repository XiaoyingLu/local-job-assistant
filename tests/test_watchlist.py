"""The watchlist and its found postings, through the HTTP API with the job sites faked."""
import sqlite3
import time

import pytest
import requests
from fastapi.testclient import TestClient
from backend.app import boards, job_sites
from backend.app.main import app
from tests.example_job import JOB
from tests.job_sites import (
    ASHBY_API, ASHBY_BOARD, ASHBY_LINK, GREENHOUSE_BOARD, GREENHOUSE_LINK, GREENHOUSE_LIST,
    LEVER_BOARD, LEVER_LINK, FakeSites, add_lever_board, ashby_board, ashby_item, greenhouse_board,
    greenhouse_item, lever_item, lever_page, uuid,
)


@pytest.fixture
def sites(monkeypatch):
    fake = FakeSites(monkeypatch)
    fake.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item()))
    fake.add(lever_page(0), [lever_item()])
    fake.add(ASHBY_API, ashby_board(ashby_item()))
    return fake


def add(client, link):
    return client.post("/watchlist", json={"link": link})


def added(client, link=GREENHOUSE_BOARD):
    answer = add(client, link)
    assert answer.status_code == 201, answer.json()
    return answer.json()["id"]


def found(client):
    return client.get("/found-postings").json()


@pytest.mark.parametrize("links, company, posting", [
    ((GREENHOUSE_BOARD, GREENHOUSE_LINK),
     {"site": "Greenhouse", "name": "Example Harbour Ltd", "name_guessed": False,
      "link": GREENHOUSE_BOARD},
     {"places": ["Rotterdam, Netherlands"], "remote": False,
      "link": f"{GREENHOUSE_BOARD}/jobs/1234567", "date": "2026-03-02T12:00:00+00:00"}),
    ((LEVER_BOARD, LEVER_LINK),
     {"site": "Lever", "name": "Example Harbour", "name_guessed": True, "link": LEVER_BOARD},
     {"places": ["Rotterdam", "Remote"], "remote": True, "link": f"{LEVER_BOARD}/{uuid(1)}",
      "date": "2026-03-02T12:00:00+00:00"}),
    ((ASHBY_BOARD, ASHBY_LINK),
     {"site": "Ashby", "name": "Example Harbour", "name_guessed": True, "link": ASHBY_BOARD},
     {"places": ["Rotterdam", "Oslo"], "remote": False, "link": f"{ASHBY_BOARD}/{uuid(1)}",
      "date": "2026-03-02T12:00:00+00:00"})])
def test_a_link_to_a_board_or_a_posting_adds_its_company(client, sites, links, company, posting):
    for link in links:
        answer = add(client, link)
        assert answer.status_code == 201
        assert company.items() <= answer.json().items()
        [listed] = client.get("/watchlist").json()
        assert listed["name"] == company["name"] and listed["open_postings"] == 1
        assert listed["last_read"] and listed["problem"] == ""
        [item] = found(client)
        assert {"title": "Data Analyst", "company": company["name"], "new": False,
                **posting}.items() <= item.items()
        assert client.delete(f"/watchlist/{answer.json()['id']}").status_code == 204
        assert client.get("/watchlist").json() == found(client) == []


@pytest.mark.parametrize("link, requested", [
    ("https://boards.greenhouse.io/ExampleHarbour?gh_src=me", "https://boards-api.greenhouse.io/v1/boards/ExampleHarbour/jobs"),
    ("https://boards.greenhouse.io/embed/job_board?for=exampleharbour&b=x", GREENHOUSE_LIST),
    ("https://job-boards.eu.greenhouse.io/exampleharbour/", GREENHOUSE_LIST),
    (LEVER_BOARD.replace("jobs.", "jobs.eu.") + "?team=Data", lever_page(0).replace("api.", "api.eu.")),
    (f"  {ASHBY_LINK}/application ", ASHBY_API),
    ("https://jobs.ashbyhq.com/a%3Fb%23c%40d", "https://api.ashbyhq.com/posting-api/job-board/a%3Fb%23c%40d")])
def test_every_form_of_a_link_asks_the_sites_own_address(client, sites, link, requested):
    add(client, link)
    assert [r.url for r in sites.requests] == [requested]


@pytest.mark.parametrize("first, second", [
    (GREENHOUSE_BOARD, GREENHOUSE_LINK),
    (GREENHOUSE_LINK, "https://boards.greenhouse.io/ExampleHarbour"),
    (GREENHOUSE_BOARD, GREENHOUSE_BOARD.replace("boards.", "boards.eu.")),
    (LEVER_BOARD, LEVER_LINK), (ASHBY_BOARD, ASHBY_LINK.lower())])
def test_the_same_board_is_not_added_twice(client, sites, first, second):
    added(client, first)
    answer = add(client, second)
    assert answer.status_code == 409 and "already on your watchlist" in answer.json()["detail"]
    assert len(sites.requests) == len(client.get("/watchlist").json()) == 1


def test_boards_that_lever_tells_apart_are_two(client, sites):
    sites.add(lever_page(0).replace("example-harbour", "Example-Harbour"), [])
    added(client, LEVER_BOARD)
    added(client, LEVER_BOARD.replace("example-harbour", "Example-Harbour"))
    assert len(client.get("/watchlist").json()) == 2


@pytest.mark.parametrize("link, message", [
    ("", "full web address"), ("jobs.lever.co/example-harbour", "full web address"),
    ("https://www.example.com/careers", "own page cannot"),
    ("https://www.example.com/careers?gh_jid=1234567", "own page cannot"),
    *((link, "Only a board on") for link in (
        "https://jobs.lever.co", "https://jobs.lever.co/%2e%2e", "https://jobs.lever.co/a%2Fb",
        "https://jobs.lever.co/%252e", "https://jobs.lever.co@example.com/x",
        "https://jobs.lever.co.example.com/x", "https://jobs.lever.co:8443/x",
        "https://jobs.lever.co/example-harbour/12", "https://boards.greenhouse.io/embed",
        "https://boards.greenhouse.io/embed/job_board", GREENHOUSE_LIST,
        "https://boards.greenhouse.io/embed/job_board?for=../x"))])
def test_an_unsupported_link_is_refused_without_a_request(client, sites, link, message):
    answer = add(client, link)
    assert answer.status_code == 400 and message in answer.json()["detail"]
    assert "into the form" not in answer.json()["detail"]
    assert sites.requests == client.get("/watchlist").json() == []


BOARDS = [(GREENHOUSE_BOARD, GREENHOUSE_LIST), (LEVER_BOARD, lever_page(0)), (ASHBY_BOARD, ASHBY_API)]
FAILURES = [
    ({"status": 404}, "board was not found"),
    ({"status": 503}, "could not be read"),
    ({"status": 302, "headers": {"Location": "https://api.lever.co/v0/postings/other"}}, "could not be read"),
    ({"answer": requests.ConnectionError("dns: secret detail")}, "could not be read"),
    *(({"answer": answer}, "could not be understood") for answer in (
        None, {}, 5, [5], {"jobs": None}, {"jobs": {}}, {"jobs": ""}, {"jobs": [None]}, {"jobs": [{"id": "x", "title": "y"}]})),
    ({"answer": "a" * 33_000_000}, "too large")]


@pytest.mark.parametrize("link, address", BOARDS)
@pytest.mark.parametrize("failure, message", FAILURES)
def test_a_company_whose_board_cannot_be_read_is_not_added(client, sites, link, address, failure, message):
    sites.add(address, **failure)
    answer = add(client, link)
    assert answer.status_code in (404, 502) and message in answer.json()["detail"]
    assert "secret" not in answer.json()["detail"]
    assert len(sites.requests) == 1
    assert client.get("/watchlist").json() == found(client) == []


def test_requests_say_nothing_about_the_user(client, sites):
    added(client, LEVER_BOARD + "?lever-source=my-name")
    [request] = sites.requests
    assert dict(request.headers) == {"User-Agent": "job-posting-reader", "Accept": "application/json",
                                     "Accept-Encoding": "gzip"}
    assert request.body is None


def test_a_company_can_be_renamed_and_a_check_keeps_the_name(client, sites):
    company_id = added(client)
    answer = client.patch(f"/watchlist/{company_id}", json={"name": "  Harbour & Sons "})
    assert answer.status_code == 200 and answer.json()["name"] == "Harbour & Sons"
    assert check(client, company_id)["name"] == "Harbour & Sons"
    assert found(client)[0]["company"] == "Harbour & Sons"
    for name in ("", "  ", "a" * 161):
        assert client.patch(f"/watchlist/{company_id}", json={"name": name}).status_code == 422


def test_removing_a_company_keeps_saved_jobs(client, sites):
    company_id, other = added(client), added(client, LEVER_BOARD)
    job_id = client.post("/jobs", json={**JOB, "link": GREENHOUSE_LINK}).json()["id"]
    assert client.delete(f"/watchlist/{company_id}").status_code == 204
    assert [c["id"] for c in client.get("/watchlist").json()] == [other]
    assert [p["company_id"] for p in found(client)] == [other]
    assert client.get(f"/jobs/{job_id}").status_code == 200


def test_a_company_that_is_not_watched_is_not_found(client):
    assert client.patch("/watchlist/9", json={"name": "Harbour"}).status_code == 404
    assert client.post("/watchlist/9/check").status_code == 404
    assert client.delete("/watchlist/9").status_code == 404


# --- Checking ---------------------------------------------------------------------------------

def check(client, company_id):
    answer = client.post(f"/watchlist/{company_id}/check")
    assert answer.status_code == 200
    return answer.json()


def titles(client):
    return [("new " if p["new"] else "") + p["title"] for p in found(client)]


def test_a_check_marks_what_is_new_and_drops_what_was_taken_down(client, sites):
    company_id = added(client)
    old, analyst, later, pilot = (
        greenhouse_item(1, "Deckhand", first_published="2026-01-05T12:00:00Z"),
        greenhouse_item(), greenhouse_item(3, "Cook", first_published="2026-02-05T12:00:00Z"),
        greenhouse_item(4, "Pilot", first_published="2026-02-06T12:00:00Z"))
    assert titles(client) == ["Data Analyst"]

    sites.add(GREENHOUSE_LIST, greenhouse_board(old, analyst, later, pilot))
    company = check(client, company_id)
    assert (company["open_postings"], company["new_postings"]) == (4, 3)
    assert titles(client) == ["new Pilot", "new Cook", "new Deckhand", "Data Analyst"]

    sites.add(GREENHOUSE_LIST, greenhouse_board(old, later))
    assert check(client, company_id)["new_postings"] == 0
    assert titles(client) == ["Cook", "Deckhand"]

    # The analyst posting reopens, so it was seen before.
    sites.add(GREENHOUSE_LIST, greenhouse_board(old, {**analyst, "title": "Senior Analyst"}))
    check(client, company_id)
    assert titles(client) == ["Senior Analyst", "Deckhand"]


def test_new_is_told_for_each_company_by_its_own_checks(client, sites):
    first, second = added(client), added(client, ASHBY_BOARD)
    sites.add(ASHBY_API, ashby_board(ashby_item(), ashby_item(2, "Cook", publishedAt="2025-01-01T12:00:00Z")))
    check(client, second)
    check(client, first)
    assert titles(client)[0] == "new Cook"


def test_a_board_without_postings_can_be_watched(client, sites):
    sites.add(GREENHOUSE_LIST, greenhouse_board())
    company_id = added(client)
    assert client.get("/watchlist").json()[0]["name"] == "Exampleharbour"
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item()))
    check(client, company_id)
    assert titles(client) == ["new Data Analyst"]


@pytest.mark.parametrize("link, address", BOARDS)
@pytest.mark.parametrize("failure, message", FAILURES)
def test_a_failed_check_changes_no_list(client, sites, link, address, failure, message):
    company_id = added(client, link)
    good, before = sites.answers[address], client.get("/watchlist").json()[0]
    postings = found(client)
    sites.add(address, **failure)
    company = check(client, company_id)
    assert message in company["problem"]
    assert (company["last_read"], company["open_postings"]) == (before["last_read"], 1)
    assert found(client) == postings
    assert client.get("/watchlist").json()[0]["problem"] == company["problem"]

    sites.answers[address] = good
    company = check(client, company_id)
    assert company["problem"] == "" and company["last_read"] > before["last_read"]


def test_a_lever_board_is_read_in_pages_that_overlap_by_one(client, sites):
    items = [lever_item(n, f"Job {n}") for n in range(120)]
    add_lever_board(sites, items)
    company_id = added(client, LEVER_BOARD)
    assert [r.url for r in sites.requests] == [lever_page(0), lever_page(49), lever_page(98)]
    assert len({p["link"] for p in found(client)}) == 120

    # A failure halfway leaves everything as it was.
    del items[:20]
    sites.add(lever_page(98), status=500)
    assert "could not be read" in check(client, company_id)["problem"]
    assert len(found(client)) == 120


@pytest.mark.parametrize("closed", [3, 49])  # 49 is the one the pages share
def test_a_posting_that_closes_between_two_pages_hides_no_other(client, sites, closed):
    items = [lever_item(n, f"Job {n}") for n in range(120)]

    def close():
        if len(items) == 120:
            del items[closed]
    add_lever_board(sites, items, after_page=close)
    added(client, LEVER_BOARD)
    assert sorted(titles(client)) == sorted(f"Job {n}" for n in range(120) if n != closed)


def test_a_lever_board_that_keeps_changing_is_read_twice_and_then_given_up(client, sites):
    items = [lever_item(n) for n in range(120)]
    add_lever_board(sites, items)
    company_id = added(client, LEVER_BOARD)
    sites.requests.clear()
    add_lever_board(sites, items, after_page=lambda: items.pop(0))
    assert "kept changing" in check(client, company_id)["problem"]
    assert [r.url for r in sites.requests] == [lever_page(0), lever_page(49)] * 2
    assert len(found(client)) == 120


def test_an_empty_lever_board_is_read_once(client, sites):
    sites.add(lever_page(0), [])
    added(client, LEVER_BOARD)
    assert len(sites.requests) == 1


def test_a_lever_board_of_exactly_one_page_is_read_to_its_end(client, sites):
    add_lever_board(sites, [lever_item(n) for n in range(50)])
    added(client, LEVER_BOARD)
    assert len(found(client)) == 50


def test_a_lever_board_without_an_end_is_given_up(client, sites, monkeypatch):
    monkeypatch.setattr(boards, "MAX_PAGES", 3)
    add_lever_board(sites, [lever_item(n) for n in range(500)])
    assert "too many postings" in add(client, LEVER_BOARD).json()["detail"]
    assert len(sites.requests) == 3


@pytest.mark.parametrize("changes", [False, True])
def test_the_time_limit_is_on_all_pages_together(client, sites, monkeypatch, changes):
    """Also on those of a second read, after the board changed during the first."""
    monkeypatch.setattr(boards, "SECONDS", 0.5)
    items = [lever_item(n) for n in range(500)]

    def answer_slowly():
        time.sleep(0.2)
        if changes and len(items) == 500:
            del items[0]
    add_lever_board(sites, items, after_page=answer_slowly)
    started = time.monotonic()
    assert "too long" in add(client, LEVER_BOARD).json()["detail"]
    assert time.monotonic() - started < 1.1


def test_the_time_limit_is_also_on_each_request(client, sites, monkeypatch):
    monkeypatch.setattr(job_sites, "SECONDS", 0.1)
    sites.add(GREENHOUSE_LIST, lambda: time.sleep(0.5))
    assert "too long" in add(client, GREENHOUSE_BOARD).json()["detail"]


# --- What is kept of a posting ----------------------------------------------------------------

def test_ashby_postings_that_are_not_listed_are_left_out(client, sites):
    sites.add(ASHBY_API, ashby_board(ashby_item(), ashby_item(2, "Hidden", isListed=False)))
    added(client, ASHBY_BOARD)
    assert titles(client) == ["Data Analyst"]


@pytest.mark.parametrize("link, address, board, remote", [
    (LEVER_BOARD, lever_page(0), [lever_item(categories={"location": "Oslo"})], False),
    (LEVER_BOARD, lever_page(0), [{**lever_item(categories=None), "workplaceType": "remote"}], True),
    (ASHBY_BOARD, ASHBY_API, ashby_board(ashby_item(workplaceType="Remote")), True),
    (ASHBY_BOARD, ASHBY_API, ashby_board(ashby_item(workplaceType=None)), True),
    (ASHBY_BOARD, ASHBY_API, ashby_board(ashby_item(workplaceType="Hybrid")), False),
    (GREENHOUSE_BOARD, GREENHOUSE_LIST,
     greenhouse_board(greenhouse_item(location={"name": "REMOTE, Canada"})), True)])
def test_remote_is_what_the_site_marks_or_a_place_says(client, sites, link, address, board, remote):
    sites.add(address, board)
    added(client, link)
    assert found(client)[0]["remote"] is remote


def test_missing_places_and_dates_are_left_empty_and_listed_last(client, sites):
    sites.add(GREENHOUSE_LIST, greenhouse_board(
        greenhouse_item(1, "Cook", location=None, first_published=None),
        greenhouse_item(2, "Pilot", location={"name": " "}, first_published="soon"),
        greenhouse_item()))
    added(client)
    assert titles(client) == ["Data Analyst", "Cook", "Pilot"]
    assert [(p["places"], p["date"]) for p in found(client)[1:]] == [([], None)] * 2


@pytest.mark.parametrize("date", ["0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"])
def test_a_date_that_cannot_be_shown_everywhere_is_left_empty(client, sites, date):
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(first_published=date)))
    added(client)
    assert [p["date"] for p in found(client)] == [None]


def test_text_is_cleaned_and_no_description_is_stored(client, sites, database):
    sites.add(ASHBY_API, ashby_board(ashby_item(title="Data\u202e \n Analyst\x00")))
    added(client, ASHBY_BOARD)
    added(client, LEVER_BOARD)
    assert titles(client) == ["Data Analyst"] * 2
    with sqlite3.connect(database) as conn:  # the API could leave out what is stored
        stored = "\n".join(conn.iterdump())
    assert "Data Analyst" in stored
    assert "Secret of the description" not in stored and "build reports" not in stored
    assert "careers.example.com" not in stored


def test_the_list_is_the_same_after_a_restart(client, sites):
    added(client)
    before = found(client)
    with TestClient(app) as restarted:
        assert found(restarted) == before


def test_an_existing_database_gets_a_watchlist_without_losing_jobs(client, database, sites, job_id):
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE board_postings")
        conn.execute("DROP TABLE watched_companies")
    with TestClient(app) as upgraded:
        assert upgraded.get(f"/jobs/{job_id}").json()["title"] == JOB["title"]
        added(upgraded)
        assert len(found(upgraded)) == 1


# --- Deciding ---------------------------------------------------------------------------------

def mark(client, posting_id):
    return client.put(f"/found-postings/{posting_id}/not-interested").status_code


def undo(client, posting_id):
    return client.delete(f"/found-postings/{posting_id}/not-interested").status_code


def not_interested(client):
    return client.get("/not-interested").json()


def counts(client):
    return [(c["open_postings"], c["new_postings"]) for c in client.get("/watchlist").json()]


def test_a_posting_marked_not_interested_stays_hidden_also_if_it_reopens(client, sites):
    company_id = added(client)
    [posting] = found(client)
    assert mark(client, posting["id"]) == mark(client, posting["id"]) == 204
    assert found(client) == []
    assert counts(client) == [(0, 0)]

    sites.add(GREENHOUSE_LIST, greenhouse_board())
    check(client, company_id)
    assert [(p["title"], p["open"]) for p in not_interested(client)] == [("Data Analyst", False)]
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(), greenhouse_item(2, "Cook")))
    company = check(client, company_id)
    assert (company["open_postings"], company["new_postings"]) == (1, 1)
    with TestClient(app) as restarted:
        assert titles(restarted) == ["new Cook"]


def test_a_decision_can_be_undone(client, sites):
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(), greenhouse_item(2, "Cook")))
    added(client)
    before = found(client)
    for posting in before:
        mark(client, posting["id"])
    # The latest decision comes first.
    assert [p["id"] for p in not_interested(client)] == [p["id"] for p in reversed(before)]
    assert [(p["link"], p["company"]) for p in not_interested(client)] == [
        (p["link"], p["company"]) for p in reversed(before)]
    assert undo(client, before[0]["id"]) == undo(client, before[0]["id"]) == 204
    assert found(client) == before[:1]
    assert [p["id"] for p in not_interested(client)] == [before[1]["id"]]
    assert counts(client) == [(1, 0)]


def test_a_posting_that_is_not_known_cannot_be_decided_on(client):
    assert mark(client, 9) == undo(client, 9) == 404


def test_removing_a_company_forgets_what_was_decided(client, sites):
    company_id = added(client)
    mark(client, found(client)[0]["id"])
    client.delete(f"/watchlist/{company_id}")
    assert not_interested(client) == []
    added(client)
    assert titles(client) == ["Data Analyst"]


@pytest.mark.parametrize("board, saved", [
    (GREENHOUSE_BOARD, GREENHOUSE_LINK + "?gh_src=me"),
    (GREENHOUSE_BOARD, "https://boards.eu.greenhouse.io/ExampleHarbour/jobs/1234567"),
    (GREENHOUSE_BOARD, "https://boards.greenhouse.io/embed/job_app?for=exampleharbour&token=1234567"),
    (LEVER_BOARD, f"{LEVER_BOARD}/{uuid(1)}/apply"),
    (ASHBY_BOARD, f"{ASHBY_BOARD.lower()}/{uuid(1)}/application")])
def test_a_saved_posting_is_left_out_until_its_job_is_deleted(client, sites, board, saved):
    company_id = added(client, board)
    client.post("/jobs", json=JOB)  # one without a link
    job_id = client.post("/jobs", json={**JOB, "link": saved}).json()["id"]
    assert found(client) == []
    assert counts(client) == [(0, 0)]
    assert check(client, company_id)["open_postings"] == 0
    client.delete(f"/jobs/{job_id}")
    assert titles(client) == ["Data Analyst"]
    assert counts(client) == [(1, 0)]


def test_a_job_saved_from_another_posting_leaves_the_list_alone(client, sites):
    added(client)
    for link in (GREENHOUSE_LINK + "8", GREENHOUSE_LINK.replace("harbour", "bay"),
                 "https://www.example.com/jobs/1234567"):
        client.post("/jobs", json={**JOB, "link": link})
    assert titles(client) == ["Data Analyst"]


def test_a_watchlist_without_decisions_is_upgraded_in_place(client, database, sites):
    added(client)
    before = found(client)
    with sqlite3.connect(database) as conn:
        conn.execute("DROP TABLE not_interested")
    with TestClient(app) as upgraded:
        assert found(upgraded) == before
        assert mark(upgraded, before[0]["id"]) == 204
        assert found(upgraded) == []
