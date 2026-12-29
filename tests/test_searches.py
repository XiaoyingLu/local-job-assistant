"""Saved searches and the postings they find, through the HTTP API with the sites faked."""
import sqlite3
import time

import pytest
import requests
from fastapi.testclient import TestClient
from backend.app import himalayas
from backend.app.main import app
from tests.example_job import JOB
from tests.job_sites import (
    GREENHOUSE_BOARD, GREENHOUSE_LIST, FakeSites, add_search, greenhouse_board, greenhouse_item,
    himalayas_address, himalayas_guid, himalayas_item, himalayas_job, search_page,
)

SEARCH = {"words": "data analyst", "country": "Canada"}


@pytest.fixture
def sites(monkeypatch):
    fake = FakeSites(monkeypatch)
    fake.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item()))
    add_search(fake, [himalayas_item()])
    return fake


def save(client, **changes):
    answer = client.post("/searches", json={**SEARCH, **changes})
    assert answer.status_code == 201, answer.json()
    return answer.json()


def change(client, search_id, **changes):
    answer = client.patch(f"/searches/{search_id}", json=changes)
    assert answer.status_code == 200, answer.json()
    return answer.json()


def run(client, search_id):
    answer = client.post(f"/searches/{search_id}/check")
    assert answer.status_code == 200, answer.json()
    return answer.json()


def found(client):
    return client.get("/found-postings").json()


def titles(client):
    return [("new " if p["new"] else "") + p["title"] for p in found(client)]


def mark(client, posting):
    return client.put(f"/found-postings/{posting['id']}/not-interested").status_code


def undo(client, posting):
    return client.delete(f"/found-postings/{posting['id']}/not-interested").status_code


def not_interested(client):
    return client.get("/not-interested").json()


def test_a_saved_search_is_run_once_and_lists_what_it_finds(client, sites):
    search = save(client, words="  data   analyst ")
    assert {**SEARCH, "worldwide": True, "all_titles": False, "paused": False, "problem": "",
            "left_out": 0, "open_postings": 1, "new_postings": 0}.items() <= search.items()
    assert search["last_read"]
    assert client.get("/searches").json() == [search]
    [posting] = found(client)
    assert {"title": "Data Analyst", "company": "Example Harbour Ltd", "countries": ["Canada"],
            "remote": True, "date": "2026-03-02T12:00:00+00:00", "source": "Himalayas",
            "searches": [SEARCH], "new": False, "hidden": False,
            "link": f"{himalayas_guid()}?utm_source=api"}.items() <= posting.items()
    assert [r.url for r in sites.requests] == [search_page(1), search_page(2)]


def test_only_the_search_is_sent(client, sites):
    client.post("/jobs", json=JOB)
    client.patch("/posting-filters", json={"title_excludes": ["secret"]})
    save(client)
    for request in sites.requests:
        assert dict(request.headers) == {
            "User-Agent": "job-posting-reader", "Accept": "application/json", "Accept-Encoding": "gzip"}
        assert request.body is None


def test_jobs_open_worldwide_can_be_left_out(client, sites):
    add_search(sites, [himalayas_item()], worldwide=False)
    assert save(client, worldwide=False)["open_postings"] == 1
    assert [r.url for r in sites.requests] == [
        search_page(1, worldwide=False), search_page(2, worldwide=False)]


@pytest.mark.parametrize("changes", [
    {"words": " "}, {"words": "&"}, {"words": "a" * 201}, {"country": " "}, {"country": "a" * 101},
    {"words": None}, {"resume": "x"}])
def test_a_search_without_words_or_country_is_refused_without_a_request(client, sites, changes):
    assert client.post("/searches", json={**SEARCH, **changes}).status_code == 422
    search_id = save(client)["id"]
    sites.requests.clear()
    assert client.patch(f"/searches/{search_id}", json=changes).status_code == 422
    assert sites.requests == []


# --- Paging and titles ------------------------------------------------------------------------

def test_a_short_page_is_not_the_last_one_and_an_empty_one_is(client, sites):
    add_search(sites, [himalayas_item(1)], [himalayas_item(2), himalayas_item(1)], [himalayas_item(3)])
    assert save(client)["open_postings"] == len(found(client)) == 3
    assert len(sites.requests) == 4


def test_at_most_five_pages_are_read(client, sites):
    add_search(sites, *([himalayas_item(n)] for n in range(1, 9)))
    assert save(client)["open_postings"] == 5
    assert [r.url for r in sites.requests] == [search_page(n) for n in range(1, 6)]


