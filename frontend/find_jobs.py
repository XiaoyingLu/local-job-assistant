"""The Find jobs tab: the watchlist, the saved searches, the button that checks them, and the
postings found.

The backend reads one board or runs one search per request, so that the page can show progress
and what was read is kept if the check is interrupted.
"""
from datetime import datetime
import requests
import streamlit as st
import autosave
from api_client import API, ask
from job_import import PostingClosed, as_text, fill_from, fill_in

TIMEOUT = 135  # a little longer than the backend gives a board or a search
PART = 25  # how many postings are added to a list at a time
# In the session state: messages for the next page run, as (kind, text); how many postings are
# shown, and how many of those marked "Not interested"; and the company or search the user is
# asked about before it is removed, by its path in the backend.
NOTICES, SHOWN, REMOVING = "find_jobs_notices", "find_jobs_shown", "find_jobs_removing"
NOT_INTERESTED_SHOWN = "find_jobs_not_interested_shown"
LINK = "watch_link"
# The fields of a new search.
WORDS, COUNTRY = "search_words", "search_country"
WORLDWIDE, ALL_TITLES = "search_worldwide", "search_all_titles"
# What the backend calls the fields of a saved search.
SEARCH_FIELDS = ("words", "country", "worldwide", "all_titles")
HIMALAYAS = "Himalayas"  # the source of the postings found by a search
HIDDEN = "find_jobs_hidden"  # whether the postings that the filters hide are shown


def show_tab():
    st.subheader("Find jobs")
    st.caption("Add the companies you like, and searches for remote jobs at any company. The app "
               "reads the companies' job boards when you add a company or press the button, and one "
               "posting when you review it. It runs a search when you save or change it or press "
               "the button. It does nothing of this by itself.")
    show_add_form()
    try:
        companies, searches = load("/watchlist"), load("/searches")
        show_search_form(searches)
        active = [search for search in searches if not search["paused"]]
        pressed = st.button("Check for new postings", type="primary",
                            disabled=not companies and not active)
        # One place for all messages, so that the list of companies below keeps its position.
        # Streamlit would close it otherwise, and hide the question before one is removed.
        messages = st.container()
        if pressed:
            with messages:
                check_all(companies, active)
            companies, searches = load("/watchlist"), load("/searches")
        postings, not_interested = load("/found-postings"), load("/not-interested")
        filters = load("/posting-filters")
    except requests.RequestException:
        st.info("Start the backend to load your watchlist and searches.")
        return
    with messages:
        for kind, text in st.session_state.pop(NOTICES, []):
            getattr(st, kind)(text)
        show_failures(companies, searches)
    if companies:
        show_companies(companies)
    if searches:
        show_searches(searches)
    if not companies and not searches and not not_interested:
        st.info("No companies yet and no searches. Paste the link of a job board or save a search "
                "above.")
        return
    show_filters(filters)
    with st.container():  # one place for the list, so that what is below stays open too
        show_postings(postings)
    show_not_interested(not_interested)


def load(path):
    response = requests.get(f"{API}{path}", timeout=20)
    response.raise_for_status()
    return response.json()


def notice(kind, text):
    st.session_state.setdefault(NOTICES, []).append((kind, text))


def count(number, word):
    return f"{number} {word if number == 1 else word + 's'}"


def search_name(search):
    return f"“{as_text(search['words'])}” ({as_text(search['country'])})"


def to_decide(number):
    return f"{count(number, 'open posting')} to decide on"


def local_time(moment, form="%Y-%m-%d %H:%M"):
    """A time from the backend, which gives them in UTC, or "" if it cannot be shown."""
    try:
        return datetime.fromisoformat(moment).astimezone().strftime(form)
    except (ValueError, OverflowError, OSError):
        return ""


# --- The watchlist ----------------------------------------------------------------------------

