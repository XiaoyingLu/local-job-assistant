"""The checklist of a job: each requirement in the posting's words, lines of the user that may
help, and the user's own mark. The page never says whether a requirement is met."""
import requests
import streamlit as st
from api_client import API, error_text
from side_panel import plain

MARKS = {"yes": "Yes", "partly": "Partly", "no": "No"}
ERROR = "mark_error"  # of a mark that was not saved, for the next page run


def show(job_id, checklist):
    """checklist is None for an analysis of an earlier version."""
    st.markdown("**Checklist**")
    if checklist is None:
        st.info("This analysis was made before the app had checklists. "
                "Press “Analyze requirements” to make one.")
        return
    if checklist["sources_changed"]:
        st.warning("Your resume or verified records have changed since this checklist was made. "
                   "Press “Analyze requirements” to look for lines again. Your marks stay for "
                   "requirements with the same words.")
    items = checklist["requirements"]
    if not items:
        st.info("The app found no requirements in this posting. Read the posting itself.")
        return
    st.caption("Do you meet each requirement? Only you can say: the app suggests lines from your "
               "resume and verified records, and some will not fit. A requirement can be missing "
               "here, so read the posting too.")
    if error := st.session_state.pop(ERROR, None):
        st.error(error)
    st.markdown(f"Your marks: {counted(items)}")
    for item in items:
        if not item["nice_to_have"]:
            show_requirement(job_id, item)
    extras = [item for item in items if item["nice_to_have"]]
    if extras:
        st.markdown("**Nice to have**")
    for item in extras:
        show_requirement(job_id, item)


def counted(items):
    marks = [item["mark"] for item in items]
    return ", ".join(f"{marks.count(mark)} {name}" for mark, name in
                     [*((mark, label.lower()) for mark, label in MARKS.items()), (None, "open")])


def show_requirement(job_id, item):
    with st.container(border=True):
        st.markdown(f"**{plain(item['words'])}**")
        if item["lines"]:
            st.caption("Lines that may help")
            st.markdown("\n".join(f"- {line_text(line)}" for line in item["lines"]))
        else:
            st.caption("No line suggested")
        key = f"mark_{job_id}_{item['words']}"
        # What is saved, also after a mark that could not be saved.
        st.session_state[key] = item["mark"]
        # The label is only read aloud, where escaped symbols would be heard.
        st.segmented_control(
            f"Do you meet this: {item['words']}", list(MARKS), key=key,
            format_func=MARKS.get, label_visibility="collapsed",
            on_change=save_mark, args=(job_id, item["words"], key))


def line_text(line):
    record = f"E{line['record_id']}" if line["record_id"] is not None else ""
    origin = " · ".join(part for part in (record, line["employer"], line["label"]) if part)
    return plain(line["text"]) + (f" :gray[({plain(origin)})]" if origin else "")


def save_mark(job_id, words, key):
    mark = st.session_state[key]
    try:
        response = requests.put(f"{API}/jobs/{job_id}/marks", timeout=20,
                                json={"words": words, "mark": mark})
        error = None if response.ok else error_text(response)
    except requests.RequestException as exc:
        error = str(exc)
    if error:
        st.session_state[ERROR] = f"Your mark for “{plain(words)}” was not saved. {plain(error)}"
