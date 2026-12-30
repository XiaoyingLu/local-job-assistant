"""The saved work of the selected job: its analysis, resume draft and letter.

The backend saves a new draft or letter when it generates it. The page saves every later change.
The session holds one Document under "draft" and one under "letter", both of the selected job.
All that belongs to a draft or letter is in its Document, and its buttons get the Document
itself, so what the user does for one job cannot end up in another.

When the user has already clicked something else, Streamlit stops a page run or callback at the
next use of st.session_state. So a Document never uses it: once the backend has answered, the
change is kept and saved.

The callback of that other click may start before the stopped one has its answer. So whatever
changes or saves a Document holds its lock: the later one waits, and then sees the change.
"""
import itertools
import threading
import requests
import streamlit as st
import sent_files
from api_client import API, error_text

NAMES = ("draft", "letter")
SAVE_PATHS = {"draft": "draft", "letter": "cover-letter"}
RECHECK_PATHS = {"draft": "recheck", "letter": "cover-letter/recheck"}
WORK_LABELS = {"analysis": "analysis", "draft": "resume draft", "letter": "letter"}
UNANSWERED = ("checking", "not_checked")  # statuses of the judge that say nothing yet
# Given to openings and texts of documents. Never the same twice, so that a widget with a new
# one in its key starts afresh.
unique_ids = itertools.count(1)


def attention(sentences):
    return sum(s["needs_attention"] for s in sentences)


def count_judge(sentences, *statuses):
    return sum(s.get("judge") in statuses for s in sentences)


def first_choice(item):
    """The choices for a new bullet. A flagged one starts unticked."""
    flagged = bool(attention(item["sentences"]))
    return {"keep": not flagged, "flagged": flagged, "unticked_here": flagged,
            "position_id": item.get("suggested_position_id")}


class Document:
    """A draft or letter (name) of one job, with what the user chose for it."""

    def __init__(self, name, job_id, saved):
        self.name = name
        self.job_id = job_id
        self.lock = threading.RLock()
        self.output = saved[name]
        self.backend_version = saved["version"]
        self.choices = saved["choices"] or self.first_choices()
        self.unsaved = False
        self.error = None  # to be shown by the next page run
        self.selected = None  # the place of the sentence in the panel
        self.opening_id = next(unique_ids)  # stays the same while it is open
        self.file = None  # a built_files.BuiltFile
        self.text_changed()

    def first_choices(self):
        if self.name == "letter":
            return {}
        # None for the keywords means all: the user has not chosen yet.
        return {"summary": True, "keywords": None,
                "bullets": [first_choice(item) for item in self.output["suggested_bullets"]]}

    def text_changed(self):
        """The judge is asked again, and the boxes in the panel start afresh."""
        self.text_id = next(unique_ids)
        self.judging = None  # the waiting answer of the judge

    def show(self, output):
        """Take a newly checked output. A bullet is unticked when it becomes flagged, and ticked
        when its flags are gone if it was unticked here rather than by the user."""
        self.output = output
        if self.name != "draft":
            return
        choices = self.choices["bullets"]
        # An added line is the last bullet.
        choices += [first_choice(item) for item in output["suggested_bullets"][len(choices):]]
        for item, choice in zip(output["suggested_bullets"], choices):
            flagged = bool(attention(item["sentences"]))
            # The judge may flag it again, or could not say whether the flag still holds.
            unanswered = count_judge(item["sentences"], *UNANSWERED)
            if flagged and not choice["flagged"]:
                choice.update(flagged=True, unticked_here=choice["keep"], keep=False)
            elif choice["flagged"] and not flagged and not unanswered:
                choice.update(flagged=False, unticked_here=False,
                              keep=choice["keep"] or choice["unticked_here"])

    def change(self, output):
        """Take and save an output after a change of the text or sources."""
        self.show(output)
        self.text_changed()
        self.save()

    def choose(self, **choices):
        with self.lock:
            self.choices.update(choices)
            self.save()

    def choose_for_bullet(self, index, **choices):
        with self.lock:
            self.choices["bullets"][index].update(choices)
            self.save()

    def call(self, method, path, **options):
        """The answer of the backend, or None after keeping its error for the next page run:
        callbacks run before the page, so an error written there would be lost."""
        try:
            response = requests.request(method, f"{API}{path}", timeout=60, **options)
        except requests.RequestException as exc:
            self.error = str(exc)
            return None
        if not response.ok:
            self.error = error_text(response)
            return None
        return response.json()

    def checked(self):
        """The output checked against the sources as they are now, without the drafting model."""
        return self.call("POST", f"/jobs/{self.job_id}/{RECHECK_PATHS[self.name]}",
                         json={self.name: self.output})

    def recheck(self):
        with self.lock:
            if output := self.checked():
                self.change(output)

    def save(self):
        """Save the output and choices. If the backend cannot, open_job tries again later. If it
        has something newer, open_job shows that instead."""
        self.unsaved = True
        failed = f"Your last change to this {self.name} is not saved yet."
        try:
            response = requests.put(
                f"{API}/jobs/{self.job_id}/{SAVE_PATHS[self.name]}", timeout=20, json={
                    self.name: self.output, "choices": self.choices,
                    "version": self.backend_version})
        except requests.RequestException as exc:
            self.error = f"{failed} {exc}"
            return
        if response.status_code >= 500:
            self.error = f"{failed} {error_text(response)}"
            return
        self.unsaved = False
        if response.ok:
            self.backend_version = response.json()["version"]
            return
        self.backend_version = None
        self.error = (
            f"This {self.name} was changed or replaced in another window. You now see the newest "
            "version. Your last change here was not saved." if response.status_code == 409
            else f"Your last change to this {self.name} was not saved. {error_text(response)}")


