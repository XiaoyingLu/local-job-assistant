"""Import of a posting from its link, above the form for a new job, which it fills in."""
import re
import requests
import streamlit as st
from api_client import API, reason

# What the form for a new job holds at first, by the key of its widget.
EMPTY_FORM = {
    "new_job_title": "Applied AI Engineer",
    "new_job_company": "",
    "new_job_location": "",
    "new_job_link": "",
    "new_job_kind": None,
    "new_job_description": "",
}
FILLED_IN = ("title", "company", "location", "link", "description")
TIMEOUT = 45  # a little longer than the backend gives the site


def as_text(value):
    """Text from outside, so that Markdown shows it as it is: no images, links or formatting."""
    # Only ASCII signs: a backslash before any other, such as "•", would be shown.
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", " ".join(value.split()))


def clear_form():
    """Empty the form and forget the import. For a callback, or for the next run: a widget
    already on the page cannot be changed."""
    st.session_state.update(EMPTY_FORM)
    st.session_state["import_link"] = ""
    st.session_state.pop("import_notice", None)


def clear_form_on_next_run():
    st.session_state["clear_job_form"] = True


def show(jobs):
    """Call before the form for a new job is drawn."""
    if st.session_state.pop("clear_job_form", False):
        clear_form()
    for key, value in EMPTY_FORM.items():
        st.session_state.setdefault(key, value)
    with st.form("import_form", enter_to_submit=False):
        link = st.text_input("Link to import", key="import_link", max_chars=2000,
                             placeholder="https://",
                             help="A link to one posting on Greenhouse, Lever, Ashby or "
                                  "Teamtailor. For any other site, paste the text below.")
        pressed = st.form_submit_button("Import posting")
        st.caption("Asks the job site for this posting when you press the button. Nothing about "
                   "you is sent.")
    if pressed:
        fill_in(link)
    if notice := st.session_state.get("import_notice"):
        show_notice(notice, jobs)


def show_refusal(response):
    """Why the job in the form was not saved, naming the field."""
    try:
        name = str(response.json()["detail"][0]["loc"][-1]).replace("_", " ").capitalize() + ": "
    except (ValueError, KeyError, IndexError, TypeError):
        name = ""
    st.error(f"Not saved. {name}{reason(response)}")


class PostingClosed(Exception):
    """The posting to review is no longer open, in words for the user."""


def fill_in(link, known_company=""):
    """Read the posting of a link into the form; see fill_from. The company name the user knows
    is used if the site gives none."""
    return fill_from("/jobs/import", known_company, json={"link": link})


def fill_from(path, known_company="", **options):
    """Fill in the form with what the backend reads at this path; call before the form is drawn.
    Returns whether it worked. Raises PostingClosed."""
    try:
        with st.spinner("Reading the posting..."):
            response = requests.post(f"{API}{path}", timeout=TIMEOUT, **options)
    except requests.RequestException as exc:
        st.error(str(exc))
        return False
    if response.status_code == 410:
        raise PostingClosed(reason(response))
    if not response.ok:
        st.error(reason(response))
        return False
    posting = response.json()
    known_company = known_company if posting["check_company"] else ""
    if known_company:
        posting["company"] = known_company
    for name in FILLED_IN:
        st.session_state[f"new_job_{name}"] = posting[name]
    st.session_state["new_job_kind"] = None  # one chosen for an earlier posting
    st.session_state["import_notice"] = {
        "known_company": bool(known_company),
        **{name: posting[name] for name in ("check_company", "location_shortened", "saved_job")}}
    return True


def show_notice(notice, jobs):
    st.info("The posting is filled in below but not saved yet. Review it, then save.")
    if notice["check_company"]:
        source = ("the one on your watchlist is used" if notice["known_company"]
                  else "it was guessed from the link")
        st.warning(f"Check the company name: the site does not give it, so {source}. Your "
                   "letter's opening uses it.")
    if notice["location_shortened"]:
        st.warning("The location was too long and has been shortened.")
    saved = notice["saved_job"]
    if saved and saved["id"] in [job["id"] for job in jobs or []]:
        name = " at ".join(as_text(saved[key]) for key in ("title", "company") if saved[key])
        st.warning(f"You already saved this posting as job #{saved['id']} ({name}). Open that job, "
                   "or save this one anyway with the button below the form.")
        st.button(f"Open job #{saved['id']}", on_click=open_job, args=(saved["id"],))


def open_job(job_id):
    """Select the saved job for all tabs and drop what was imported."""
    clear_form()
    st.session_state["job_id"] = job_id
