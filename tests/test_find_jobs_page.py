"""The Find jobs tab, with Streamlit's test tool, the real backend in this process and the job
sites faked."""
import sqlite3
import time

import pytest
import requests
import streamlit as st

from backend.app import config
from tests.job_sites import (
    ASHBY_API, ASHBY_BOARD, GREENHOUSE_API, GREENHOUSE_BOARD, GREENHOUSE_LINK, GREENHOUSE_LIST,
    LEVER_BOARD, FakeSites, add_search, ashby_board, ashby_item, greenhouse, greenhouse_board,
    greenhouse_item, himalayas_address, himalayas_guid, himalayas_item, himalayas_job, lever,
    lever_item, lever_page, search_page, uuid,
)
from tests.pages import tab
from tests.test_applications_page import (  # noqa: F401 (backend is a fixture)
    add_job, backend, open_page, widget,
)
from tests.test_import_page import filled_in

CHECK = "Check for new postings"


@pytest.fixture
def sites(backend, monkeypatch):  # noqa: F811
    fake = FakeSites(monkeypatch)
    fake.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item()))
    fake.add(lever_page(0), [lever_item(title="Cook")])
    fake.add(ASHBY_API, ashby_board(ashby_item(title="Pilot")))
    return fake


def find_tab(page):
    return tab(page, "Find jobs")


def click(page, label):
    widget(find_tab(page), "button", label).click().run()
    assert not page.exception


def paste(page, link):
    widget(find_tab(page), "text_input", "Link to a job board").set_value(link)
    click(page, "Add company")


def shown(page, *kinds):
    return "\n".join(m.value for kind in kinds for m in getattr(find_tab(page), kind)).replace("\\", "")


def titles(page):
    """The postings in the list, from the top."""
    return [m.value.replace("\\", "") for m in find_tab(page).markdown if m.value.startswith("**")]


def watch(backend, *links):  # noqa: F811
    return [backend.post("/watchlist", json={"link": link}).json()["id"] for link in links]


def test_a_company_is_added_and_its_postings_are_listed(backend, sites):  # noqa: F811
    page = open_page()
    assert page.tabs[0].label.endswith("Find jobs")  # the first of the tabs
    assert "No companies yet" in shown(page, "info")
    assert widget(find_tab(page), "button", CHECK).disabled
    paste(page, LEVER_BOARD)
    assert "Added Example Harbour" in shown(page, "success")
    assert "Check the name" in shown(page, "warning")
    assert widget(find_tab(page), "text_input", "Link to a job board").value == ""
    assert titles(page) == ["**Cook**"]
    assert "Example Harbour · Rotterdam; Remote · Remote · 2026-03-02" in shown(page, "caption")
    assert [b.url.startswith(LEVER_BOARD + "/") for b in find_tab(page).link_button] == [True]
    page.run()  # the page asks no site by itself
    assert len(sites.requests) == 1
    assert "Added" not in shown(page, "success")


@pytest.mark.parametrize("link, message", [
    ("https://www.example.com/careers", "own page cannot"),
    ("https://jobs.lever.co/unknown", "board was not found"),
    (GREENHOUSE_BOARD, "already on your watchlist")])
def test_a_link_that_cannot_be_added_is_explained_and_stays(backend, sites, link, message):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    paste(page, link)
    assert message in shown(page, "error")
    assert widget(find_tab(page), "text_input", "Link to a job board").value == link
    assert len(backend.get("/watchlist").json()) == 1


