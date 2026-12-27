"""Building a DOCX from a draft or letter, and offering it for download and to mark as sent."""
import re
from dataclasses import dataclass
import requests
import streamlit as st
import sent_files
from api_client import API, show_error


@dataclass(frozen=True)
class BuiltFile:
    filename: str
    content: bytes
    job_id: int  # the job it was built for
    made_from: tuple  # everything on the page that went into it


def build_and_offer(document, path, content, *also_in_file, name, build_label, download_label):
    """The export buttons of a draft or letter. path and content are the request that builds the
    file. also_in_file is what the backend adds to it, such as the profile. A file built before
    is dropped once any of these is another, so that only the file as shown can be sent."""
    made_from = (content, *also_in_file)
    if st.button(build_label):
        document.file = build(document.job_id, path, content, made_from) or document.file
    if document.file and document.file.made_from != made_from:
        document.file = None
    if document.file:
        st.download_button(download_label, data=document.file.content,
                           file_name=document.file.filename, mime=sent_files.DOCX_TYPE,
                           type="primary")
        sent_files.mark_button(name, document.file)


def build(job_id, path, content, made_from):
    """The built file, or None after showing why there is none."""
    try:
        response = requests.post(f"{API}/jobs/{job_id}/{path}", json=content, timeout=60)
    except requests.RequestException as exc:
        st.error(str(exc))
        return None
    if not response.ok:
        show_error(response)
        return None
    named = re.search(r'filename="([^"]+)"', response.headers.get("content-disposition", ""))
    return BuiltFile(named.group(1) if named else f"job-{job_id}.docx", response.content, job_id,
                     made_from)
