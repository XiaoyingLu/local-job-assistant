"""The Applications tab: the list of jobs and what is kept about the selected one.

st.session_state["job_id"] is the selected job for all tabs. A job picker only shows it and
changes it when the user picks another job, so two pickers cannot disagree.
"""
import hashlib
from datetime import date
import requests
import streamlit as st
from api_client import API

STATUS_LABELS = {
    "saved": "Saved",
    "applied": "Applied",
    "interviewing": "Interviewing",
    "offer": "Offer",
    "rejected": "Rejected",
    "withdrawn": "Withdrawn",
}


def load_jobs():
    """All jobs, newest first, or None when the backend cannot be reached. Selects the newest
    job when the one selected is gone or none is yet."""
    try:
        response = requests.get(f"{API}/jobs", timeout=20)
        response.raise_for_status()
        jobs = response.json()
    except requests.RequestException:
        return None
    if st.session_state.get("job_id") not in [job["id"] for job in jobs]:
        st.session_state["job_id"] = jobs[0]["id"] if jobs else None
    return jobs


def find_selected(jobs):
    return next((j for j in jobs or [] if j["id"] == st.session_state["job_id"]), None)


def pick_job(key):
    st.session_state["job_id"] = st.session_state[key]


def job_picker(jobs, label, place):
    """Show the selected job and let the user select another for all tabs."""
    names = {j["id"]: f"#{j['id']} — {j['title']} ({j['company']})" for j in jobs}
    key = f"job_picker_{place}"
    st.session_state[key] = st.session_state["job_id"]
    st.selectbox(label, list(names), format_func=names.get, key=key,
                 on_change=pick_job, args=(key,))


def show_tab(jobs):
    st.subheader("Your applications")
    if jobs is None:
        st.info("Start the backend to load saved jobs.")
        return
    if not jobs:
        st.info("No jobs yet. Add one in the Job description tab.")
        return
    show_list(jobs)
    job_picker(jobs, "Selected job", "applications")
    show_application(find_selected(jobs))


def show_list(jobs):
    due = sum(job["follow_up_due"] for job in jobs)
    if due:
        st.warning(f"{due} follow-up{'s are' if due > 1 else ' is'} due.")
    chosen = st.pills("Show only", list(STATUS_LABELS), format_func=STATUS_LABELS.get,
                      selection_mode="multi", key="application_statuses",
                      help="Choose none to show all jobs.")
    shown = [job for job in jobs if not chosen or job["status"] in chosen]
    if not shown:
        st.info("No jobs with this status.")
        return
    st.dataframe([{
        "Job": f"#{job['id']}",
        "Title": job["title"],
        "Company": job["company"],
        "Location": job["location"],
        "Status": STATUS_LABELS[job["status"]],
        "Applied": job["date_applied"] or "",
        "Follow-up": ("Due: " if job["follow_up_due"] else "") + (job["follow_up_date"] or ""),
    } for job in shown], hide_index=True)


def show_application(job):
    left, right = st.columns(2)
    with left:
        field(job, "status", st.selectbox, "Status", options=list(STATUS_LABELS),
              index=list(STATUS_LABELS).index(job["status"]), format_func=STATUS_LABELS.get)
        date_field(job, "date_applied", "Date applied")
        date_field(job, "follow_up_date", "Follow-up date",
                   help="Marked in the list from this date while the status is Applied or "
                        "Interviewing.")
    with right:
        field(job, "location", st.text_input, "Location", value=job["location"], max_chars=160)
        field(job, "link", st.text_input, "Link to the posting", value=job["link"],
              max_chars=2000, placeholder="https://")
        # The backend accepts only web addresses. Checked here too, since a click opens it.
        if job["link"].lower().startswith(("https://", "http://")):
            st.link_button("Open posting", job["link"], icon=":material/open_in_new:")
    field(job, "notes", st.text_area, "Notes", value=job["notes"], max_chars=20000, height=200,
          placeholder="Contacts, conversations, what to ask")


def date_field(job, name, label, **options):
    saved = job[name] and date.fromisoformat(job[name])
    field(job, name, st.date_input, label, value=saved, format="YYYY-MM-DD",
          **options)


def field(job, name, widget, label, **options):
    """One field of the application, saved as soon as it is changed."""
    # The saved value is part of the key, so a value saved elsewhere replaces the one shown.
    # One that could not be saved stays in the field, with the reason below it.
    saved = hashlib.sha256(str(job[name]).encode()).hexdigest()[:12]
    key = f"application_{name}_{job['id']}_{saved}"
    widget(label, key=key, on_change=save_field, args=(job["id"], name, key), **options)
    problem = st.session_state.get("application_problems", {}).get(key)
    if problem and as_sent(st.session_state[key]) != job[name]:
        st.error(f"Not saved: {problem}")


def as_sent(value):
    return value.isoformat() if isinstance(value, date) else value


def save_field(job_id, name, key):
    problems = st.session_state.setdefault("application_problems", {})
    problems.pop(key, None)
    try:
        response = requests.patch(f"{API}/jobs/{job_id}",
                                  json={name: as_sent(st.session_state[key])}, timeout=20)
        if not response.ok:
            problems[key] = reason(response)
    except requests.RequestException as exc:
        problems[key] = str(exc)


def reason(response):
    """Why the backend refused a value, in words."""
    try:
        detail = response.json()["detail"]
        return detail if isinstance(detail, str) else detail[0]["msg"].removeprefix("Value error, ")
    except (ValueError, KeyError, IndexError, TypeError):
        return f"API error ({response.status_code})"