def test_one_button_checks_all_companies_also_when_one_fails(backend, sites, monkeypatch):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD, ASHBY_BOARD)
    page = open_page()
    sites.requests.clear()
    sites.add(GREENHOUSE_LIST, greenhouse_board(
        greenhouse_item(), greenhouse_item(2, "Deckhand", first_published="2025-01-01T12:00:00Z")))
    sites.add(lever_page(0), status=503)
    steps, progress = [], st.progress
    monkeypatch.setattr(st, "progress", lambda value, text=None: steps.append(text) or progress(value, text))
    click(page, CHECK)
    assert len(sites.requests) == 3
    assert "Checked 3 companies: 1 new posting. 1 could not be checked." in shown(page, "success")
    assert "Lever could not be read" in shown(page, "warning")
    assert titles(page) == ["**Deckhand** :blue-badge[New]", "**Data Analyst**", "**Cook**", "**Pilot**"]
    assert steps and all("of 3" in step for step in steps)

    sites.add(lever_page(0), [])
    click(page, CHECK)
    assert "could not be read" not in shown(page, "warning")
    assert titles(page) == ["**Data Analyst**", "**Pilot**", "**Deckhand**"]


def test_a_backend_that_stops_answering_for_one_company_does_not_stop_the_check(backend, sites, monkeypatch):  # noqa: F811
    first, second = watch(backend, GREENHOUSE_BOARD, LEVER_BOARD)
    page = open_page()
    send = requests.Session.request

    def flaky(self, method, url, **options):
        if url.endswith(f"/watchlist/{first}/check"):
            raise requests.ConnectionError("lost")
        return send(self, method, url, **options)
    monkeypatch.setattr(requests.Session, "request", flaky)
    sites.add(lever_page(0), [lever_item(title="Cook"), lever_item(2, "Mate")])
    click(page, CHECK)
    assert "Example Harbour Ltd: lost" in shown(page, "error")
    assert "**Mate** :blue-badge[New]" in titles(page)


def test_each_company_shows_when_it_was_read_and_why_it_failed(backend, sites):  # noqa: F811
    [company_id] = watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    assert "Greenhouse · 1 open posting to decide on · last read 20" in shown(page, "caption")
    sites.add(GREENHOUSE_LIST, status=404)
    backend.post(f"/watchlist/{company_id}/check")
    page.run()
    assert "last read 20" in shown(page, "caption")
    assert "board was not found" in shown(page, "warning")
    assert titles(page) == ["**Data Analyst**"]


