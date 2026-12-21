import os
import requests
import streamlit as st

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
st.set_page_config(page_title="Local AI Job Assistant", page_icon="🧭", layout="wide")
st.title("Local AI Job Assistant")
st.caption("Private, local-first resume tailoring. Review every suggested change.")

def show_error(response):
    try:
        detail = response.json().get("detail", response.text)
    except Exception:
        detail = response.text
    st.error(f"API error ({response.status_code}): {detail}")

def api_get(path):
    response = requests.get(f"{API}{path}", timeout=20)
    response.raise_for_status()
    return response.json()

with st.sidebar:
    st.write("Backend:", API)
    if st.button("Check backend and Ollama"):
        try:
            st.json(requests.get(f"{API}/health", timeout=190).json())
        except requests.RequestException as exc:
            st.error(str(exc))

resume_tab, experience_tab, job_tab, draft_tab = st.tabs(
    ["1. Master resume", "2. Experience library", "3. Job description", "4. Tailored draft"]
)

with resume_tab:
    st.subheader("Import your master resume")
    upload = st.file_uploader("PDF, DOCX or TXT", type=["pdf", "docx", "txt"])
    if upload and st.button("Import resume"):
        try:
            response = requests.post(
                f"{API}/resume/upload",
                files={"file": (upload.name, upload.getvalue(), upload.type)},
                timeout=60
            )
            if response.ok:
                payload = response.json()
                st.session_state["resume_text"] = payload["text"]
                st.success(f"Imported {payload['filename']}")
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    if "resume_text" not in st.session_state:
        try:
            response = requests.get(f"{API}/resume/latest", timeout=10)
            if response.ok:
                st.session_state["resume_text"] = response.json()["raw_text"]
        except requests.RequestException:
            pass
    if st.session_state.get("resume_text"):
        st.text_area("Extracted text", st.session_state["resume_text"], height=320, disabled=True)

with experience_tab:
    st.subheader("Build your experience knowledge base")
    st.write(
        "Capture achievements and project facts once. Reuse them across tailored resumes. "
        "Only mark an item verified after checking that its details are accurate."
    )
    try:
        items = api_get("/experience")
    except requests.RequestException:
        items = []
        st.warning("Cannot load experience records. Make sure the FastAPI backend is running.")

    if items:
        st.caption(f"{len(items)} evidence record(s) saved")
        for item in items:
            label = f"{'✓' if item['verified'] else '○'} {item['category']} — {item['project'] or item['company'] or 'Experience'}"
            with st.expander(label):
                st.write(item["content"])
                st.caption(
                    f"Company: {item['company'] or '—'} · Role: {item['role'] or '—'} · "
                    f"Dates: {(item['start_date'] or '—')} – {(item['end_date'] or '—')}"
                )
                st.write("Skills:", ", ".join(item["skills"]) or "—")
                if item["evidence_note"]:
                    st.caption("Evidence note: " + item["evidence_note"])
                st.caption("Verification: " + ("Verified" if item["verified"] else "Not verified"))
                if st.button("Delete record", key=f"delete_exp_{item['id']}"):
                    try:
                        response = requests.delete(f"{API}/experience/{item['id']}", timeout=20)
                        if response.status_code == 204:
                            st.success("Record deleted. Rerun the page to refresh.")
                            st.rerun()
                        else:
                            show_error(response)
                    except requests.RequestException as exc:
                        st.error(str(exc))

    st.markdown("#### Add an experience record")
    with st.form("experience_form", clear_on_submit=True):
        category = st.selectbox(
            "Experience category",
            ["Backend Engineering", "Cloud & Data Engineering", "Applied AI",
             "Automation & Reliability", "Leadership & Collaboration", "Other"]
        )
        company = st.text_input("Company", "Avanade")
        project = st.text_input("Project / product")
        role = st.text_input("Your role")
        date_col1, date_col2 = st.columns(2)
        with date_col1:
            start_date = st.text_input("Start date", placeholder="e.g. Jun 2022")
        with date_col2:
            end_date = st.text_input("End date", placeholder="e.g. Present")
        content = st.text_area(
            "Achievement / responsibility (facts only)",
            height=130,
            placeholder="Describe what you built, your contribution, technologies used and measurable impact."
        )
        skills_text = st.text_input("Skills / technologies (comma-separated)")
        evidence_note = st.text_input(
            "Evidence note (optional)",
            placeholder="e.g. Project documentation, metric report, personal confirmation"
        )
        verified = st.checkbox("I have verified these details")
        submitted = st.form_submit_button("Save experience record")
    if submitted:
        payload = {
            "category": category, "company": company, "project": project, "role": role,
            "start_date": start_date, "end_date": end_date, "content": content,
            "skills": [s.strip() for s in skills_text.split(",") if s.strip()],
            "evidence_note": evidence_note, "verified": verified
        }
        try:
            response = requests.post(f"{API}/experience", json=payload, timeout=20)
            if response.status_code == 201:
                st.success("Experience record saved.")
                st.rerun()
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))

with job_tab:
    st.subheader("Add a target opportunity")
    with st.form("job_form"):
        title = st.text_input("Job title", "Applied AI Engineer")
        company = st.text_input("Company (optional)")
        description = st.text_area("Paste the full job description", height=280)
        save = st.form_submit_button("Save job description")
    if save:
        try:
            response = requests.post(
                f"{API}/jobs",
                json={"title": title, "company": company, "description": description},
                timeout=20
            )
            if response.ok:
                st.session_state["job_id"] = response.json()["id"]
                st.success(f"Saved job #{response.json()['id']}")
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    try:
        jobs = api_get("/jobs")
        if jobs:
            labels = {
                f"#{j['id']} — {j['title']} ({j['company']})": j["id"] for j in jobs
            }
            selected = st.selectbox("Saved jobs", list(labels))
            st.session_state["job_id"] = labels[selected]
            if st.button("Analyze requirements"):
                response = requests.post(
                    f"{API}/jobs/{st.session_state['job_id']}/analyze", timeout=240
                )
                if response.ok:
                    st.session_state["analysis"] = response.json()
                else:
                    show_error(response)
            if st.session_state.get("analysis"):
                st.json(st.session_state["analysis"])
    except requests.RequestException:
        st.info("Start the backend to load saved jobs.")

with draft_tab:
    st.subheader("Generate a tailored draft")
    if st.button("Generate draft", type="primary", disabled=not st.session_state.get("job_id")):
        try:
            with st.spinner("Generating with your local Ollama model..."):
                response = requests.post(
                    f"{API}/jobs/{st.session_state['job_id']}/tailor", timeout=300
                )
            if response.ok:
                st.session_state["draft"] = response.json()
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    draft = st.session_state.get("draft")
    if draft:
        st.warning("Review every statement. The model can still make mistakes.")
        st.markdown("### Proposed summary")
        st.write(draft.get("summary", ""))
        st.markdown("### Suggested bullets")
        for index, item in enumerate(draft.get("suggested_bullets", [])):
            with st.expander(item.get("proposed_bullet", f"Suggestion {index + 1}")):
                st.write("Original context:", item.get("original_context", ""))
                st.write("Evidence used:", item.get("evidence_used", ""))
                st.text_area(
                    "Editable draft", item.get("proposed_bullet", ""),
                    key=f"bullet_{index}"
                )
        st.markdown("### Gaps to investigate")
        for gap in draft.get("gaps", []):
            st.write(f"- {gap}")
        st.markdown("### Supported keywords")
        st.write(", ".join(draft.get("keywords_to_consider", [])))