@pytest.mark.parametrize("words, fits, does_not", [
    ("solutions engineer", ["Solution Engineer", "ENGINEER, Solutions", "Engineers (Solutions)"],
     ["Sales Engineer", "Solutions Engineering", "Resolution Engineer"]),
    ("engineer", ["Engineers"], ["Engineering"]),
    ("c++ developer", ["Developer - C++"], ["C Developer"]),
    ("c developer", ["C Developer"], ["C++ Developer", "C# Developer"]),
    (".net", [".NET Lead"], ["Internet Lead"]),
    ("“sales, support”", ["Support & Sales"], ["Sales"]),
    ("research & development", ["Development and Research"], ["Research"])])
def test_only_titles_with_every_word_are_listed(client, sites, words, fits, does_not):
    items = [himalayas_item(n, title) for n, title in enumerate(fits + does_not)]
    add_search(sites, items, items[-1:], words=words)
    search = save(client, words=words)
    assert sorted(titles(client)) == sorted(fits)
    assert search["left_out"] == len(does_not)

    search = change(client, search["id"], all_titles=True)
    assert sorted(titles(client)) == sorted(fits + does_not)
    assert search["left_out"] == 0


# --- Failures ---------------------------------------------------------------------------------

FAILURES = [
    ({"status": 429}, "too many requests"),
    ({"status": 400}, "country"),
    ({"status": 404}, "could not be read"),
    ({"status": 503}, "could not be read"),
    ({"status": 302, "headers": {"Location": "https://example.com/"}}, "could not be read"),
    ({"answer": requests.ConnectionError("dns: secret detail")}, "could not be read"),
    *(({"answer": answer}, "could not be understood") for answer in (
        None, {}, 5, {"jobs": None}, {"jobs": {}}, {"jobs": [None]}, {"jobs": [{"title": "x"}]},
        {"jobs": [himalayas_item(title=" ")]}, {"jobs": [himalayas_item(guid=5)]},
        {"jobs": [himalayas_item(guid="")]}, {"jobs": [himalayas_item(locationRestrictions="Canada")]},
        {"jobs": [himalayas_item(locationRestrictions=[1])]})),
    ({"answer": "a" * 5_000_000}, "too large")]


@pytest.mark.parametrize("page", [1, 2])
@pytest.mark.parametrize("failure, message", FAILURES)
def test_a_failed_search_says_why_and_keeps_its_postings(client, sites, failure, message, page):
    before = save(client)
    postings = found(client)
    add_search(sites, [himalayas_item(2)], [himalayas_item(3)])
    sites.add(search_page(page), **failure)
    sites.requests.clear()
    search = run(client, before["id"])
    assert message in search["problem"] and "secret" not in search["problem"]
    assert len(sites.requests) == page
    assert {**search, "problem": ""} == before
    assert client.get("/searches").json() == [search]
    assert found(client) == postings

    add_search(sites, [himalayas_item()])
    assert run(client, before["id"])["problem"] == ""


def test_a_search_is_saved_also_if_its_first_run_fails(client, sites):
    sites.add(search_page(), status=503)
    search = save(client)
    assert "could not be read" in search["problem"] and search["last_read"] is None
    add_search(sites, [himalayas_item()])
    assert run(client, search["id"])["new_postings"] == 0
    assert titles(client) == ["Data Analyst"]  # this was the first run


def test_the_time_limit_is_on_all_pages_together(client, sites, monkeypatch):
    monkeypatch.setattr(himalayas, "SECONDS", 0.3)
    for page in range(1, 6):
        sites.add(search_page(page), lambda: time.sleep(0.2) or {"jobs": [himalayas_item()]})
    started = time.monotonic()
    assert "too long" in save(client)["problem"]
    assert time.monotonic() - started < 1


def test_a_search_that_is_not_saved_is_not_found(client):
    assert client.patch("/searches/9", json={"paused": True}).status_code == 404
    assert client.post("/searches/9/check").status_code == 404
    assert client.delete("/searches/9").status_code == 404


# --- Results ----------------------------------------------------------------------------------

def test_what_is_missing_or_not_usable_is_left_empty(client, sites):
    item = himalayas_item(pubDate=None, expiryDate="soon", locationRestrictions=None)
    del item["applicationLink"]
    add_search(sites, [item])
    save(client)
    [posting] = found(client)
    assert (posting["date"], posting["countries"], posting["link"]) == (None, [], "")