def show_add_form():
    if st.session_state.pop("clear_watch_link", False):
        st.session_state[LINK] = ""
    with st.form("watch_form", enter_to_submit=False):
        link = st.text_input("Link to a job board", key=LINK, max_chars=2000,
                             placeholder="https://",
                             help="The link of a company's board on Greenhouse, Lever or Ashby, or "
                                  "of any posting on it.")
        pressed = st.form_submit_button("Add company")
    messages = st.container()  # see show_tab
    if not pressed:
        return
    with messages, st.spinner("Reading the board..."):
        answer, problem = ask("POST", "/watchlist", json={"link": link}, timeout=TIMEOUT)
    if problem:
        messages.error(f"Not added. {as_text(problem)}")
        return
    company = answer.json()
    notice("success", f"Added {as_text(company['name'])}: "
                      f"{to_decide(company['open_postings'])}.")
    if company["name_guessed"]:
        notice("warning", "Check the name: the site does not give it, so it was guessed from the "
                          "link. You can change it under “Watched companies”.")
    st.session_state["clear_watch_link"] = True
    st.rerun()  # the link is already on the page, so it is cleared on the next run


def check_all(companies, searches):
    """Check one company after the other, then run the searches. A failure is kept with its
    company or search."""
    steps = [*((as_text(company["name"]), f"/watchlist/{company['id']}/check")
               for company in companies),
             *((search_name(search), f"/searches/{search['id']}/check") for search in searches)]
    bar = st.progress(0.0, f"Checking 1 of {len(steps)}...")
    new = failed = 0
    for number, (name, path) in enumerate(steps):
        bar.progress(number / len(steps), f"Checking {number + 1} of {len(steps)}: {name}")
        answer, problem = ask("POST", path, timeout=TIMEOUT)
        if problem:
            notice("error", f"{name}: {as_text(problem)}")
        if problem or answer.json()["problem"]:
            failed += 1
        else:
            new += answer.json()["new_postings"]
    bar.empty()
    st.session_state[SHOWN] = PART
    st.session_state[HIDDEN] = False
    companies_text = "1 company" if len(companies) == 1 else f"{len(companies)} companies"
    checked = " and ".join([
        *([companies_text] if companies else []),
        *(["1 search" if len(searches) == 1 else f"{len(searches)} searches"] if searches else [])])
    notice("success", f"Checked {checked}: {count(new, 'new posting')}."
           + (f" {failed} could not be checked." if failed else ""))


def show_failures(companies, searches):
    for company in companies:
        if company["problem"]:
            st.warning(f"The latest check of {as_text(company['name'])} failed: "
                       f"{as_text(company['problem'])} Its postings are those of "
                       f"{local_time(company['last_read'])}.")
    for search in searches:
        if search["problem"] and not search["paused"]:
            st.warning(f"The latest run of the search {search_name(search)} failed: "
                       f"{as_text(search['problem'])} "
                       + (f"Its postings are those of {local_time(search['last_read'])}."
                          if search["last_read"] else "It has no postings yet."))


def show_companies(companies):
    with st.expander(f"Watched companies ({len(companies)})"):
        for company in companies:
            show_company(company)


def show_company(company):
    company_id = company["id"]
    with st.container(border=True):
        st.caption(" · ".join([
            f"[{as_text(company['name'])}]({company['link']})", company["site"],
            to_decide(company["open_postings"]),
            f"last read {local_time(company['last_read'])}",
            *(["the latest check failed"] if company["problem"] else [])]))
        # The saved name is part of the key, so a name saved elsewhere replaces the one shown.
        key = f"company_name_{company_id}_{company['name']}"
        name = st.text_input("Company name", company["name"], key=key, max_chars=160)
        left, right = st.columns(2)
        if left.button("Save name", key=f"save_name_{company_id}"):
            change(f"/watchlist/{company_id}", "Not saved", "PATCH", json={"name": name})
        remove_button(right, f"/watchlist/{company_id}", "company", company_id,
                      f"Stop watching {as_text(company['name'])}? Its postings and your “Not "
                      "interested” decisions are deleted. Saved jobs stay.")


