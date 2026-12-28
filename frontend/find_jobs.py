"""The Find jobs tab: the watchlist, the button that checks its boards, and the postings found.

The backend reads one board per request, so that the page can show progress and what was read is
kept if the check is interrupted.
"""
import hashlib
from datetime import datetime
import requests
import streamlit as st
from api_client import API, reason
from job_import import as_text, fill_in

TIMEOUT = 135  # a little longer than the backend gives a board
PART = 25  # how many postings are added to a list at a time
# In the session state: messages for the next page run, as (kind, text); how many postings are
# shown, and how many of those marked "Not interested"; and the company the user is asked about
# before it is removed.
NOTICES, SHOWN, REMOVING = "find_jobs_notices", "find_jobs_shown", "find_jobs_removing"
REFUSED_SHOWN = "find_jobs_refused_shown"
LINK = "watch_link"
# Whether the postings that the filters hide are shown, and why a filter was not saved.
HIDDEN, FILTER_PROBLEMS = "find_jobs_hidden", "find_jobs_filter_problems"


def show_tab():
    st.subheader("Find jobs")
    st.caption("Add the companies you like. The app reads their job boards when you add a company "
               "or press the button, and one posting when you review it, never by itself. It sends "
               "nothing about you.")
    show_add_form()
    try:
        companies = load("/watchlist")
        pressed = st.button("Check for new postings", type="primary", disabled=not companies)
        # One place for all messages, so that the list of companies below keeps its position.
        # Streamlit would close it otherwise, and hide the question before one is removed.
        messages = st.container()
        if pressed:
            with messages:
                check_all(companies)
            companies = load("/watchlist")
        postings, refused = load("/found-postings"), load("/not-interested")
        filters = load("/posting-filters")
    except requests.RequestException:
        st.info("Start the backend to load your watchlist.")
        return
    with messages:
        for kind, text in st.session_state.pop(NOTICES, []):
            getattr(st, kind)(text)
        show_failures(companies)
    if not companies:
        st.info("No companies yet. Paste the link of a job board above.")
        return
    show_companies(companies)
    show_filters(filters)
    with st.container():  # one place for the list, so that what is below stays open too
        show_postings(postings)
    show_refused(refused)


def load(path):
    response = requests.get(f"{API}{path}", timeout=20)
    response.raise_for_status()
    return response.json()


def ask(method, path, **options):
    """The backend's answer, or None and why there is none."""
    try:
        response = requests.request(method, f"{API}{path}", **{"timeout": 20, **options})
    except requests.RequestException as exc:
        return None, str(exc)
    return (response, None) if response.ok else (None, reason(response))


def notice(kind, text):
    st.session_state.setdefault(NOTICES, []).append((kind, text))


def count(number, word):
    return f"{number} {word if number == 1 else word + 's'}"


def to_decide(number):
    return f"{count(number, 'open posting')} to decide on"


def local_time(moment):
    """A time from the backend, which gives them in UTC."""
    return datetime.fromisoformat(moment).astimezone()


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


def check_all(companies):
    """Check one company after the other. A failure is kept with its company."""
    bar = st.progress(0.0, f"Checking 1 of {len(companies)}...")
    new = failed = 0
    for number, company in enumerate(companies):
        bar.progress(number / len(companies),
                     f"Checking {number + 1} of {len(companies)}: {as_text(company['name'])}")
        answer, problem = ask("POST", f"/watchlist/{company['id']}/check", timeout=TIMEOUT)
        if problem:
            notice("error", f"{as_text(company['name'])}: {as_text(problem)}")
        if problem or answer.json()["problem"]:
            failed += 1
        else:
            new += answer.json()["new_postings"]
    bar.empty()
    st.session_state[SHOWN] = PART
    st.session_state[HIDDEN] = False
    companies_text = "1 company" if len(companies) == 1 else f"{len(companies)} companies"
    notice("success", f"Checked {companies_text}: {count(new, 'new posting')}."
           + (f" {failed} could not be checked." if failed else ""))


