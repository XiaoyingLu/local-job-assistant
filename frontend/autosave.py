"""A field that is saved as soon as it is changed."""
import hashlib
import streamlit as st
from api_client import ask
from job_import import as_text

# In the session state: why fields were not saved, by the key of their widget.
PROBLEMS = "autosave_problems"


def field(path, name, saved, widget, label, to_send=lambda value: value, on_change=None, **options):
    """Show a value the backend has at this path under this name. to_send turns what the widget
    holds into what is sent, in the form of saved. on_change is called after each change."""
    # The saved value is part of the key, so a value saved elsewhere replaces the one shown.
    # One that could not be saved stays in the field, with the reason below it.
    version = hashlib.sha256(str(saved).encode()).hexdigest()[:12]
    key = f"autosave_{path}_{name}_{version}"
    widget(label, key=key, on_change=save, args=(path, name, key, to_send, on_change), **options)
    problem = st.session_state.get(PROBLEMS, {}).get(key)
    if problem and to_send(st.session_state[key]) != saved:
        st.error(f"Not saved: {as_text(problem)}")


def save(path, name, key, to_send, on_change):
    problems = st.session_state.setdefault(PROBLEMS, {})
    problems.pop(key, None)
    _, problem = ask("PATCH", path, json={name: to_send(st.session_state[key])})
    if problem:
        problems[key] = problem
    if on_change:
        on_change()