def documents(job_id=None):
    """The open documents by name, or only those of this job."""
    found = {name: st.session_state[name] for name in NAMES if name in st.session_state}
    return {name: document for name, document in found.items()
            if job_id is None or document.job_id == job_id}


def open_job(job_id):
    """Open this job's draft and letter in place of another job's, and return all its saved work
    by name. None, with an error on the page, when that is not possible. Meant for every page
    run and after something is generated: what is open and still the newest stays as it is."""
    for document in documents().values():
        with document.lock:
            if document.unsaved:
                document.error = None  # that it was not saved, which may be over now
                document.save()
        if document.unsaved and document.job_id != job_id:
            st.error(f"Job #{document.job_id}: {document.error} "
                     "No other job can be opened until it is.")
            return None
        if document.job_id != job_id:
            if document.error:  # from a click just before the other job was opened
                st.error(f"Your last action on the {document.name} of job #{document.job_id} "
                         f"failed: {document.error}")
            del st.session_state[document.name]
    if job_id is None:
        return None
    try:
        response = requests.get(f"{API}/jobs/{job_id}/saved-work", timeout=20)
        response.raise_for_status()
        work = response.json()
    except requests.RequestException as exc:
        st.error(f"Cannot load the saved work of this job: {exc}")
        return None
    for name in NAMES:
        shown = st.session_state.get(name)
        if not work[name]:
            st.session_state.pop(name, None)
        elif not shown or shown.backend_version != work[name]["version"]:
            st.session_state[name] = reopen(name, job_id, work[name], shown and shown.error)
    return work


def reopen(name, job_id, saved, error=None):
    """A saved draft or letter, checked again."""
    document = Document(name, job_id, saved)
    if output := document.checked():
        # Not saved, or two open windows would keep replacing each other's version.
        document.show(output)
    document.error = error or document.error
    return document


# --- Asking first ----------------------------------------------------------------------------

def set_answer(key, answer):
    st.session_state[key] = answer


def agreed(key, clicked, question, yes, no):
    """Whether the user has clicked and then agreed to the question; the click is enough when
    there is none. key names the action and its job."""
    if clicked and not question:
        return True
    if clicked:
        set_answer(key, "asked")
    answer = st.session_state.get(key)
    if answer == "agreed":
        del st.session_state[key]
        return True
    if answer == "asked" and question:
        st.warning(question)
        with st.container(horizontal=True):
            st.button(yes, key=f"{key}_yes", type="primary", on_click=set_answer,
                      args=(key, "agreed"))
            st.button(no, key=f"{key}_no", on_click=set_answer, args=(key, None))
    return False


def agreed_to_replace(name, job_id, clicked):
    """As agreed, before a new draft or letter replaces the job's saved one, if it has one."""
    question = (f"A new {name} replaces the saved one, with your edits and choices. "
                "This cannot be undone.") if name in documents(job_id) else None
    return agreed(f"replace_{name}_{job_id}", clicked, question,
                  f"Replace the saved {name}", f"Keep the saved {name}")


def agreed_to_delete(job_id, work, clicked):
    """As agreed, before the job is deleted with its saved work and sent files."""
    key = f"delete_job_{job_id}"
    if not clicked and not st.session_state.get(key):
        return False  # without asking the backend about sent files on every page run
    lost = ["link", "status", "dates", "notes",
            *(label for name, label in WORK_LABELS.items() if work[name])]
    requirements = ((work["analysis"] or {}).get("checklist") or {}).get("requirements", [])
    if any(item["mark"] for item in requirements):
        lost.append("your marks")
    if files := sent_files.counted(job_id):
        lost.append(files)
    return agreed(key, clicked, f"This deletes job #{job_id} with its {', '.join(lost[:-1])} and "
                  f"{lost[-1]}. This cannot be undone.", "Delete this job", "Keep this job")