def test_a_company_is_renamed(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    widget(find_tab(page), "text_input", "Company name").set_value("Harbour & Sons")
    click(page, "Save name")
    assert backend.get("/watchlist").json()[0]["name"] == "Harbour & Sons"
    assert "Harbour & Sons · Rotterdam" in shown(page, "caption")
    widget(find_tab(page), "text_input", "Company name").set_value(" ")
    click(page, "Save name")
    assert "Not saved" in shown(page, "error")
    assert backend.get("/watchlist").json()[0]["name"] == "Harbour & Sons"


def test_a_company_is_removed_only_after_asking(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD)
    job_id = add_job(backend, "Analyst")
    page = open_page()
    click(page, "Remove company")
    assert "Saved jobs stay" in shown(page, "warning")
    assert "“Not interested” decisions are deleted" in shown(page, "warning")
    assert len(backend.get("/watchlist").json()) == 2
    click(page, "Keep company")
    assert "Saved jobs stay" not in shown(page, "warning")
    click(page, "Remove company")
    click(page, "Remove this company")
    assert len(backend.get("/watchlist").json()) == 1
    assert len(titles(page)) == 1
    assert "Saved jobs stay" not in shown(page, "warning")
    assert [job["id"] for job in backend.get("/jobs").json()] == [job_id]


def press(page, key):
    """A button that each company has."""
    find_tab(page).button(key=key).click().run()
    assert not page.exception


@pytest.mark.parametrize("first, latest", [(0, 1), (1, 0)])
def test_only_the_company_pressed_last_is_asked_about(backend, sites, first, latest):  # noqa: F811
    ids = watch(backend, LEVER_BOARD, GREENHOUSE_BOARD)
    for company_id, name in zip(ids, ("Aardvark", "Zebra")):  # the first is above the other
        backend.patch(f"/watchlist/{company_id}", json={"name": name})
    page = open_page()
    press(page, f"remove_{ids[first]}")
    press(page, f"remove_{ids[latest]}")
    assert [w.value for w in find_tab(page).warning if "Stop watching" in w.value] == [
        f"Stop watching {('Aardvark', 'Zebra')[latest]}? Its postings and your “Not interested” "
        "decisions are deleted. Saved jobs stay."]
    click(page, "Remove this company")
    assert [c["id"] for c in backend.get("/watchlist").json()] == [ids[first]]


def test_hundreds_of_postings_are_shown_in_parts(backend, sites):  # noqa: F811
    sites.add(GREENHOUSE_LIST, greenhouse_board(*(
        greenhouse_item(n, f"Job {n}", first_published=None) for n in range(1, 401))))
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    assert "400 open postings to decide on" in shown(page, "markdown")
    assert titles(page) == [f"**Job {n}**" for n in range(1, 26)]
    click(page, "Show 25 more")
    assert titles(page)[-1] == "**Job 50**" and len(titles(page)) == 50
    click(page, CHECK)  # what is new must be in sight
    assert len(titles(page)) == 25


def test_text_from_a_site_is_never_shown_as_markdown(backend, sites):  # noqa: F811
    trap = "![x](https://tracker.example/x.png) <b>:red[y]</b>"
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(
        title=trap, location={"name": trap}, company_name=trap)))
    page = open_page()
    paste(page, GREENHOUSE_BOARD)
    messages = [m.value for kind in ("markdown", "caption", "success", "warning")
                for m in getattr(find_tab(page), kind)] + [e.label for e in find_tab(page).expander]
    assert sum("tracker" in m for m in messages) >= 3
    assert not any("![x](" in m or "<b>" in m or ":red[" in m for m in messages)


def test_only_signs_that_markdown_knows_are_escaped(backend, sites):  # noqa: F811
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(location={"name": "Oslo • Köln – [x]"})))
    watch(backend, GREENHOUSE_BOARD)
    # Markdown shows a backslash before any other sign.
    assert any("Oslo • Köln – \\[x\\]" in c.value for c in find_tab(open_page()).caption)


def test_a_posting_without_a_place_says_so(backend, sites):  # noqa: F811
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(location=None, first_published=None)))
    watch(backend, GREENHOUSE_BOARD)
    assert "Example Harbour Ltd · place not given" in shown(open_page(), "caption")


@pytest.mark.parametrize("zone, date", [
    ("America/Los_Angeles", "0001-01-01T00:00:00+00:00"),
    ("Pacific/Auckland", "9999-12-31T23:59:59+00:00")])
def test_a_stored_date_that_cannot_be_shown_is_left_out(backend, sites, monkeypatch, zone, date):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    # As an earlier version stored it; such a date is no longer taken from a site.
    with sqlite3.connect(config.settings.database_path) as conn:
        conn.execute("UPDATE board_postings SET date=?", (date,))
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", zone)
            time.tzset()
            page = open_page()
    finally:
        time.tzset()
    assert titles(page) == ["**Data Analyst**"]
    assert "Example Harbour Ltd · Rotterdam, Netherlands" in shown(page, "caption").split("\n")


INCLUDES, EXCLUDES, PLACES = "Title includes", "Title excludes", "Places"
REMOTE, HIDDEN = "Remote also counts", "Show the hidden postings instead"


def set_filter(page, kind, label, value):
    widget(find_tab(page), kind, label).set_value(value).run()
    assert not page.exception