@pytest.mark.parametrize("link", [
    "http://himalayas.app/x", "https://himalayas.app.example.com/x", "https://example.com/x",
    "https://me@himalayas.app/x", "https://himalayas.app:8443/x", "javascript:alert(1)",
    "https://himalayas.app\\@example.com/x", "https://himalayas.app/a b", "https://himalayas.app:x/", 5])
def test_only_links_to_himalayas_are_used(client, sites, link):
    add_search(sites, [himalayas_item(applicationLink=link)])
    save(client)
    assert [p["link"] for p in found(client)] == [""]


def test_text_is_cleaned_and_no_description_is_stored(client, sites, database):
    add_search(sites, [himalayas_item(title="Data\u202e \n Analyst\x00")])
    save(client)
    assert titles(client) == ["Data Analyst"]
    with sqlite3.connect(database) as conn:  # the API could leave out what is stored
        stored = "\n".join(conn.iterdump())
    assert "Data Analyst" in stored and "Secret of" not in stored


def test_a_posting_that_several_searches_find_is_listed_once(client, sites):
    add_search(sites, [himalayas_item()], words="analyst")
    first, second = save(client), save(client, words="analyst")
    [posting] = found(client)
    assert posting["searches"] == [SEARCH, {**SEARCH, "words": "analyst"}]
    assert [s["open_postings"] for s in client.get("/searches").json()] == [1, 1]

    # One new posting, although both find it.
    add_search(sites, [himalayas_item(), himalayas_item(2)])
    add_search(sites, [himalayas_item(), himalayas_item(2)], words="analyst")
    assert [run(client, s["id"])["new_postings"] for s in (first, second)] == [1, 0]
    assert titles(client) == ["new Data Analyst", "Data Analyst"]

    add_search(sites)
    run(client, first["id"])
    assert [p["searches"] for p in found(client)] == [[{**SEARCH, "words": "analyst"}]] * 2


def test_a_posting_already_listed_is_not_new_when_another_search_finds_it(client, sites):
    add_search(sites, words="analyst")
    save(client)
    other = save(client, words="analyst")
    add_search(sites, [himalayas_item()], words="analyst")
    assert run(client, other["id"])["new_postings"] == 0
    assert titles(client) == ["Data Analyst"]


def test_new_postings_come_first_then_the_latest_date_also_among_those_of_boards(client, sites):
    search_id = save(client)["id"]
    client.post("/watchlist", json={"link": GREENHOUSE_BOARD})
    day = 24 * 3600
    add_search(sites, [himalayas_item(),
                       himalayas_item(2, "Old Data Analyst", pubDate=1772452800 - 60 * day),
                       himalayas_item(3, "Data Analyst II", pubDate=1772452800 - 50 * day)])
    sites.add(GREENHOUSE_LIST, greenhouse_board(
        greenhouse_item(title="Pilot", first_published="2026-03-03T12:00:00Z"),
        greenhouse_item(2, "Cook", first_published="2026-01-05T12:00:00Z")))
    run(client, search_id)
    client.post(f"/watchlist/{client.get('/watchlist').json()[0]['id']}/check")
    assert titles(client) == ["new Data Analyst II", "new Cook", "new Old Data Analyst", "Pilot",
                              "Data Analyst"]
    run(client, search_id)
    assert titles(client)[0] == "new Cook"


def test_a_posting_leaves_when_a_run_that_read_everything_no_longer_has_it(client, sites):
    search_id = save(client)["id"]
    add_search(sites, *([himalayas_item(n, f"Data Analyst {n}")] for n in range(2, 7)), total=6)
    assert run(client, search_id)["open_postings"] == 6  # the site has more than was read
    assert "Data Analyst" in titles(client)
    add_search(sites, [himalayas_item(2)])
    assert run(client, search_id)["open_postings"] == 1
    add_search(sites, [himalayas_item(2), himalayas_item()])  # seen before, so not new
    assert run(client, search_id)["new_postings"] == 0
    assert len(found(client)) == 2


def closes(client, sites, *pages, total):
    """Whether a posting that a run finds no more leaves the list, given the site's total."""
    add_search(sites, [himalayas_item(99)])
    search_id = save(client)["id"]
    add_search(sites, *pages, total=total)
    assert run(client, search_id)["problem"] == ""
    return himalayas_guid(99) + "?utm_source=api" not in [p["link"] for p in found(client)]