def remove_button(place, path, noun, key, question):
    """A button that asks before it removes the company or search at this path."""
    # In a callback, so that a company or search above this one no longer asks.
    place.button(f"Remove {noun}", key=f"remove_{key}",
                 on_click=st.session_state.update, args=({REMOVING: path},))
    if st.session_state.get(REMOVING) == path:
        st.warning(question)
        left, right = st.columns(2)
        if left.button(f"Remove this {noun}", type="primary", key=f"remove_now_{key}"):
            st.session_state.pop(REMOVING)
            change(path, "Not removed", "DELETE")
        if right.button(f"Keep {noun}", key=f"keep_{key}"):
            st.session_state.pop(REMOVING)
            st.rerun()


def change(path, failed, method, **options):
    """Change something in the backend and draw the page again, since what is above and below
    shows it too."""
    _, problem = ask(method, path, **options)
    if problem:
        st.error(f"{failed}: {as_text(problem)}")
    else:
        st.rerun()


# --- Saved searches ---------------------------------------------------------------------------

def search_fields(search, *keys):
    """Fields that hold this search at first, with these keys. Returns what they hold now."""
    for key, name in zip(keys, SEARCH_FIELDS):
        st.session_state.setdefault(key, search[name])
    words_column, country_column = st.columns(2)
    return {
        "words": words_column.text_input(
            "Words of the job title", key=keys[0], max_chars=200,
            help="Only postings with every one of these words in the title are listed, in any "
                 "order. Case and a final “s” do not count. Save other wordings of a job as "
                 "searches of their own."),
        "country": country_column.text_input(
            "Country", key=keys[1], max_chars=100,
            help="Where you live, by its English name, such as “Canada”."),
        "worldwide": st.checkbox("Also jobs open worldwide", key=keys[2]),
        "all_titles": st.checkbox(
            "Also list titles that do not have all the words", key=keys[3],
            help="These are often only loosely related.")}


def show_search_form(searches):
    # The country used last is suggested.
    latest = max(searches, key=lambda search: search["changed_at"], default={"country": ""})
    if st.session_state.pop("clear_search", False):
        st.session_state.update({WORDS: "", WORLDWIDE: True, ALL_TITLES: False})
        st.session_state["suggest_country"] = True
    if st.session_state.pop("suggest_country", False):
        st.session_state[COUNTRY] = latest["country"]
    with st.form("search_form", enter_to_submit=False):
        search = search_fields(
            {"words": "", "country": latest["country"], "worldwide": True, "all_titles": False},
            WORDS, COUNTRY, WORLDWIDE, ALL_TITLES)
        st.caption("Searches for remote jobs on [Himalayas](https://himalayas.app). Only the "
                   "words, the country and whether jobs open worldwide count are sent there: "
                   "never your resume, profile, saved jobs, filters or decisions.")
        pressed = st.form_submit_button("Save search")
    messages = st.container()  # see show_tab
    if not pressed:
        return
    with messages, st.spinner("Searching..."):
        answer, problem = ask("POST", "/searches", json=search, timeout=TIMEOUT)
    if problem:
        messages.error(f"Not saved. {as_text(problem)}")
        return
    notice_result("Saved", answer.json())
    st.session_state["clear_search"] = True
    st.rerun()


def notice_result(done, search):
    """Say what a search found that was just saved, changed or, if nothing was done to it, run
    again. Why it failed is shown anyway."""
    if not search["problem"] and not search["paused"]:
        done = f"{done} and ran" if done else "Ran"
        done += f" the search {search_name(search)}: {to_decide(search['open_postings'])}"
        if search["left_out"]:
            done += f", {left_out(search)}"
    elif done:
        done += f" the search {search_name(search)}"
    else:
        return
    notice("success", done + ".")


def left_out(search):
    return f"{count(search['left_out'], 'result')} left out because of the title"


def show_searches(searches):
    with st.expander(f"Saved searches ({len(searches)})"):
        for search in searches:
            show_search(search)


