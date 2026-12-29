"""Making the checklist and the draft of a job that was just saved, one after the other.

The backend saves each result before it answers, so a step that is done stays done whatever
happens next. The session holds the job, the steps not started yet and why others failed. When
the user clicks something meanwhile, Streamlit stops the page run; the next one goes on with the
next step.
"""
import requests
import streamlit as st
from api_client import API, ask
from job_import import MODEL_TIMEOUT

KEY = "one_go"
# By the name of what each step makes in the job's saved work.
STEPS = {
    "analysis": {"path": "analyze", "makes": "checklist", "doing": "Step 2 of 3: making the checklist",
                 "again": "“Analyze requirements” below"},
    "draft": {"path": "tailor", "makes": "draft", "doing": "Step 3 of 3: writing the resume draft",
              "again": "“Generate draft” in the “Tailored draft” tab"},
}


def missing(kind):
    """What the user has to do before anything is saved, or None."""
    if not kind:
        return "Choose the kind of role first: the draft needs it."
    try:
        response = requests.get(f"{API}/resume/latest", timeout=20)
    except requests.RequestException as exc:
        return str(exc)
    if response.status_code == 404:
        return "Import your resume in the “Master resume” tab first: the draft is made from it."
    return None


def start(job_id):
    """The steps run on the next page run, which lists the new job."""
    st.session_state[KEY] = {"job_id": job_id, "waiting": list(STEPS), "problems": {}}


def run():
    """Do the waiting steps, then draw the page again with what they made."""
    state = st.session_state.get(KEY)
    if not state or not state["waiting"]:
        return
    while state["waiting"]:
        name = state["waiting"].pop(0)
        step = STEPS[name]
        with st.spinner(f"{step['doing']} with your local Ollama models. All steps together take "
                        "some minutes..."):
            _, problem = ask("POST", f"/jobs/{state['job_id']}/{step['path']}",
                             timeout=MODEL_TIMEOUT)
        if problem:
            state["problems"][name] = problem
    st.rerun()


def show(job_id, work):
    """What was made for the selected job and what was not, until another job is selected."""
    state = st.session_state.get(KEY)
    if not state or not work:
        return
    if state["job_id"] != job_id:
        del st.session_state[KEY]
        return
    places = {"analysis": "its checklist is below",
              "draft": "its draft is in the “Tailored draft” tab"}
    made = [places[name] for name in STEPS if work[name]]
    st.success(f"Saved job #{job_id}" + "".join(f"; {place}" for place in made) + ".")
    for name, step in STEPS.items():
        if not work[name]:
            why = state["problems"].get(name)
            st.error(f"No {step['makes']} was made. Try again with {step['again']}."
                     + (f" Reason: {why}" if why else ""))