def test_filters_hide_postings_at_once_and_stay_after_a_restart(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD, ASHBY_BOARD)
    page = open_page()
    sites.requests.clear()
    assert "whole words" in shown(page, "caption") and "“Internal”" in shown(page, "caption")
    assert "hidden" not in shown(page, "caption")
    set_filter(page, "text_area", EXCLUDES, "pilot\nship cook")
    assert titles(page) == ["**Data Analyst**", "**Cook**"]
    assert "2 open postings" in shown(page, "markdown")
    assert "1 posting is hidden by your filters." in shown(page, "caption")
    set_filter(page, "text_area", PLACES, "Rotterdam, Netherlands")
    assert titles(page) == ["**Data Analyst**"]
    assert "2 postings are hidden by your filters." in shown(page, "caption")
    set_filter(page, "checkbox", REMOTE, True)
    assert titles(page) == ["**Data Analyst**", "**Cook**"]
    page = open_page()
    assert titles(page) == ["**Data Analyst**", "**Cook**"]
    assert widget(find_tab(page), "text_area", EXCLUDES).value == "pilot\nship cook"
    assert widget(find_tab(page), "checkbox", REMOTE).value is True
    set_filter(page, "text_area", INCLUDES, "Deckhand")
    assert titles(page) == [] and "0 open postings" in shown(page, "markdown")
    for label in (INCLUDES, EXCLUDES, PLACES):
        set_filter(page, "text_area", label, "")
    assert len(titles(page)) == 3 and "hidden" not in shown(page, "caption")
    assert sites.requests == []


def test_the_hidden_postings_can_be_looked_at(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD)
    page = open_page()
    assert not find_tab(page).toggle
    set_filter(page, "text_area", INCLUDES, "cook")
    set_filter(page, "toggle", HIDDEN, True)
    assert titles(page) == ["**Data Analyst**"]
    assert "1 hidden posting" in shown(page, "markdown")
    set_filter(page, "toggle", HIDDEN, False)
    assert titles(page) == ["**Cook**"]


def test_a_check_says_how_many_new_postings_are_hidden(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    backend.patch("/posting-filters", json={"title_excludes": ["deckhand"]})
    page = open_page()
    sites.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(), greenhouse_item(2, "Deckhand")))
    click(page, CHECK)
    assert "1 posting is hidden by your filters, 1 of them new." in shown(page, "caption")
    # A check shows what passes the filters again.
    set_filter(page, "toggle", HIDDEN, True)
    click(page, CHECK)
    assert titles(page) == ["**Data Analyst**"]


def test_a_changed_filter_shows_the_first_part_of_the_list(backend, sites):  # noqa: F811
    sites.add(GREENHOUSE_LIST, greenhouse_board(*(
        greenhouse_item(n, f"Job {n}", first_published=None) for n in range(1, 101))))
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    click(page, "Show 25 more")
    set_filter(page, "text_area", EXCLUDES, "job 1")
    assert "99 open postings" in shown(page, "markdown")
    assert titles(page)[0] == "**Job 2**" and len(titles(page)) == 25


def test_a_filter_that_could_not_be_saved_says_so_and_stays(backend, sites, monkeypatch):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    send = requests.Session.request

    def flaky(self, method, url, **options):
        if method.upper() == "PATCH":
            raise requests.ConnectionError("lost")
        return send(self, method, url, **options)
    monkeypatch.setattr(requests.Session, "request", flaky)
    set_filter(page, "text_area", INCLUDES, "cook")
    assert "Not saved: lost" in shown(page, "error")
    assert widget(find_tab(page), "text_area", INCLUDES).value == "cook"
    assert titles(page) == ["**Data Analyst**"]
    set_filter(page, "text_area", INCLUDES, "")  # what is saved, so there is nothing to lose
    assert "Not saved" not in shown(page, "error")
    set_filter(page, "text_area", INCLUDES, "cook")
    assert "Not saved" in shown(page, "error")
    monkeypatch.setattr(requests.Session, "request", send)
    set_filter(page, "text_area", INCLUDES, "pilot")
    assert "Not saved" not in shown(page, "error")
    assert titles(page) == []


