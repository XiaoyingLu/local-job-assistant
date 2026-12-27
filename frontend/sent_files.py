"""The files the user says they sent: marking a built one, uploading, and what is kept.

The files are kept by the backend and never change. This file only passes them on.
"""
import requests
import streamlit as st
from api_client import API, reason

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NO_ANSWER = "The backend did not answer: "


def mark_button(name, filename, content, job_id):
    """Mark a built file as sent: these very bytes, for the job they were built for. name is
    "resume" or "letter"."""
    st.button(f"Mark {name} as sent", key=f"mark_{name}_sent", on_click=keep,
              args=(name, job_id, filename, content),
              help="Keeps this exact file with its job, and sets a saved job to Applied.")
    st.caption(f"Built for job #{job_id}. Nothing is kept until you mark it as sent.")
    show_result(name)


def keep(place, job_id, filename, content):
    try:
        response = requests.post(f"{API}/jobs/{job_id}/sent-files",
                                 files={"file": (filename, content)}, timeout=60)
        problem = None if response.ok else reason(response)
    except requests.RequestException as exc:
        problem = f"{NO_ANSWER}{exc}"
    tell(place, problem, f"Kept as sent with job #{job_id}.")


def tell(place, problem, done):
    """Keep the result of a click for the run that follows it."""
    st.session_state[f"sent_result_{place}"] = (problem, done)


def show_result(place):
    problem, done = st.session_state.pop(f"sent_result_{place}", (None, None))
    if problem:
        st.error(problem)
    elif done:
        st.success(done)


def load(job_id):
    response = requests.get(f"{API}/jobs/{job_id}/sent-files", timeout=20)
    response.raise_for_status()
    return response.json()


def show(job_id):
    """The sent files of one job, in the Applications tab."""
    st.markdown("### Sent files")
    st.caption("The exact files you sent. They stay as they are when your draft, resume or "
               "profile changes, and no draft is based on them.")
    try:
        files = load(job_id)
    except requests.RequestException as exc:
        st.error(f"{NO_ANSWER}{exc}")
        return
    for file in files:
        show_file(file)
    with st.form(f"sent_form_{job_id}", clear_on_submit=True):
        key = f"sent_upload_{job_id}"
        st.file_uploader("Add a file you sent (DOCX or PDF, at most 10 MB)",
                         type=["docx", "pdf"], max_upload_size=10, key=key)
        st.form_submit_button("Keep as sent", on_click=keep_upload, args=(job_id, key))
    show_result("upload")


def keep_upload(job_id, key):
    upload = st.session_state[key]
    if upload is None:
        tell("upload", "Choose a file first.", None)
    else:
        keep("upload", job_id, upload.name, upload.getvalue())


def show_file(file):
    with st.container(horizontal=True, vertical_alignment="center"):
        st.text(file["filename"])  # not Markdown, which could load a picture from the internet
        st.caption(f"{max(1, round(file['size'] / 1024))} KB, added {file['added_on']}")
        # Fetched only when clicked.
        st.download_button("Download", data=lambda: fetch(file), file_name=file["filename"],
                           mime=DOCX_TYPE if file["filename"].endswith(".docx")
                           else "application/pdf",
                           key=f"download_sent_{file['id']}", on_click="ignore")
        with st.popover("Delete"):
            st.write("Only for a file added by mistake. It cannot be restored.")
            st.button("Delete this file", key=f"delete_sent_{file['id']}", on_click=delete,
                      args=(file,))


def address(file):
    return f"{API}/jobs/{file['job_id']}/sent-files/{file['id']}"


def fetch(file):
    response = requests.get(address(file), timeout=60)
    response.raise_for_status()
    return response.content


def delete(file):
    try:
        response = requests.delete(address(file), timeout=20)
        problem = None if response.ok else reason(response)
    except requests.RequestException as exc:
        problem = f"{NO_ANSWER}{exc}"
    tell("upload", problem, "File deleted. The status and dates are unchanged.")


def deletion_warning(job_id):
    """What deleting this job deletes of its sent files, or "" when it has none."""
    count = len(load(job_id))
    return (f"Deleting this job also deletes its {count} sent file{'s' if count > 1 else ''}. "
            "This cannot be undone.") if count else ""


def confirm_deletion(job_id):
    """Say what deleting the job deletes, and whether the user agreed to it."""
    warning = deletion_warning(job_id)
    if not warning:
        return True
    st.warning(warning)
    return st.checkbox("Delete the sent files too", key=f"delete_sent_files_of_{job_id}")