def show_search(search):
    path, key = f"/searches/{search['id']}", f"search_{search['id']}"
    with st.container(border=True):
        st.caption(" · ".join([
            search_name(search), "Himalayas",
            *(["paused"] if search["paused"] else [to_decide(search["open_postings"])]),
            *([left_out(search)] if search["left_out"] else []),
            f"last run {local_time(search['last_read'])}" if search["last_read"] else "not run yet",
            *(["the latest run failed"] if search["problem"] else [])]))
        # The time of the last change is part of the keys, so that values saved elsewhere
        # replace those shown.
        fields = search_fields(search, *(
            f"{key}_{name}_{search['changed_at']}" for name in SEARCH_FIELDS))
        left, middle, right = st.columns(3)
        if left.button("Save and run" if not search["paused"] else "Save changes",
                       key=f"save_{key}"):
            with st.spinner("Searching..."):
                answer, problem = ask("PATCH", path, json=fields, timeout=TIMEOUT)
            if problem:
                st.error(f"Not saved: {as_text(problem)}")
            else:
                if answer.json()["changed_at"] != search["changed_at"]:
                    notice_result("Changed", answer.json())
                    st.session_state["suggest_country"] = True
                else:
                    notice_result("", answer.json())
                st.session_state[SHOWN] = PART
                st.rerun()
        if middle.button("Resume" if search["paused"] else "Pause", key=f"pause_{key}"):
            change(path, "Not changed", "PATCH", json={"paused": not search["paused"]})
        remove_button(right, path, "search", key,
                      f"Remove the search {search_name(search)}? The postings that only it found "
                      "leave the list. Your “Not interested” decisions and saved jobs stay.")


# --- Filters ----------------------------------------------------------------------------------

def show_filters(filters):
    with st.expander("Filters"):
        st.caption("Write one word or phrase per line. Only whole words count, in upper or lower "
                   "case: “intern” does not find “Internal”, and “engineer” does not find "
                   "“Engineering”. An empty filter hides nothing. The filters stay in the app and "
                   "are not sent to any site. The filter on places does not apply to postings "
                   "found by a search, which has a country of its own.")
        for column, name, label, help_text in zip(
                st.columns(3), ("title_includes", "title_excludes", "places"),
                ("Title includes", "Title excludes", "Places"),
                ("Shows only postings with at least one of these in the title.",
                 "Hides postings with any of these in the title.",
                 "Shows only postings with at least one of these in one of their places. Postings "
                 "without a place are always shown.")):
            with column:
                filter_field(filters, name, st.text_area, label, value="\n".join(filters[name]),
                             to_send=words, max_chars=2000, height=120, help=help_text)
        filter_field(filters, "remote_counts", st.checkbox, "Remote also counts",
                     value=filters["remote_counts"],
                     help="Remote postings pass the filter on places too, whatever their country.")


def filter_field(filters, name, widget, label, **options):
    autosave.field("/posting-filters", name, filters[name], widget, label,
                   on_change=show_first_part, **options)


def words(text):
    """The words and phrases of a filter, one per line."""
    return [line for line in text.split("\n") if line.strip()]


def show_first_part():
    st.session_state[SHOWN] = PART


# --- Found postings ---------------------------------------------------------------------------

def show_postings(postings):
    """The postings that pass the filters or, if the user asks, those that do not."""
    hidden = [posting for posting in postings if posting["hidden"]]
    postings = [posting for posting in postings if not posting["hidden"]]
    heading = st.empty()
    if hidden:
        new = sum(posting["new"] for posting in hidden)
        st.caption(f"{count(len(hidden), 'posting')} {'is' if len(hidden) == 1 else 'are'} "
                   "hidden by your filters" + (f", {new} of them new." if new else "."))
        if st.toggle("Show the hidden postings instead", key=HIDDEN, on_change=show_first_part):
            heading.markdown(f"#### {count(len(hidden), 'hidden posting')}")
            show_list(hidden)
            return
    heading.markdown(f"#### {to_decide(len(postings))}")
    show_list(postings)