def show_failures(companies):
    for company in companies:
        if company["problem"]:
            st.warning(f"The latest check of {as_text(company['name'])} failed: "
                       f"{as_text(company['problem'])} Its postings are those of "
                       f"{local_time(company['last_read']):%Y-%m-%d %H:%M}.")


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
            f"last read {local_time(company['last_read']):%Y-%m-%d %H:%M}",
            *(["the latest check failed"] if company["problem"] else [])]))
        # The saved name is part of the key, so a name saved elsewhere replaces the one shown.
        key = f"company_name_{company_id}_{company['name']}"
        name = st.text_input("Company name", company["name"], key=key, max_chars=160)
        left, right = st.columns(2)
        if left.button("Save name", key=f"save_name_{company_id}"):
            change(f"/watchlist/{company_id}", "Not saved", "PATCH", json={"name": name})
        if right.button("Remove company", key=f"remove_{company_id}"):
            st.session_state[REMOVING] = company_id
        if st.session_state.get(REMOVING) == company_id:
            st.warning(f"Stop watching {as_text(company['name'])}? Its postings and your “Not "
                       "interested” decisions are deleted. Saved jobs stay.")
            left, right = st.columns(2)
            if left.button("Remove this company", type="primary", key=f"remove_now_{company_id}"):
                st.session_state.pop(REMOVING)
                change(f"/watchlist/{company_id}", "Not removed", "DELETE")
            if right.button("Keep company", key=f"keep_{company_id}"):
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


# --- Filters ----------------------------------------------------------------------------------

def show_filters(filters):
    with st.expander("Filters"):
        st.caption("Write one word or phrase per line. Only whole words count, in upper or lower "
                   "case: “intern” does not find “Internal”, and “engineer” does not find "
                   "“Engineering”. An empty filter hides nothing. The filters stay in the app and "
                   "are not sent to any site.")
        for column, name, label, help_text in zip(
                st.columns(3), ("title_includes", "title_excludes", "places"),
                ("Title includes", "Title excludes", "Places"),
                ("Shows only postings with at least one of these in the title.",
                 "Hides postings with any of these in the title.",
                 "Shows only postings with at least one of these in one of their places. Postings "
                 "without a place are always shown.")):
            with column:
                filter_field(filters, name, st.text_area, label, value="\n".join(filters[name]),
                             max_chars=2000, height=120, help=help_text)
        filter_field(filters, "remote_counts", st.checkbox, "Remote also counts",
                     value=filters["remote_counts"],
                     help="Remote postings pass the filter on places too, whatever their country.")


def filter_field(filters, name, widget, label, **options):
    """One filter, saved as soon as it is changed."""
    # As in the Applications tab: a value saved elsewhere replaces the one shown, and one that
    # could not be saved stays in the field.
    saved = hashlib.sha256(str(filters[name]).encode()).hexdigest()[:12]
    key = f"filter_{name}_{saved}"
    widget(label, key=key, on_change=save_filter, args=(name, key), **options)
    if problem := st.session_state.get(FILTER_PROBLEMS, {}).get(key):
        st.error(f"Not saved: {as_text(problem)}")


def save_filter(name, key):
    value = st.session_state[key]
    _, problem = ask("PATCH", "/posting-filters",
                     json={name: value.split("\n") if isinstance(value, str) else value})
    problems = st.session_state.setdefault(FILTER_PROBLEMS, {})
    problems.pop(key, None)
    if problem:
        problems[key] = problem
    show_first_part()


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
    with st.container(border=True):
        st.markdown(f"**{as_text(posting['title'])}**"
                    + (" :blue-badge[New]" if posting["new"] else ""))
        st.caption(details(posting))
        with st.container(horizontal=True):
            review = st.button("Review and save", key=f"review_{posting['id']}")
            refuse = st.button("Not interested", key=f"refuse_{posting['id']}")
            st.link_button("Open posting", posting["link"], icon=":material/open_in_new:")
        # Messages come here, next to the button: the top of a long list may be out of sight.
        if review and fill_in(posting["link"], posting["company"]):
            st.success("Filled in the form in the “5. Job description” tab. Review and save it "
                       "there. Nothing is saved yet.")
        if refuse:
            change(f"/found-postings/{posting['id']}/not-interested", "Not marked", "PUT")


def details(posting):
    return " · ".join([
        as_text(posting["company"]),
        as_text("; ".join(posting["places"])) or "place not given",
        *(["Remote"] if posting["remote"] else []),
        *([f"{local_time(posting['date']):%Y-%m-%d}"] if posting["date"] else [])])


def show_refused(postings):
    if not postings:
        return
    with st.expander("Not interested"):  # a number in the label would close it at each change
        st.caption(f"{count(len(postings), 'posting')} you marked, the latest first. They stay "
                   "hidden until you undo it.")
        show_in_parts(postings, REFUSED_SHOWN, show_refused_posting)


def show_refused_posting(posting):
    text, button = st.columns([4, 1], vertical_alignment="center")
    with text:
        st.markdown(as_text(posting["title"]))
        st.caption(details(posting) + ("" if posting["open"] else " · closed"))
    if button.button("Undo", key=f"undo_{posting['id']}", width="stretch"):
        change(f"/found-postings/{posting['id']}/not-interested", "Not undone", "DELETE")