FIVE_PAGES = [[himalayas_item(n)] for n in range(1, 6)]


@pytest.mark.parametrize("pages, total, closed", [
    (FIVE_PAGES, 5, True),  # without an empty page, since a sixth is not read
    (FIVE_PAGES, 6, False),
    (FIVE_PAGES, 4, False),  # the count is out of date, so there may be more
    (FIVE_PAGES[:2], 2, True),
    (FIVE_PAGES[:2], 1, True),
    (FIVE_PAGES[:2], 3, False),  # one was lost when the results shifted
    ([[himalayas_item(1)], [himalayas_item(1)]], 2, False),
    ([], 1, False), ([], 0, True)])
def test_a_missing_posting_only_leaves_if_all_that_the_site_counts_were_read(
        client, sites, pages, total, closed):
    assert closes(client, sites, *pages, total=total) is closed


@pytest.mark.parametrize("total", ["2", -1, True, 1.5, {}])
def test_without_a_usable_count_an_empty_page_is_the_end(client, sites, total):
    assert closes(client, sites, *FIVE_PAGES[:2], total=total) is True
    client.delete("/searches/1")
    assert closes(client, sites, *FIVE_PAGES, total=total) is False


def test_a_posting_whose_title_no_longer_fits_leaves(client, sites):
    search_id = save(client)["id"]
    add_search(sites, [himalayas_item(title="Cook")], *([himalayas_item(n)] for n in range(2, 7)))
    run(client, search_id)
    assert himalayas_guid(1) not in [p["link"].split("?")[0] for p in found(client)]


def test_a_posting_leaves_when_it_expires(client, sites):
    add_search(sites, [himalayas_item(expiryDate=int(time.time()) + 2), himalayas_item(2),
                       himalayas_item(3, expiryDate=1772452800)])
    search = save(client)
    assert search["open_postings"] == len(found(client)) == 2
    time.sleep(2.1)
    assert len(found(client)) == client.get("/searches").json()[0]["open_postings"] == 1


def test_title_filters_apply_and_the_place_filter_does_not(client, sites):
    save(client)
    client.patch("/posting-filters", json={"places": ["Oslo"]})
    assert [p["hidden"] for p in found(client)] == [False]
    client.patch("/posting-filters", json={"title_excludes": ["analyst"]})
    assert [p["hidden"] for p in found(client)] == [True]


# --- Changing, pausing and removing -----------------------------------------------------------

def test_a_changed_search_runs_and_forgets_what_only_it_found(client, sites):
    add_search(sites, [himalayas_item(), himalayas_item(2, "Data Analyst II")])
    add_search(sites, [himalayas_item()], words="analyst")
    add_search(sites, [himalayas_item(3, "Pilot")], words="pilot", country="Norway")
    first, _ = save(client), save(client, words="analyst")
    sites.requests.clear()
    search = change(client, first["id"], words="pilot", country="Norway")
    assert (search["words"], search["country"], search["new_postings"]) == ("pilot", "Norway", 0)
    assert len(sites.requests) == 2
    assert sorted(titles(client)) == ["Data Analyst", "Pilot"]


def test_saving_a_search_unchanged_runs_it_once_and_forgets_nothing(client, sites):
    search = save(client)
    add_search(sites, [himalayas_item(2)], total=2)
    sites.requests.clear()
    again = change(client, search["id"], **SEARCH, worldwide=True, all_titles=False)
    assert (again["changed_at"], again["new_postings"]) == (search["changed_at"], 1)
    assert titles(client) == ["new Data Analyst", "Data Analyst"]
    assert [r.url for r in sites.requests] == [search_page(1), search_page(2)]
    sites.requests.clear()
    change(client, search["id"], paused=True)
    change(client, search["id"], **SEARCH)
    change(client, search["id"], paused=False)
    assert sites.requests == [] and len(found(client)) == 2


def test_a_search_whose_first_run_failed_can_be_run_by_saving_it_again(client, sites):
    sites.add(search_page(), status=429)
    search_id = save(client)["id"]
    add_search(sites, [himalayas_item()])
    again = change(client, search_id, **SEARCH)
    assert (again["problem"], again["open_postings"], again["new_postings"]) == ("", 1, 0)


