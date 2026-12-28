"""The backend's address, and how its errors are shown."""
import os
import requests
import streamlit as st

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")


def error_text(response):
    try:
        detail = response.json().get("detail", response.text)
    except Exception:
        detail = response.text
    return f"API error ({response.status_code}): {detail}"


def show_error(response):
    st.error(error_text(response))


def reason(response):
    """Why the backend refused something, in words."""
    try:
        detail = response.json()["detail"]
        return detail if isinstance(detail, str) else detail[0]["msg"].removeprefix("Value error, ")
    except (ValueError, KeyError, IndexError, TypeError):
        return f"API error ({response.status_code})"


def ask(method, path, **options):
    """The backend's answer, or None and why there is none."""
    try:
        response = requests.request(method, f"{API}{path}", **{"timeout": 20, **options})
    except requests.RequestException as exc:
        return None, str(exc)
    return (response, None) if response.ok else (None, reason(response))