def show_list(postings):
    if not postings:
        return
    st.caption("New ones first, then by date. The order says nothing about how well a posting "
               "suits you.")
    show_in_parts(postings, SHOWN, show_posting)


def show_in_parts(postings, key, show):
    """The first postings, and a button for more. The key is where their number is kept."""
    shown = st.session_state.get(key, PART)
    for posting in postings[:shown]:
        show(posting)
    left = len(postings) - shown
    if left > 0:
        st.button(f"Show {min(left, PART)} more", key=f"{key}_more",
                  on_click=show_more, args=(key, shown))


def show_more(key, shown):
    st.session_state[key] = shown + PART


def show_posting(posting):
    searched = posting["source"] == HIMALAYAS
    with st.container(border=True):
        st.markdown(f"**{as_text(posting['title'])}**"
                    + (" :blue-badge[New]" if posting["new"] else ""))
        st.caption(details(posting))
        with st.container(horizontal=True):
            review = st.button("Review and save", key=f"review_{posting['id']}")
            not_interested = st.button("Not interested", key=f"not_interested_{posting['id']}")
            if posting["link"]:
                st.link_button("Open on Himalayas" if searched else "Open posting",
                               posting["link"], icon=":material/open_in_new:")
        # Messages come here, next to the button: the top of a long list may be out of sight.
        if review and read_into_form(posting):
            st.success("Filled in the form in the “Job description” tab. Review and save it "
                       "there. Nothing is saved yet.")
        if not_interested:
            change(f"/found-postings/{posting['id']}/not-interested", "Not marked", "PUT")


def read_into_form(posting):
    """Fill in the job form with this posting. Returns whether it worked."""
    if posting["source"] != HIMALAYAS:
        return fill_in(posting["link"], posting["company"])
    try:
        return fill_from(f"/found-postings/{posting['id']}/review")
    except PostingClosed as exc:
        # It is no longer in the list, so there is no place next to it for the message. The top
        # of the page may be out of sight, so it is also shown over the page.
        text = f"{as_text(posting['title'])}: {as_text(str(exc))}"
        notice("error", text)
        notice("toast", text)
        st.rerun()


def details(posting):
    date = posting["date"] and local_time(posting["date"], "%Y-%m-%d")
    searched = posting["source"] == HIMALAYAS
    return " · ".join([
        as_text(posting["company"]) or "company not given",
        as_text(open_to(posting) if searched else "; ".join(posting["places"]))
        or "place not given",
        *(["Remote"] if posting["remote"] else []),
        *([date] if date else []),
        *([posting["source"]] if searched else []),
        *(["found by " + ", ".join(map(search_name, posting["searches"]))]
          if searched and posting["searches"] else [])])


def open_to(posting):
    """Where applicants may live, with the country the user searched for first."""
    countries = posting["countries"]
    if not countries:
        return "Worldwide"
    asked = {search["country"].casefold() for search in posting["searches"]}
    first = next((name for name in countries if name.casefold() in asked), countries[0])
    return first + (f" and {len(countries) - 1} more" if len(countries) > 1 else "")


def show_not_interested(postings):
    if not postings:
        return
    with st.expander("Not interested"):  # a number in the label would close it at each change
        st.caption(f"{count(len(postings), 'posting')} you marked, the latest first. They stay "
                   "hidden until you undo it.")
        show_in_parts(postings, NOT_INTERESTED_SHOWN, show_not_interested_posting)


def show_not_interested_posting(posting):
    text, button = st.columns([4, 1], vertical_alignment="center")
    with text:
        st.markdown(as_text(posting["title"]))
        note = ("closed" if not posting["open"]
                else "no longer in your searches"
                if posting["source"] == HIMALAYAS and not posting["searches"] else "")
        st.caption(details(posting) + (f" · {note}" if note else ""))
    if button.button("Undo", key=f"undo_{posting['id']}", width="stretch"):
        change(f"/found-postings/{posting['id']}/not-interested", "Not undone", "DELETE")
