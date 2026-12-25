"""The backend's address, and how its errors are shown."""
import os
import streamlit as st

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")


def show_error(response):
    try:
        detail = response.json().get("detail", response.text)
    except Exception:
        detail = response.text
    st.error(f"API error ({response.status_code}): {detail}")