def test_a_changed_search_that_fails_has_no_postings_of_the_old_one(client, sites):
    search_id = save(client)["id"]
    sites.add(search_page(words="cook"), status=429)
    search = change(client, search_id, words="cook")
    assert "too many requests" in search["problem"] and search["last_read"] is None
    assert found(client) == []


def test_a_paused_search_is_not_run_and_its_postings_are_not_listed(client, sites):
    add_search(sites, [himalayas_item()], words="analyst")
    first, second = save(client), save(client, words="analyst")
    sites.requests.clear()
    assert change(client, first["id"], paused=True)["open_postings"] == 0
    assert [p["searches"] for p in found(client)] == [[{**SEARCH, "words": "analyst"}]]
    change(client, second["id"], paused=True)
    assert found(client) == []
    assert client.post(f"/searches/{first['id']}/check").status_code == 409
    change(client, first["id"], all_titles=True)
    assert sites.requests == []

    change(client, second["id"], paused=False)
    assert titles(client) == ["Data Analyst"] and sites.requests == []


@pytest.mark.parametrize("meanwhile", [{"words": "cook"}, {"paused": True}])
def test_results_of_a_search_that_was_changed_meanwhile_are_dropped(client, sites, meanwhile):
    add_search(sites, words="cook")
    search_id = save(client)["id"]
    answer = {"jobs": [himalayas_item(2, "Data Analyst II")]}

    def change_first():
        change(client, search_id, **meanwhile)
        return answer
    sites.add(search_page(), change_first)
    search = run(client, search_id)
    assert meanwhile.items() <= search.items()
    change(client, search_id, paused=False)
    assert "Data Analyst II" not in titles(client)


def test_a_removed_search_takes_its_postings_with_it(client, sites):
    search_id = save(client)["id"]
    assert client.delete(f"/searches/{search_id}").status_code == 204
    assert client.get("/searches").json() == found(client) == not_interested(client) == []


# --- Deciding ---------------------------------------------------------------------------------

def test_a_decision_and_its_undo(client, sites):
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(title="Pilot")))
    search_id = save(client)["id"]
    client.post("/watchlist", json={"link": GREENHOUSE_BOARD})
    before = found(client)
    assert len(before) == 2 and len({p["id"] for p in before}) == 2
    for posting in before + before[:1]:
        assert mark(client, posting) == 204
    assert found(client) == []
    assert run(client, search_id)["open_postings"] == 0 and found(client) == []
    # The latest decision comes first, whatever found the posting.
    assert [p["id"] for p in not_interested(client)] == [p["id"] for p in reversed(before)]
    for posting in before:
        assert undo(client, posting) == undo(client, posting) == 204
    assert found(client) == before and not_interested(client) == []
    for posting in reversed(before):
        mark(client, posting)
    assert [p["id"] for p in not_interested(client)] == [p["id"] for p in before]


def test_a_posting_that_is_not_known_cannot_be_decided_on(client):
    assert mark(client, {"id": "s9"}) == undo(client, {"id": "s9"}) == 404


@pytest.mark.parametrize("removed", [True, False])
def test_a_decision_lasts_after_its_search_is_changed_or_removed(client, sites, removed):
    add_search(sites, words="cook")
    search_id = save(client)["id"]
    [posting] = found(client)
    mark(client, posting)
    if removed:
        client.delete(f"/searches/{search_id}")
    else:
        change(client, search_id, words="cook")
    [kept] = not_interested(client)
    assert (kept["title"], kept["open"], kept["searches"]) == ("Data Analyst", True, [])
    save(client)
    assert found(client) == []
    [kept] = not_interested(client)
    assert kept["searches"] == [SEARCH]
    assert undo(client, kept) == 204
    assert titles(client) == ["Data Analyst"]


def test_an_undone_posting_that_no_search_finds_is_forgotten(client, sites):
    search_id = save(client)["id"]
    [posting] = found(client)
    mark(client, posting)
    client.delete(f"/searches/{search_id}")
    assert undo(client, posting) == 204
    assert not_interested(client) == found(client) == []


def test_a_closed_posting_that_was_marked_says_so(client, sites):
    search_id = save(client)["id"]
    mark(client, found(client)[0])
    add_search(sites)
    run(client, search_id)
    assert [p["open"] for p in not_interested(client)] == [False]


