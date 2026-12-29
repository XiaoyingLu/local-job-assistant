"""Filling in the form for a new job: from the link of a posting, above the form, or from the
text pasted into it."""
import os
import re
import requests
import streamlit as st
from api_client import API, ask, reason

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
MODEL_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "600")) + 30  # likewise for Ollama
READ_FROM_TEXT = {"title": "job title", "company": "company", "location": "location"}
# In the session: what the app itself put into fields that the user may have changed since, by
# field. Such a field may be filled in again; one that the user changed may not.
PROPOSED = "proposed_fields"


def as_text(value):
    """Text from outside, so that Markdown shows it as it is: no images, links or formatting."""
    # Only ASCII signs: a backslash before any other, such as "•", would be shown.
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", " ".join(value.split()))


def clear_form():
    """Empty the form and forget the import. For a callback, or for the next run: a widget
    already on the page cannot be changed."""
    st.session_state.update(EMPTY_FORM)
    st.session_state["import_link"] = ""
    for name in ("import_notice", "text_notice", PROPOSED):
        st.session_state.pop(name, None)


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
    if st.session_state.pop("read_pasted_text", False):
        fill_from_text()
    if notice := st.session_state.get("import_notice"):
        show_notice(notice, jobs)


def read_text_on_next_run():
    """Fill in the form from the text in it. The fields already on the page cannot be changed."""
    st.session_state["read_pasted_text"] = True


def fill_from_text():
    """Fill in what the pasted text gives. Call before the form is drawn."""
    st.session_state.pop("text_notice", None)
    with st.spinner("Reading the text with your local Ollama model..."):
        answer, problem = ask("POST", "/jobs/read-text", timeout=MODEL_TIMEOUT,
                              json={"text": st.session_state["new_job_description"]})
    if problem:
        st.session_state["text_notice"] = {"problem": problem}
        return
    found = answer.json()
    outcome = {name: propose(name, found[name]) for name in READ_FROM_TEXT}
    st.session_state["text_notice"] = {
        "kept": [name for name, filled in outcome.items() if not filled],
        "missing": [name for name, filled in outcome.items() if filled and not found[name]]}


def propose(name, value):
    """Put the value into a field, unless the user has entered something there. Returns whether
    it did."""
    key, proposed = f"new_job_{name}", st.session_state.setdefault(PROPOSED, {})
    if st.session_state[key].strip() not in ("", EMPTY_FORM[key], proposed.get(name)):
        return False
    st.session_state[key] = proposed[name] = value
    return True


def show_text_notice():
    """What was filled in from the text. For below the form, where its button is."""
    notice = st.session_state.get("text_notice")
    if not notice:
        return
    if "problem" in notice:
        st.error(f"The text was not read. {notice['problem']}")
        return
    kept, missing = (" and ".join(READ_FROM_TEXT[name] for name in notice[kind])
                     for kind in ("kept", "missing"))
    if len(notice["missing"]) < len(READ_FROM_TEXT):
        st.info("The fields above are filled in from the text but not saved yet. Check them, "
                "then save." + (f" Kept what you entered: {kept}." if kept else ""))
    if missing:
        st.warning(f"Not found in the text: {missing}. Fill in what you know. Your letter uses "
                   "the job title and company.")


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
        if not keep_link(response):
            st.error(reason(response))
        return False
    posting = response.json()
    known_company = known_company if posting["check_company"] else ""
    if known_company:
        posting["company"] = known_company
    for name in FILLED_IN:
        st.session_state[f"new_job_{name}"] = posting[name]
    st.session_state["new_job_kind"] = None  # one chosen for an earlier posting
    for name in ("text_notice", PROPOSED):
        st.session_state.pop(name, None)
    st.session_state["import_notice"] = {
        "known_company": bool(known_company),
        **{name: posting[name] for name in ("check_company", "location_shortened", "saved_job")}}
    return True


def keep_link(response):
    """Whether the site may not be read but the app knows it: then the link goes into the form,
    and the user pastes the text."""
    refusal = response.json() if response.status_code == 400 else {}
    if "link" not in refusal:
        return False
    propose("link", refusal["link"])
    st.session_state["import_notice"] = {"refused": refusal["detail"],
                                         "saved_job": refusal["saved_job"]}
    return True


def show_notice(notice, jobs):
    if "refused" in notice:
        st.warning(notice["refused"])
    else:
        show_filled_in(notice)
    saved = notice["saved_job"]
    if saved and saved["id"] in [job["id"] for job in jobs or []]:
        name = " at ".join(as_text(saved[key]) for key in ("title", "company") if saved[key])
        st.warning(f"You already saved this posting as job #{saved['id']} ({name}). Open that job, "
                   "or save this one anyway with the button below the form.")
        st.button(f"Open job #{saved['id']}", on_click=open_job, args=(saved["id"],))


def show_filled_in(notice):
    st.info("The posting is filled in below but not saved yet. Review it, then save.")
    if notice["check_company"]:
        source = ("the one on your watchlist is used" if notice["known_company"]
                  else "it was guessed from the link")
        st.warning(f"Check the company name: the site does not give it, so {source}. Your "
                   "letter's opening uses it.")
    if notice["location_shortened"]:
        st.warning("The location was too long and has been shortened.")


def open_job(job_id):
    """Select the saved job for all tabs and drop what was imported."""
    clear_form()
    st.session_state["job_id"] = job_id