def test_the_tab_opens_without_a_backend(monkeypatch):
    def refuse(*args, **kwargs):
        raise requests.ConnectionError("refused")
    monkeypatch.setattr(requests.Session, "request", refuse)
    assert "Start the backend" in shown(open_page(), "info")


# --- Deciding ---------------------------------------------------------------------------------

def not_interested(page):
    """The postings under "Not interested", from the top."""
    boxes = [e for e in find_tab(page).expander if e.label == "Not interested"]
    return [m.value.replace("\\", "") for box in boxes for m in box.markdown]


def test_a_posting_is_hidden_and_brought_back(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD)
    page = open_page()
    assert titles(page) == ["**Data Analyst**", "**Cook**"] and not_interested(page) == []
    click(page, "Not interested")
    assert titles(page) == ["**Cook**"] and not_interested(page) == ["Data Analyst"]
    assert "1 open posting to decide on" in shown(page, "markdown")
    click(page, "Not interested")
    assert titles(page) == [] and not_interested(page) == ["Cook", "Data Analyst"]
    click(page, CHECK)
    assert titles(page) == []
    click(page, "Undo")
    assert titles(page) == ["**Cook**"] and not_interested(page) == ["Data Analyst"]
    click(page, "Undo")
    assert len(titles(page)) == 2 and not_interested(page) == []