@pytest.mark.parametrize("company", [None, 5, "missing"])
def test_a_result_without_a_company_does_not_fail_the_search(client, sites, company):
    item = himalayas_item(2, "Senior Data Analyst", companyName=company)
    if company == "missing":
        del item["companyName"]
    add_search(sites, [himalayas_item(), item])
    assert (save(client)["problem"], len(found(client))) == ("", 2)
    assert [p["company"] for p in found(client)] == ["Example Harbour Ltd", ""]


# --- Review and save --------------------------------------------------------------------------

def review(client, posting=None):
    return client.post(f"/found-postings/{(posting or found(client)[0])['id']}/review")


def test_a_review_reads_the_posting_again_and_saves_nothing(client, sites):
    save(client)
    sites.add(himalayas_address(), himalayas_job(locationRestrictions=["Canada", "Norway"]))
    sites.requests.clear()
    answer = review(client)
    assert answer.status_code == 200
    assert answer.json() == {
        "title": "Data Analyst", "company": "Example Harbour Ltd", "location": "Canada, Norway",
        "link": himalayas_guid() + "?utm_source=api",
        "description": "Example Harbour runs ferries.\n\nThe role\nYou will build reports & "
                       "dashboards.\n- SQL\n- Python",
        "check_company": False, "location_shortened": False, "saved_job": None}
    [request] = sites.requests
    assert request.url == himalayas_address() and request.body is None
    assert dict(request.headers) == {
        "User-Agent": "job-posting-reader", "Accept": "application/json", "Accept-Encoding": "gzip"}
    assert client.get("/jobs").json() == []
    assert titles(client) == ["Data Analyst"]


def test_a_posting_open_worldwide_says_so_and_a_missing_company_is_guessed(client, sites):
    save(client)
    sites.add(himalayas_address(), himalayas_job(locationRestrictions=[], companyName=""))
    proposal = review(client).json()
    assert proposal["location"] == "Worldwide"
    assert (proposal["company"], proposal["check_company"]) == ("Example Harbour", True)


def test_a_location_too_long_for_a_job_is_shortened_and_reported(client, sites):
    save(client)
    countries = [f"Country {n}" for n in range(100, 250)]
    sites.add(himalayas_address(), himalayas_job(locationRestrictions=countries))
    proposal = review(client).json()
    assert proposal["location_shortened"] is True
    assert proposal["location"].startswith("Country 100, Country 101, ")
    assert client.post("/jobs", json={**JOB, "location": proposal["location"]}).status_code == 200


@pytest.mark.parametrize("status", [404, 410])
def test_a_posting_that_has_closed_says_so_and_leaves_the_list(client, sites, status):
    add_search(sites, [himalayas_item()], words="analyst")
    first, _ = save(client), save(client, words="analyst")
    [posting] = found(client)
    sites.add(himalayas_address(), {"ok": False, "errors": "x", "expired": True}, status=status)
    answer = review(client, posting)
    assert answer.status_code == 410 and "closed" in answer.json()["detail"]
    assert found(client) == []
    assert [s["open_postings"] for s in client.get("/searches").json()] == [0, 0]
    mark(client, posting)
    assert [p["open"] for p in not_interested(client)] == [False]
    undo(client, posting)
    run(client, first["id"])  # it is there again
    assert titles(client) == ["Data Analyst"]


@pytest.mark.parametrize("answer, message", [
    ({"status": 429}, "too many requests"),
    ({"status": 503}, "could not be read"),
    ({"status": 302, "headers": {"Location": "https://example.com"}}, "could not be read"),
    ({"answer": requests.ConnectionError("lost")}, "could not be read"),
    ({"answer": ["x"]}, "could not be understood"),
    ({"answer": himalayas_job(title="")}, "could not be understood"),
    ({"answer": himalayas_job(description=None)}, "could not be understood"),
    ({"answer": himalayas_job(description="<p>Short</p>")}, "too little text")])
def test_a_posting_that_cannot_be_read_says_why_and_stays(client, sites, answer, message):
    save(client)
    sites.add(himalayas_address(), **answer)
    refused = review(client)
    assert refused.status_code in (429, 502)
    assert message in refused.json()["detail"] and "Paste the text" in refused.json()["detail"]
    assert titles(client) == ["Data Analyst"]


@pytest.mark.parametrize("guid", [
    "12345", "http://himalayas.app/companies/a/jobs/b", "https://example.com/companies/a/jobs/b",
    "https://himalayas.app@example.com/companies/a/jobs/b", "https://himalayas.app:8080/companies/a/jobs/b",
    "https://himalayas.app/companies/../jobs/b", "https://himalayas.app/companies/a/jobs/b/../../c",
    "https://himalayas.app/companies/a/jobs/%2e%2e", "https://himalayas.app/companies/a/jobs/b?c=d",
    "https://himalayas.app/companies/a/jobs/b#c", "https://himalayas.app/companies/a/jobs/b\n",
    "https://himalayas.app/companies/a/jobs/", "https://himalayas.app/jobs/api/search"])
def test_only_the_address_of_a_posting_is_ever_asked_for(client, sites, guid):
    add_search(sites, [himalayas_item(guid=guid)])
    save(client)
    sites.requests.clear()
    answer = review(client)
    assert answer.status_code == 502 and "Paste the text" in answer.json()["detail"]
    assert sites.requests == []
    assert titles(client) == ["Data Analyst"]


def test_a_posting_that_no_search_finds_cannot_be_reviewed(client, sites):
    assert client.post("/found-postings/s99/review").status_code == 404


def counts(client):
    return [(s["open_postings"], s["new_postings"]) for s in client.get("/searches").json()]


@pytest.mark.parametrize("saved", [
    himalayas_guid() + "?utm_source=api", himalayas_guid(), himalayas_guid() + "/?utm_source=me#top",
    himalayas_guid().replace("himalayas", "www.Himalayas")])
def test_a_saved_posting_is_left_out_until_its_job_is_deleted(client, sites, saved):
    search_id = save(client)["id"]
    [posting] = found(client)
    client.post("/jobs", json=JOB)  # one without a link
    job_id = client.post("/jobs", json={**JOB, "link": saved}).json()["id"]
    assert found(client) == [] and counts(client) == [(0, 0)]
    assert run(client, search_id)["open_postings"] == 0
    # Reviewed again all the same, for example in another window.
    sites.add(himalayas_address(), himalayas_job())
    assert review(client, posting).json()["saved_job"] == {
        "id": job_id, "title": JOB["title"], "company": JOB["company"]}
    client.delete(f"/jobs/{job_id}")
    assert titles(client) == ["Data Analyst"] and counts(client) == [(1, 0)]


def test_a_link_of_another_form_is_compared_as_it_is(client, sites):
    link = "https://himalayas.app/apply?job=1"
    add_search(sites, [himalayas_item(applicationLink=link),
                       himalayas_item(2, applicationLink=link + "2")])
    save(client)
    client.post("/jobs", json={**JOB, "link": link})
    assert [p["link"] for p in found(client)] == [link + "2"]


def test_a_job_saved_from_another_posting_leaves_the_list_alone(client, sites):
    add_search(sites, [himalayas_item(), himalayas_item(2, applicationLink="http://example.com")])
    save(client)
    for link in (himalayas_guid(3), himalayas_guid().replace("harbour", "bay"),
                 himalayas_guid().replace("himalayas.app", "example.com")):
        client.post("/jobs", json={**JOB, "link": link})
    assert len(found(client)) == 2


# --- Doubles ----------------------------------------------------------------------------------

def watch(client):
    return client.post("/watchlist", json={"link": GREENHOUSE_BOARD}).json()["id"]


def sources(client):
    return [p["source"] for p in found(client)]


def test_a_posting_that_is_also_on_a_watched_board_is_listed_once(client, sites):
    add_search(sites, [himalayas_item(), himalayas_item(2, "Senior Data Analyst")])
    search_id = save(client)["id"]
    company_id = watch(client)
    assert [(p["title"], p["source"]) for p in found(client)] == [
        ("Data Analyst", "Greenhouse"), ("Senior Data Analyst", "Himalayas")]
    assert counts(client) == [(1, 0)]
    # Another company of the same title is not a double.
    client.patch(f"/watchlist/{company_id}", json={"name": "Example Bay"})
    assert len(found(client)) == 3 and counts(client) == [(2, 0)]
    client.patch(f"/watchlist/{company_id}", json={"name": "Example Harbour"})

    # A new one is counted once too.
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(), greenhouse_item(2, "Data Analyst II")))
    add_search(sites, [himalayas_item(), himalayas_item(3, "Data Analyst II")])
    client.post(f"/watchlist/{company_id}/check")
    assert run(client, search_id)["new_postings"] == 0
    assert titles(client) == ["new Data Analyst II", "Data Analyst"]
    assert sources(client) == ["Greenhouse", "Greenhouse"]