def test_a_closed_posting_that_was_hidden_says_so(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    click(page, "Not interested")
    assert "closed" not in shown(page, "caption")
    sites.add(GREENHOUSE_LIST, greenhouse_board())
    click(page, CHECK)
    assert "2026-03-02 · closed" in shown(page, "caption")


def test_hidden_postings_are_shown_in_parts(backend, sites):  # noqa: F811
    sites.add(GREENHOUSE_LIST, greenhouse_board(*(
        greenhouse_item(n, f"Job {n}") for n in range(1, 41))))
    watch(backend, GREENHOUSE_BOARD)
    for posting in backend.get("/found-postings").json()[:30]:
        backend.put(f"/found-postings/{posting['id']}/not-interested")
    page = open_page()
    assert len(titles(page)) == 10 and len(not_interested(page)) == 25
    click(page, "Show 5 more")
    assert len(not_interested(page)) == 30


def test_a_decision_that_is_not_stored_is_reported(backend, sites, monkeypatch):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    page = open_page()
    send = requests.Session.request

    def flaky(self, method, url, **options):
        if method == "PUT":
            raise requests.ConnectionError("lost")
        return send(self, method, url, **options)
    monkeypatch.setattr(requests.Session, "request", flaky)
    click(page, "Not interested")
    assert "Not marked: lost" in shown(page, "error")
    assert titles(page) == ["**Data Analyst**"]


def test_a_posting_to_review_fills_the_job_form(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    sites.add(GREENHOUSE_API, greenhouse())
    page = open_page()
    widget(tab(page, "Job description"), "selectbox", "Kind of role").set_value("technical").run()
    sites.requests.clear()
    click(page, "Review and save")
    assert [r.url for r in sites.requests] == [GREENHOUSE_API]
    assert "“Job description” tab" in shown(page, "success")
    assert filled_in(page) == {
        "title": "Data Analyst", "company": "Example Harbour Ltd",
        "location": "Rotterdam, Netherlands", "link": GREENHOUSE_LINK,
        "description": "About the role\nYou will build reports & dashboards.\n- SQL\n- Python"}
    assert widget(tab(page, "Job description"), "selectbox", "Kind of role").value is None
    assert not tab(page, "Job description").warning
    assert backend.get("/jobs").json() == []
    assert titles(page) == ["**Data Analyst**"]

    widget(page, "button", "Save job description").click().run()
    assert len(backend.get("/jobs").json()) == 1
    assert titles(page) == []


def test_the_name_from_the_watchlist_is_used_where_the_site_gives_none(backend, sites):  # noqa: F811
    [company_id] = watch(backend, LEVER_BOARD)
    backend.patch(f"/watchlist/{company_id}", json={"name": "Harbour & Sons"})
    sites.add(f"https://api.lever.co/v0/postings/example-harbour/{uuid(1)}", lever())
    page = open_page()
    click(page, "Review and save")
    assert filled_in(page)["company"] == "Harbour & Sons"
    warnings = " ".join(w.value for w in tab(page, "Job description").warning)
    assert "one on your watchlist" in warnings and "guessed" not in warnings


@pytest.mark.parametrize("answer, message", [
    ({"status": 404}, "may have been removed"), ({"status": 503}, "could not be read")])
def test_a_posting_that_cannot_be_read_stays_listed_and_the_form_as_it_was(backend, sites, answer, message):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD)
    sites.add(GREENHOUSE_API, greenhouse())
    page = open_page()
    click(page, "Review and save")
    before = filled_in(page)
    sites.add(GREENHOUSE_API, **answer)
    click(page, "Review and save")
    assert message in shown(page, "error")
    assert not find_tab(page).success
    assert filled_in(page) == before and before["title"] == "Data Analyst"
    assert titles(page) == ["**Data Analyst**"]


def test_postings_that_the_filters_hide_can_be_decided_on_too(backend, sites):  # noqa: F811
    watch(backend, GREENHOUSE_BOARD, LEVER_BOARD)
    backend.patch("/posting-filters", json={"title_includes": ["cook"]})
    page = open_page()
    set_filter(page, "toggle", HIDDEN, True)
    click(page, "Not interested")
    assert titles(page) == ["**Cook**"] and not_interested(page) == ["Data Analyst"]
    assert "hidden by your filters" not in shown(page, "caption")
    assert "1 open posting to decide on" in shown(page, "markdown")


# --- Saved searches ---------------------------------------------------------------------------

SAVE = "Save search"


@pytest.fixture
def himalayas(sites):
    add_search(sites, [himalayas_item(), himalayas_item(2, "Cook")])
    return sites


def fill_search(page, words, country=None):
    widget(find_tab(page), "text_input", "Words of the job title").set_value(words)
    if country is not None:
        widget(find_tab(page), "text_input", "Country").set_value(country)
    click(page, SAVE)


def save_search(backend, words="data analyst", **changes):  # noqa: F811
    return backend.post("/searches", json={"words": words, "country": "Canada", **changes}).json()["id"]


def test_a_search_is_saved_and_its_postings_are_listed(backend, himalayas):  # noqa: F811
    page = open_page()
    said = shown(page, "caption")
    assert "Only the words, the country and whether jobs open worldwide count are sent" in said
    assert "never your resume" in said
    fill_search(page, "data analyst", "Canada")
    assert ("Saved and ran the search “data analyst” (Canada): 1 open posting to decide on, "
            "1 result left out because of the title.") in shown(page, "success")
    assert titles(page) == ["**Data Analyst**"]
    assert ("Example Harbour Ltd · Canada · Remote · 2026-03-02 · Himalayas · found by "
            "“data analyst” (Canada)") in shown(page, "caption")
    assert "1 result left out because of the title · last run 20" in shown(page, "caption")
    [link] = find_tab(page).link_button
    assert (link.label, link.url) == ("Open on Himalayas", himalayas_guid() + "?utm_source=api")
    # Ready for the next one, with the same country.
    assert widget(find_tab(page), "text_input", "Words of the job title").value == ""
    assert widget(find_tab(page), "text_input", "Country").value == "Canada"
    assert widget(find_tab(open_page()), "text_input", "Country").value == "Canada"
    page.run()  # the page asks no site by itself
    assert len(himalayas.requests) == 2


def test_a_search_that_is_refused_says_why_and_stays_in_the_form(backend, himalayas):  # noqa: F811
    page = open_page()
    fill_search(page, "data analyst", " ")
    assert "Not saved. Enter at least one word" in shown(page, "error")
    assert widget(find_tab(page), "text_input", "Words of the job title").value == "data analyst"
    assert himalayas.requests == []


def test_one_button_checks_companies_and_searches_also_when_one_fails(backend, himalayas, monkeypatch):  # noqa: F811
    himalayas.add(GREENHOUSE_LIST, greenhouse_board(greenhouse_item(title="Deckhand")))
    watch(backend, GREENHOUSE_BOARD)
    add_search(himalayas, [himalayas_item(5, "Pilot")], words="pilot")
    save_search(backend), save_search(backend, "pilot")
    backend.patch(f"/searches/{save_search(backend, 'paused')}", json={"paused": True})
    page = open_page()
    himalayas.add(search_page(), status=429)
    add_search(himalayas, [himalayas_item(5, "Pilot"), himalayas_item(6, "Pilots")], words="pilot")
    steps, progress = [], st.progress
    monkeypatch.setattr(st, "progress", lambda value, text=None: steps.append(text) or progress(value, text))
    click(page, CHECK)
    assert ("Checked 1 company and 2 searches: 1 new posting. 1 could not be checked."
            in shown(page, "success"))
    assert "The latest run of the search “data analyst” (Canada) failed: Himalayas has had too many requests" in shown(page, "warning")
    assert "Its postings are those of 20" in shown(page, "warning")
    assert titles(page) == ["**Pilots** :blue-badge[New]", "**Deckhand**", "**Data Analyst**", "**Pilot**"]
    assert steps and all("of 3" in step for step in steps)


def test_a_search_is_changed_paused_and_removed(backend, himalayas):  # noqa: F811
    search_id = save_search(backend)
    add_search(himalayas, [himalayas_item(7, "Pilot", locationRestrictions=["Australia", "Norway", "Peru"])],
               words="pilot", country="Norway")
    page = open_page()
    assert not widget(find_tab(page), "button", CHECK).disabled
    changed = backend.get("/searches").json()[0]["changed_at"]
    find_tab(page).text_input(key=f"search_{search_id}_words_{changed}").set_value("pilot")
    find_tab(page).text_input(key=f"search_{search_id}_country_{changed}").set_value("Norway")
    click(page, "Save and run")
    assert "Changed and ran the search “pilot” (Norway)" in shown(page, "success")
    assert titles(page) == ["**Pilot**"]
    assert "Ltd · Norway and 2 more · Remote" in shown(page, "caption")
    assert widget(find_tab(page), "text_input", "Country").value == "Norway"
    click(page, "Not interested")
    assert titles(page) == [] and not_interested(page) == ["Pilot"]

    click(page, "Pause")
    assert "Himalayas · paused" in shown(page, "caption")
    assert widget(find_tab(page), "button", CHECK).disabled
    click(page, "Resume")
    assert not widget(find_tab(page), "button", CHECK).disabled

    click(page, "Remove search")
    assert "decisions and saved jobs stay" in shown(page, "warning")
    click(page, "Keep search")
    assert "saved jobs stay" not in shown(page, "warning")
    click(page, "Remove search")
    click(page, "Remove this search")
    assert backend.get("/searches").json() == []
    assert not_interested(page) == ["Pilot"]
    assert "2026-03-02 · Himalayas · no longer in your searches" in shown(page, "caption")


def test_postings_of_searches_are_open_worldwide_or_without_a_link(backend, himalayas):  # noqa: F811
    add_search(himalayas, [himalayas_item(locationRestrictions=[], applicationLink="http://example.com")])
    save_search(backend)
    page = open_page()
    assert "Ltd · Worldwide · Remote" in shown(page, "caption")
    assert not find_tab(page).link_button
    assert "does not apply to postings found by a search" in shown(page, "caption")


def test_saving_a_search_unchanged_runs_it(backend, himalayas):  # noqa: F811
    himalayas.add(search_page(), status=429)
    save_search(backend)
    page = open_page()
    assert "too many requests" in shown(page, "warning")
    add_search(himalayas, [himalayas_item()])
    click(page, "Save and run")
    assert "Ran the search “data analyst” (Canada): 1 open posting to decide on." in shown(page, "success")
    assert titles(page) == ["**Data Analyst**"] and not find_tab(page).warning


def test_a_posting_of_a_search_without_a_company_says_so(backend, himalayas):  # noqa: F811
    add_search(himalayas, [himalayas_item(companyName=None)])
    save_search(backend)
    page = open_page()
    assert "company not given · Canada · Remote" in shown(page, "caption")
    himalayas.add(himalayas_address(), himalayas_job(companyName=None))
    click(page, "Review and save")
    assert filled_in(page)["company"] == "Example Harbour"
    click(page, "Not interested")
    assert "company not given · Canada · Remote" in shown(page, "caption")


def test_text_from_himalayas_is_never_shown_as_markdown(backend, himalayas):  # noqa: F811
    trap = "analyst ![x](https://tracker.example/x.png) <b>:red[y]</b>"
    add_search(himalayas, [himalayas_item(title=trap, companyName=trap, locationRestrictions=[trap])],
               words="analyst")
    save_search(backend, "analyst")
    page = open_page()
    messages = [m.value for kind in ("markdown", "caption") for m in getattr(find_tab(page), kind)]
    assert sum("tracker" in m for m in messages) >= 2
    assert not any("![x](" in m or "<b>" in m or ":red[" in m for m in messages)


def test_a_posting_of_a_search_to_review_fills_the_job_form(backend, himalayas):  # noqa: F811
    save_search(backend)
    himalayas.add(himalayas_address(), himalayas_job(
        locationRestrictions=[f"Country {n}" for n in range(100, 150)]))
    page = open_page()
    widget(tab(page, "Job description"), "selectbox", "Kind of role").set_value("technical").run()
    himalayas.requests.clear()
    click(page, "Review and save")
    assert [r.url for r in himalayas.requests] == [himalayas_address()]
    assert "“Job description” tab" in shown(page, "success")
    form = filled_in(page)
    assert form.pop("location").startswith("Country 100, Country 101")
    assert form == {
        "title": "Data Analyst", "company": "Example Harbour Ltd",
        "link": himalayas_guid() + "?utm_source=api",
        "description": "Example Harbour runs ferries.\n\nThe role\nYou will build reports & "
                       "dashboards.\n- SQL\n- Python"}
    assert widget(tab(page, "Job description"), "selectbox", "Kind of role").value is None
    [warning] = tab(page, "Job description").warning
    assert "has been shortened" in warning.value
    assert backend.get("/jobs").json() == []
    assert titles(page) == ["**Data Analyst**"]

    widget(page, "button", "Save job description").click().run()
    assert [job["link"] for job in backend.get("/jobs").json()] == [himalayas_guid() + "?utm_source=api"]
    assert titles(page) == []


@pytest.mark.parametrize("status, message, left", [
    (410, "Data Analyst: This posting has closed", []), (404, "Data Analyst: This posting has closed", []),
    (429, "too many requests", ["**Data Analyst**"])])
def test_only_a_closed_posting_of_a_search_leaves_the_list(backend, himalayas, status, message, left):  # noqa: F811
    save_search(backend)
    himalayas.add(himalayas_address(), himalayas_job())
    page = open_page()
    click(page, "Review and save")
    before = filled_in(page)
    himalayas.add(himalayas_address(), status=status)
    click(page, "Review and save")
    assert message in shown(page, "error")
    assert not find_tab(page).success
    assert titles(page) == left
    assert f"{len(left)} open posting" in shown(page, "markdown")
    assert [message in t.value for t in page.toast] == ([] if left else [True])
    assert filled_in(page) == before and before["title"] == "Data Analyst"