@pytest.mark.parametrize("on_board, found_by_search, same", [
    (("Example Harbour", "Data Analyst"), ("EXAMPLE  HARBOUR, Ltd.", "data analyst"), True),
    (("Example Harbour B.V.", "Data Analyst"), ("Example Harbour GmbH & Co. KG", "Data Analyst"), True),
    (("Example-Harbour A/S", "Sr. Data Analyst (Remote)"), ("Example Harbour", "Sr Data Analyst - Remote"), True),
    (("Harbour's Inc", "Data Analyst"), ("Harbour’s, Inc.", "Data Analyst"), True),
    (("Example Harbour", "Data Analyst"), ("Example Harbour Foods", "Data Analyst"), False),
    (("Example Harbour", "Data Analyst"), ("Example Harbour", "Data Analyst II"), False),
    (("Example Harbour", "Data Analyst, Ltd"), ("Example Harbour", "Data Analyst"), False),
    (("Example Harbour", "Data Analyst, C++"), ("Example Harbour", "Data Analyst, C#"), False),
    (("Example Harbour", "Data Analyst, C"), ("Example Harbour", "Data Analyst, C++"), False),
    (("Inc", "Data Analyst"), ("Ltd", "Data Analyst"), False),
    (("Example Harbour", "Data Analyst कि"), ("Example Harbour", "Data Analyst का"), False),
    (("Example Harbour", "Data Analyst"), ("", "Data Analyst"), False)])
def test_companies_and_titles_are_compared_by_their_words(client, sites, on_board, found_by_search, same):
    sites.add(GREENHOUSE_LIST, greenhouse_board(
        greenhouse_item(company_name=on_board[0], title=on_board[1])))
    add_search(sites, [himalayas_item(companyName=found_by_search[0], title=found_by_search[1])])
    watch(client)
    save(client)
    assert sorted(sources(client)) == (["Greenhouse"] if same else ["Greenhouse", "Himalayas"])


def test_a_posting_without_a_company_is_never_a_double(client, sites):
    # No name can be guessed from this board's link, so its company has none either.
    sites.add(GREENHOUSE_LIST.replace("exampleharbour", "-"),
              greenhouse_board(greenhouse_item(company_name="")))
    company = client.post("/watchlist", json={"link": GREENHOUSE_BOARD.replace("exampleharbour", "-")})
    assert company.json()["name"] == ""
    add_search(sites, [himalayas_item(companyName=None)])
    assert save(client)["open_postings"] == 1 and len(found(client)) == 2


def test_a_double_is_left_out_also_after_a_decision_on_the_one_of_the_board(client, sites):
    save(client), watch(client)
    [posting] = found(client)
    mark(client, posting)
    assert found(client) == [] and counts(client) == [(0, 0)]
    undo(client, posting)
    client.post("/jobs", json={**JOB, "link": posting["link"]})
    assert found(client) == []


@pytest.mark.parametrize("ends", ["closed", "removed"])
def test_a_double_is_listed_again_without_the_one_of_the_board(client, sites, ends):
    search_id = save(client)["id"]
    company_id = watch(client)
    assert sources(client) == ["Greenhouse"]
    if ends == "closed":
        sites.add(GREENHOUSE_LIST, greenhouse_board())
        client.post(f"/watchlist/{company_id}/check")
    else:
        client.delete(f"/watchlist/{company_id}")
    assert sources(client) == ["Himalayas"] and counts(client) == [(1, 0)]
    add_search(sites)  # but not once it has closed too
    run(client, search_id)
    assert found(client) == []


# --- Storage ----------------------------------------------------------------------------------

def test_an_existing_database_gets_searches_without_losing_anything(client, database, sites, job_id):
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(title="Pilot"), greenhouse_item(2, "Cook")))
    client.post("/watchlist", json={"link": GREENHOUSE_BOARD})
    mark(client, found(client)[0])
    before = found(client), not_interested(client)
    with sqlite3.connect(database) as conn:
        for table in ("search_finds", "search_postings", "saved_searches"):
            conn.execute(f"DROP TABLE {table}")
    with TestClient(app) as upgraded:
        assert (found(upgraded), not_interested(upgraded)) == before
        assert upgraded.get(f"/jobs/{job_id}").json()["title"] == JOB["title"]
        save(upgraded)
        assert len(found(upgraded)) == 2
    with TestClient(app) as restarted:
        assert len(found(restarted)) == 2 and len(restarted.get("/searches").json()) == 1
