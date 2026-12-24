import os
import re
from concurrent.futures import Future, ThreadPoolExecutor
import requests
import streamlit as st

API = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
# Wait a little longer than the backend's own Ollama timeout so its error message arrives.
LLM_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "600")) + 30
st.set_page_config(page_title="Local AI Job Assistant", page_icon="🧭", layout="wide")
st.title("Local AI Job Assistant")
st.caption("Private, local-first resume tailoring. Review every suggested change.")

CATEGORIES = [
    "Backend Engineering", "Cloud & Data Engineering", "Applied AI",
    "Automation & Reliability", "Leadership & Collaboration", "Other"
]

KIND_LABELS = {
    "solutions_engineer": "Solutions engineer",
    "data_analyst": "Data analyst",
    "software_engineer": "Software engineer",
    "other": "Other",
}

def show_error(response):
    try:
        detail = response.json().get("detail", response.text)
    except Exception:
        detail = response.text
    st.error(f"API error ({response.status_code}): {detail}")

def validation_messages(validation):
    """Turn a claim validation result from the API into readable warnings."""
    if not validation:
        return []
    messages = []
    if validation.get("invalid_evidence_ids"):
        ids = ", ".join(f"E{i}" for i in validation["invalid_evidence_ids"])
        messages.append(f"Cites evidence that was not supplied (unverified or unknown): {ids}")
    if validation.get("unsupported_numbers"):
        messages.append(
            "Numbers not found in your resume or cited evidence: "
            + ", ".join(validation["unsupported_numbers"])
        )
    if validation.get("mixed_source_terms"):
        messages.append(
            "Possibly mixes in facts from other work (not in the cited records): "
            + ", ".join(validation["mixed_source_terms"])
        )
    if validation.get("unsupported_outcomes"):
        clauses = validation.get("outcome_clauses") or []
        messages.append(
            "Adds an outcome your sources do not state: "
            + "; ".join(f"“{clause}”" for clause in clauses)
            + (f" (not in your sources: {', '.join(validation['unsupported_outcomes'])})"
               if clauses else ", ".join(validation["unsupported_outcomes"]))
        )
    if validation.get("unsupported_actions"):
        messages.append(
            "Claims a bigger part than its source states (the source does not use this verb): "
            + ", ".join(validation["unsupported_actions"])
        )
    if validation.get("unsupported_job_terms"):
        messages.append(
            "Job-description terms or self-praise not found in any of your sources: "
            + ", ".join(validation["unsupported_job_terms"])
        )
    return messages

FLAG_LABELS = {
    "unsupported_job_terms": "job term",
    "mixed_source_terms": "from another source",
    "unsupported_outcomes": "outcome",
    "unsupported_actions": "action",
}


def confirm_words(validation, key, on_confirm):
    """Let the user confirm flagged words as accurate, save them, then re-check."""
    acceptable = [(word, kind) for kind in FLAG_LABELS for word in validation.get(kind, [])]
    if acceptable:
        chosen = st.multiselect(
            "Confirm words that are accurate for your work",
            list(range(len(acceptable))),
            format_func=lambda i, a=acceptable: f"{a[i][0]} ({FLAG_LABELS[a[i][1]]})",
            key=f"accept_{key}",
            help="Confirmed words are not flagged again in any draft or letter for a "
                 "software engineer or other job. "
                 "Manage them in the Experience library tab.",
        )
        if st.button("Confirm and re-check", key=f"accept_btn_{key}", disabled=not chosen):
            for kind in FLAG_LABELS:
                words = [acceptable[i][0] for i in chosen if acceptable[i][1] == kind]
                if words:
                    requests.post(f"{API}/accepted-terms",
                                  json={"words": words, "kind": kind}, timeout=20)
            on_confirm()
    if validation.get("accepted_terms"):
        st.caption("Confirmed by you: " + ", ".join(validation["accepted_terms"]))


SENTENCE_FLAG_LABELS = {
    "invalid_reference": "cites a record that was not supplied (unverified or unknown)",
    "changed_number": "number not found in its source",
    "scope_verb": "claims a bigger part than its source states",
    "inflating_word": "inflating word that no source uses",
    "added_outcome": "outcome or ability your sources do not state",
    "other_source": "comes from other work",
    "unsupported_term": "not found in your sources",
    "dropped_qualifier": "label left out; say so in this sentence",
    "wrong_employer": "wrong employer; your source places this work at {source_employer}",
    "widened_years": "applied to more kinds of work than your resume gives these years for",
    "borderline_rewording": "may suggest a different kind of work; you can confirm it",
}


def flag_text(flag):
    """One flag of a sentence, and why a word confirmed before is flagged again."""
    text = f"• {flag['word']}: "
    text += SENTENCE_FLAG_LABELS.get(flag["kind"], flag["kind"]).format(**flag)
    earlier = flag.get("earlier_confirmation") or {}
    if earlier.get("reason") == "source_changed":
        employer = f"{earlier['employer']}: " if earlier["employer"] else ""
        text += ("\n  You confirmed this word, but the source has changed since. It was: "
                 f"{employer}{earlier['source_text']}")
    elif earlier.get("reason") == "confirmed_everywhere":
        text += "\n  You confirmed this word before, for all your work rather than this source."
    return text


def confirm_for_source(job_id, output, sentence, word, on_confirm):
    """Confirm a word for the source of its sentence, then re-check. output is the draft or
    letter as it was last checked: {"draft": ...} or {"letter": ...}."""
    try:
        response = requests.post(f"{API}/jobs/{job_id}/confirmations", timeout=60, json={
            **output, "sentence": sentence["text"], "word": word, "source": sentence["source"]})
    except requests.RequestException as exc:
        st.error(str(exc))
        return
    if response.ok:
        on_confirm()
    else:
        show_error(response)


JUDGE_LABELS = {
    "flagged": "• whole sentence: may not be backed by your sources, according to the judge "
               "model. It can be wrong",
    "checking": "… still checking with the judge model",
    "not_checked": "? not fully checked: no answer from the judge model",
}


@st.cache_resource
def judge_threads():
    return ThreadPoolExecutor(max_workers=4)


def request_judging(job_id, output):
    """The draft or letter with a judge status on every sentence, or None. Runs in a
    thread, so it must not use Streamlit."""
    try:
        # No limit on the answer: it takes as many model calls as there are sentences, and
        # the backend limits each and stops at the first that fails.
        response = requests.post(f"{API}/jobs/{job_id}/judge", json=output, timeout=(10, None))
        return response.json() if response.ok else None
    except (requests.RequestException, ValueError):
        return None


def all_sentences(output):
    passages = output.get("suggested_bullets", []) + output.get("paragraphs", [])
    return [s for p in passages for s in p.get("sentences", [])] + output.get("summary_sentences", [])


def judge_flagged(item):
    return any(s.get("judge") == "flagged" for s in item.get("sentences", []))


@st.fragment(run_every=2)
def wait_for_judge(future: Future, waiting):
    if future.done():
        st.rerun()
    st.info(f"Still checking {waiting} sentence(s) with the judge model. "
            "You can already review and edit; its flags will be added here.")


def judge_in_background(name):
    """Ask for the judge flags of the draft or letter in the session (name) and add them
    once they arrive. Returns it. It keeps its version, so edits and choices stay."""
    output = st.session_state[name]
    version = st.session_state.get(f"{name}_version", 0)
    waiting = sum(s.get("judge") == "checking" for s in all_sentences(output))
    if waiting:
        judging = st.session_state.get("judging_" + name)
        if not judging or judging[0] != version:
            judging = (version, judge_threads().submit(
                request_judging, st.session_state[f"{name}_job_id"], {name: output}))
            st.session_state["judging_" + name] = judging
        if not judging[1].done():
            wait_for_judge(judging[1], waiting)
            return output
        judged = judging[1].result()
        if judged is None:
            for sentence in all_sentences(output):
                if sentence.get("judge") == "checking":
                    sentence["judge"] = "not_checked"
        else:
            # Untick the bullets that only the judge flags. The others were unticked at the
            # start, and may have been ticked again since.
            for index, item in enumerate(judged.get("suggested_bullets", [])):
                before = output["suggested_bullets"][index]
                if judge_flagged(item) and not (
                        judge_flagged(before) or validation_messages(before.get("validation"))):
                    st.session_state[f"keep_{version}_{index}"] = False
            st.session_state[name] = output = judged
    unchecked = sum(s.get("judge") == "not_checked" for s in all_sentences(output))
    if unchecked:
        st.warning(f"Not fully checked: {unchecked} sentence(s) have no answer from the judge "
                   "model. It is turned off, not installed, or Ollama is not running. See "
                   "“Judge” in the README, then re-check.")
    return output


def show_sentences(sentences, key, job_id, output, on_confirm):
    """List the flagged sentences of a passage with their flags and source, and the source
    of the others. Used for the kinds of role whose drafts are checked by sentence."""
    for number, sentence in enumerate(sentences):
        source = sentence.get("source")
        origin = "no clear match in your sources"
        if source:
            record = f"E{source['record_id']}, " if source["type"] == "evidence" else ""
            employer = f"{source['employer']}: " if source["employer"] else ""
            origin = f"{record}{employer}{source['text']}"
        judge = sentence.get("judge")
        notes = [*map(flag_text, sentence["flags"])]
        if judge in JUDGE_LABELS:
            notes.append(JUDGE_LABELS[judge])
        if sentence["flags"] or judge == "flagged":
            st.warning(f"“{sentence['text']}”")
            # Plain text, so that symbols in a draft are not read as formatting.
            st.text("\n".join(notes) + f"\nClosest source: {origin}")
            for flag in sentence["flags"]:
                if flag["confirmable"] and st.button(
                        f"Confirm “{flag['word']}” for this source and re-check",
                        key=f"confirm_{key}_{number}_{flag['word']}",
                        help="Accepted whenever a draft rewrites this source, until you edit "
                             "the source. Manage confirmations in the Experience library tab."):
                    confirm_for_source(job_id, output, sentence, flag["word"], on_confirm)
        elif notes:
            st.text(f"“{sentence['text']}”\n{notes[0]}\nClosest source: {origin}")
        else:
            st.text(f"✓ “{sentence['text']}”\nClosest source: {origin}")
    confirmed = sorted({w for s in sentences for w in s["confirmed_words"]})
    if confirmed:
        st.caption("Confirmed by you: " + ", ".join(confirmed))


def split_words(value):
    return [t.strip() for t in value.split(",") if t.strip()]


def eval_case_form(job_id, key, draft=None, letter=None):
    """Save the current draft or letter as a private evaluation case."""
    output = "draft" if draft else "letter"
    with st.expander("Save as an evaluation case"):
        st.caption(
            f"Saves this job, your resume, your evidence and this {output} to "
            "evals/cases/private/ (ignored by git), with your name, contact details and "
            "company names replaced. Review the file before sharing it. Run it with "
            "`python -m evals.run_eval`, and tune the checks with "
            "`python -m evals.run_eval --recheck`."
        )
        with st.form(key):
            case_name = st.text_input("Case name", placeholder="e.g. platform-engineer-acme")
            forbidden = st.text_input(
                "Skills you must not be credited with (comma-separated)",
                help=f"The case fails if the {output} claims one of these without it being "
                     "flagged. A flag missed on one of these counts as a miss.",
            )
            allowed = st.text_input(
                "Flagged words that are accurate for you (comma-separated)",
                help="Words the checks flagged although they are true of your work. "
                     "Each one counts as a false flag when tuning the checks.",
            )
            expected_gaps = st.text_input(
                f"Gaps the {output} should report (comma-separated)",
                help="Single words, e.g. terraform. The case passes if any appears in the gaps.",
            )
            save_case = st.form_submit_button("Save case")
        if save_case:
            try:
                response = requests.post(
                    f"{API}/jobs/{job_id}/eval-case",
                    json={
                        "name": case_name.strip(), "draft": draft, "letter": letter,
                        "forbidden_terms": split_words(forbidden),
                        "allowed_terms": split_words(allowed),
                        "gap_terms": split_words(expected_gaps),
                    },
                    timeout=20,
                )
                if response.status_code == 201:
                    st.success(f"Saved {response.json()['path']}")
                    for warning in response.json().get("warnings", []):
                        st.warning(warning)
                else:
                    show_error(response)
            except requests.RequestException as exc:
                st.error(str(exc))


def retrieval_caption(retrieval):
    if retrieval.get("mode") == "semantic":
        st.caption(
            f"Used the {retrieval['used']} most relevant of {retrieval['considered']} "
            f"verified records (ranked with {retrieval['model']})."
        )
    elif retrieval:
        st.caption(f"Used all {retrieval.get('used', 0)} verified record(s).")
    if retrieval.get("note"):
        st.caption(retrieval["note"])


def letter_with_edits(letter, version):
    paragraphs = [
        {**item, "text": st.session_state.get(f"letter_p_{version}_{index}", item.get("text", ""))}
        for index, item in enumerate(letter.get("paragraphs", []))
    ]
    return {**letter, "paragraphs": paragraphs}


def recheck_letter(job_id, letter, version, action="recheck"):
    """Re-run the checks on the edited letter (action "recheck"), or lengthen it with
    unused source facts (action "expand", one model call), and show the result."""
    try:
        if action == "expand":
            with st.spinner("Lengthening with your local Ollama model..."):
                response = requests.post(
                    f"{API}/jobs/{job_id}/cover-letter/expand",
                    json={"letter": letter_with_edits(letter, version)}, timeout=LLM_TIMEOUT,
                )
        else:
            response = requests.post(
                f"{API}/jobs/{job_id}/cover-letter/recheck",
                json={"letter": letter_with_edits(letter, version)}, timeout=30,
            )
    except requests.RequestException as exc:
        st.error(str(exc))
        return
    if not response.ok:
        show_error(response)
        return
    st.session_state["letter"] = response.json()
    st.session_state["letter_version"] = version + 1
    st.session_state.pop("letter_file", None)
    st.rerun()


# Kinds of role whose letters are written from facts the user chooses.
CHOSEN_FACT_KINDS = ("solutions_engineer", "data_analyst")


def reason_box(job):
    """The user's reason for changing role in the next letter for this job, or None when the
    saved one cannot be loaded. The box starts as the one saved for the job's kind of role,
    again after each letter. The saved one changes only when the user saves it."""
    kind = job["kind_of_role"]
    try:
        saved = api_get("/change-reasons")[kind]
    except requests.RequestException as exc:
        # No box, since an empty one would pass for a saved reason that is empty.
        st.error(f"Cannot load your saved reason for changing role: {exc}")
        return None
    reason = st.text_area(
        "Your reason for changing role (optional)", saved, max_chars=2000, height=100,
        key=f"reason_{job['id']}_{kind}_{st.session_state.get('letters_written', 0)}",
        help="Goes into the letter word for word, after the opening. It is your own "
             "statement, so it is not checked or sent to a model. Leave it empty to give "
             "no reason.")
    label = KIND_LABELS[kind]
    if st.button(f"Save this reason for the kind of role “{label}”",
                 disabled=reason.strip() == saved,
                 help="Offered for later letters of this kind of role. Without saving, "
                      "your edit is used for this letter only."):
        try:
            response = requests.put(f"{API}/change-reasons/{kind}", json={"reason": reason},
                                    timeout=20)
            if response.ok:
                st.rerun()
            show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    return reason


def write_letter(job_id, reason, facts=None, gaps=()):
    """Ask for a letter with the user's reason for changing role, from these facts if given,
    and keep it in the session."""
    try:
        with st.spinner("Writing with your local Ollama model..."):
            response = requests.post(
                f"{API}/jobs/{job_id}/cover-letter", timeout=LLM_TIMEOUT,
                json={"facts": facts, "reason": reason})
    except requests.RequestException as exc:
        st.error(str(exc))
        return
    if not response.ok:
        show_error(response)
        return
    letter = response.json()
    if gaps:  # found when the facts were suggested
        letter["gaps"] = gaps
    st.session_state["letter"] = letter
    st.session_state["letter_job_id"] = job_id
    st.session_state["letters_written"] = st.session_state.get("letters_written", 0) + 1
    st.session_state["letter_version"] = st.session_state.get("letter_version", 0) + 1
    st.session_state.pop("letter_file", None)


def fact_checkbox(fact, key):
    place = ", ".join(p for p in (fact["title"], fact["employer"]) if p)
    if fact["study"]:
        place = " · ".join(p for p in ("study or unpaid", place) if p)
    record = f"E{fact['record_id']} · " if fact["record_id"] is not None else ""
    ticked = st.checkbox(f"{record}{place or 'no employer given'}", value=fact["suggested"], key=key)
    # Plain text, so that symbols in a source are not read as formatting.
    st.text(fact["text"])
    return ticked


def choose_letter_facts(job_id, reason):
    """Suggest the facts for a letter, let the user change the choice, then write it."""
    if st.button("Suggest facts for the letter", type="primary"):
        try:
            with st.spinner("Choosing with your local Ollama model..."):
                response = requests.post(f"{API}/jobs/{job_id}/cover-letter/facts",
                                         timeout=LLM_TIMEOUT)
            if response.ok:
                st.session_state["letter_facts"] = {**response.json(), "job_id": job_id}
                st.session_state["letter_facts_version"] = (
                    st.session_state.get("letter_facts_version", 0) + 1)
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    suggestion = st.session_state.get("letter_facts")
    if not suggestion or suggestion["job_id"] != job_id:
        return
    version = st.session_state["letter_facts_version"]
    least, most = suggestion["min"], suggestion["max"]
    st.caption(f"Tick {least} to {most} facts. Study and unpaid work comes on top. "
               "The letter is written from the ticked facts only.")
    kept = []
    columns = st.columns(2)
    for column, title, suggested in zip(
            columns, ("Suggested", "Your other facts"), (True, False)):
        with column:
            st.markdown(f"**{title}**")
            for index, fact in enumerate(suggestion["facts"]):
                if fact["suggested"] == suggested and fact_checkbox(
                        fact, f"letter_fact_{version}_{index}"):
                    kept.append(fact)
    if suggestion["gaps"]:
        with st.expander("Requirements your sources do not show"):
            for gap in suggestion["gaps"]:
                st.text(gap)
    count = sum(not fact["study"] for fact in kept)
    enough = least <= count <= most
    st.caption(f"{count} fact(s) ticked, plus {len(kept) - count} from study or unpaid work."
               + ("" if enough else f" Tick {least} to {most} to write the letter."))
    if st.button("Write letter from ticked facts", type="primary", disabled=not enough):
        write_letter(job_id, reason, [
            {key: fact[key] for key in ("record_id", "text", "employer")} for fact in kept
        ], suggestion["gaps"])


def draft_with_edits(draft, version):
    """The draft with the user's current edits to summary, bullets and placement."""
    edited = {**draft, "summary": st.session_state.get(f"summary_{version}", draft.get("summary", ""))}
    edited["suggested_bullets"] = []
    for index, item in enumerate(draft.get("suggested_bullets", [])):
        edited["suggested_bullets"].append({
            **item,
            "proposed_bullet": st.session_state.get(
                f"bullet_{version}_{index}", item.get("proposed_bullet", "")),
            "suggested_position_id": st.session_state.get(
                f"position_{version}_{index}", item.get("suggested_position_id")),
        })
    return edited


def recheck_draft(job_id, draft, version):
    """Re-run the evidence checks on the edited draft and show the result."""
    try:
        response = requests.post(
            f"{API}/jobs/{job_id}/recheck", json={"draft": draft_with_edits(draft, version)},
            timeout=30,
        )
    except requests.RequestException as exc:
        st.error(str(exc))
        return
    if not response.ok:
        show_error(response)
        return
    st.session_state["draft"] = response.json()
    st.session_state["draft_version"] = version + 1
    st.session_state.pop("export_file", None)
    st.rerun()


def save_kind(job_id, key, current):
    """Save the kind of role just picked in the widget with this key. If that fails, the
    widget goes back to the current kind, so it never shows one that is not saved."""
    try:
        response = requests.patch(
            f"{API}/jobs/{job_id}", json={"kind_of_role": st.session_state[key]}, timeout=20)
        if response.ok:
            return
        show_error(response)
    except requests.RequestException as exc:
        st.error(str(exc))
    st.session_state[key] = current


def kind_picker(job, place):
    """Show the job's kind of role and save a new choice at once."""
    kinds = list(KIND_LABELS)
    current = job.get("kind_of_role")
    # The saved kind is part of the key, so a change made in one tab shows in the others.
    key = f"kind_{place}_{job['id']}_{current}"
    st.selectbox(
        "Kind of role", kinds, index=kinds.index(current) if current in kinds else None,
        format_func=KIND_LABELS.get, placeholder="Choose the kind of role", key=key,
        on_change=save_kind, args=(job["id"], key, current),
    )


def ready_to_draft(job, place):
    """Whether a draft can be generated for the selected job; asks for its kind of role
    when it has none."""
    if not job:
        return False
    if job.get("kind_of_role"):
        return True
    st.info(f"Choose the kind of role for job #{job['id']} ({job['title']}) before drafting.")
    kind_picker(job, place)
    return False


def api_get(path):
    response = requests.get(f"{API}{path}", timeout=20)
    response.raise_for_status()
    return response.json()

with st.sidebar:
    st.write("Backend:", API)
    if st.button("Check backend and Ollama"):
        try:
            st.json(requests.get(f"{API}/health", timeout=LLM_TIMEOUT).json())
        except requests.RequestException as exc:
            st.error(str(exc))

resume_tab, experience_tab, job_tab, draft_tab, letter_tab = st.tabs(
    ["1. Master resume", "2. Experience library", "3. Job description", "4. Tailored draft",
     "5. Cover letter"]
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
                if payload.get("ocr_pages"):
                    st.info(
                        f"{payload['ocr_pages']} page(s) were scanned images and were read with OCR. "
                        "Check the extracted text below for recognition errors."
                    )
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

    st.divider()
    st.subheader("Profile and work history")
    st.caption(
        "Used by the Classic and Compact export templates for your contact details, "
        "positions and education."
    )
    try:
        profile = api_get("/profile")
        positions = api_get("/positions")
    except requests.RequestException:
        profile, positions = None, []
        st.warning("Cannot load profile. Make sure the FastAPI backend is running.")

    if profile is not None and st.session_state.get("resume_text"):
        if st.button("Pre-fill from imported resume",
                     help="Reads your latest resume with the local model. Nothing is saved until you apply."):
            try:
                with st.spinner("Reading your resume with your local Ollama model..."):
                    response = requests.post(f"{API}/resume/extract-profile", timeout=LLM_TIMEOUT)
                if response.ok:
                    st.session_state["profile_proposal"] = response.json()
                else:
                    show_error(response)
            except requests.RequestException as exc:
                st.error(str(exc))
        proposal = st.session_state.get("profile_proposal")
        if proposal:
            with st.container(border=True):
                st.markdown("**Proposed from your resume**")
                proposed = proposal["profile"]
                for label, field in (("Name", "full_name"), ("Headline", "headline"),
                                     ("Email", "email"), ("Phone", "phone"),
                                     ("Location", "location")):
                    if proposed.get(field):
                        st.write(f"{label}: {proposed[field]}")
                if proposed.get("links"):
                    st.write("Links: " + ", ".join(proposed["links"]))
                if proposed.get("education"):
                    st.write("Education: " + proposed["education"].replace("\n", "; "))
                if proposal["positions"]:
                    st.dataframe(
                        [{k: p[k] for k in ("title", "company", "location", "start_date", "end_date")}
                         for p in proposal["positions"]],
                        hide_index=True, width="stretch",
                    )
                if proposal.get("dropped"):
                    st.warning(
                        "Not found in your resume text, so left out: " + "; ".join(proposal["dropped"])
                    )
                st.caption("Applying fills only empty profile fields and adds positions you have not saved yet.")
                apply_col, discard_col = st.columns(2)
                with apply_col:
                    if st.button("Apply", type="primary"):
                        response = requests.post(
                            f"{API}/profile/import",
                            json={"profile": proposed, "positions": proposal["positions"]},
                            timeout=20,
                        )
                        if response.ok:
                            st.session_state.pop("profile_proposal", None)
                            st.success(f"Profile updated; {response.json()['positions_added']} position(s) added.")
                            st.rerun()
                        else:
                            show_error(response)
                with discard_col:
                    if st.button("Discard"):
                        st.session_state.pop("profile_proposal", None)
                        st.rerun()

    if profile is not None:
        with st.form("profile_form"):
            name_col, headline_col = st.columns(2)
            with name_col:
                p_name = st.text_input("Full name", profile["full_name"])
            with headline_col:
                p_headline = st.text_input("Headline", profile["headline"],
                                           placeholder="e.g. Backend & Applied AI Engineer")
            c1, c2, c3 = st.columns(3)
            with c1:
                p_email = st.text_input("Email", profile["email"])
            with c2:
                p_phone = st.text_input("Phone", profile["phone"])
            with c3:
                p_location = st.text_input("Location", profile["location"])
            p_links = st.text_area("Links (one per line)", "\n".join(profile["links"]), height=80)
            p_education = st.text_area(
                "Education (one entry per line)", profile["education"], height=80,
                placeholder="e.g. BSc Computer Science, University Name, 2020"
            )
            save_profile = st.form_submit_button("Save profile")
        if save_profile:
            payload = {
                "full_name": p_name, "headline": p_headline, "email": p_email,
                "phone": p_phone, "location": p_location,
                "links": [line.strip() for line in p_links.splitlines() if line.strip()],
                "education": p_education,
            }
            try:
                response = requests.put(f"{API}/profile", json=payload, timeout=20)
                if response.ok:
                    st.success("Profile saved.")
                    st.rerun()
                else:
                    show_error(response)
            except requests.RequestException as exc:
                st.error(str(exc))

        st.markdown("#### Positions")
        st.caption("Listed in the export by order (lowest first). Put your current role first.")

        def position_form(key, position=None):
            position = position or {}
            with st.form(key):
                f1, f2 = st.columns(2)
                with f1:
                    title_value = st.text_input("Job title", position.get("title", ""))
                    location_value = st.text_input("Location", position.get("location", ""))
                    start_value = st.text_input("Start date", position.get("start_date", ""),
                                                placeholder="e.g. Jun 2022")
                with f2:
                    company_value = st.text_input("Company", position.get("company", ""))
                    order_value = st.number_input("Order", value=int(position.get("sort_order", 0)),
                                                  step=1)
                    end_value = st.text_input("End date", position.get("end_date", ""),
                                              placeholder="e.g. Present")
                submitted_form = st.form_submit_button("Save position")
            payload = {
                "title": title_value, "company": company_value, "location": location_value,
                "start_date": start_value, "end_date": end_value, "sort_order": int(order_value),
            }
            return submitted_form, payload

        for position in positions:
            dates = " – ".join(d for d in (position["start_date"], position["end_date"]) if d)
            with st.expander(f"{position['title']}, {position['company']}" + (f" ({dates})" if dates else "")):
                saved, payload = position_form(f"position_{position['id']}", position)
                if saved:
                    response = requests.put(f"{API}/positions/{position['id']}", json=payload, timeout=20)
                    if response.ok:
                        st.rerun()
                    else:
                        show_error(response)
                if st.button("Delete position", key=f"delete_position_{position['id']}"):
                    response = requests.delete(f"{API}/positions/{position['id']}", timeout=20)
                    if response.status_code == 204:
                        st.rerun()
                    else:
                        show_error(response)

        with st.expander("Add a position", expanded=not positions):
            added, payload = position_form("new_position")
            if added:
                response = requests.post(f"{API}/positions", json=payload, timeout=20)
                if response.status_code == 201:
                    st.success("Position added.")
                    st.rerun()
                else:
                    show_error(response)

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
            label = (
                f"{'✓' if item['verified'] else '○'} "
                f"{item['category']} — {item['project'] or item['company'] or 'Experience'}"
            )
            with st.expander(label):
                editing_key = f"editing_{item['id']}"
                if st.session_state.get(editing_key):
                    # Edit form pre-populated with current values
                    with st.form(f"edit_form_{item['id']}"):
                        e_category = st.selectbox(
                            "Experience category", CATEGORIES,
                            index=CATEGORIES.index(item["category"]) if item["category"] in CATEGORIES else len(CATEGORIES) - 1
                        )
                        e_company = st.text_input("Company", value=item["company"])
                        e_project = st.text_input("Project / product", value=item["project"])
                        e_role = st.text_input("Your role", value=item["role"])
                        col1, col2 = st.columns(2)
                        with col1:
                            e_start = st.text_input("Start date", value=item["start_date"])
                        with col2:
                            e_end = st.text_input("End date", value=item["end_date"])
                        e_content = st.text_area(
                            "Achievement / responsibility (facts only)",
                            value=item["content"], height=130
                        )
                        e_skills = st.text_input(
                            "Skills / technologies (comma-separated)",
                            value=", ".join(item["skills"])
                        )
                        e_note = st.text_input("Evidence note", value=item["evidence_note"])
                        e_verified = st.checkbox("I have verified these details", value=item["verified"])
                        save_col, cancel_col = st.columns(2)
                        with save_col:
                            save_edit = st.form_submit_button("Save changes", type="primary")
                        with cancel_col:
                            cancel_edit = st.form_submit_button("Cancel")
                    if save_edit:
                        payload = {
                            "category": e_category, "company": e_company,
                            "project": e_project, "role": e_role,
                            "start_date": e_start, "end_date": e_end,
                            "content": e_content,
                            "skills": [s.strip() for s in e_skills.split(",") if s.strip()],
                            "evidence_note": e_note, "verified": e_verified
                        }
                        try:
                            resp = requests.put(f"{API}/experience/{item['id']}", json=payload, timeout=20)
                            if resp.ok:
                                st.session_state[editing_key] = False
                                st.success("Record updated.")
                                st.rerun()
                            else:
                                show_error(resp)
                        except requests.RequestException as exc:
                            st.error(str(exc))
                    if cancel_edit:
                        st.session_state[editing_key] = False
                        st.rerun()
                else:
                    # Read-only view
                    st.write(item["content"])
                    st.caption(
                        f"Company: {item['company'] or '—'} · Role: {item['role'] or '—'} · "
                        f"Dates: {(item['start_date'] or '—')} – {(item['end_date'] or '—')}"
                    )
                    st.write("Skills:", ", ".join(item["skills"]) or "—")
                    if item["evidence_note"]:
                        st.caption("Evidence note: " + item["evidence_note"])
                    st.caption("Verification: " + ("Verified" if item["verified"] else "Not verified"))
                    act_col1, act_col2 = st.columns(2)
                    with act_col1:
                        if st.button("Edit record", key=f"edit_btn_{item['id']}"):
                            st.session_state[editing_key] = True
                            st.rerun()
                    with act_col2:
                        if st.button("Delete record", key=f"delete_exp_{item['id']}"):
                            try:
                                response = requests.delete(f"{API}/experience/{item['id']}", timeout=20)
                                if response.status_code == 204:
                                    st.success("Record deleted.")
                                    st.rerun()
                                else:
                                    show_error(response)
                            except requests.RequestException as exc:
                                st.error(str(exc))

    st.markdown("#### Add an experience record")
    with st.form("experience_form", clear_on_submit=True):
        category = st.selectbox("Experience category", CATEGORIES)
        company = st.text_input("Company")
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

    st.markdown("#### Confirmed wording")
    st.caption(
        "Solutions engineer and data analyst jobs: words you confirmed for one source. "
        "Each is accepted whenever a draft rewrites that source, until its text changes."
    )
    try:
        confirmations = api_get("/confirmations")
    except requests.RequestException:
        confirmations = []
    if not confirmations:
        st.caption("None yet.")
    for confirmation in confirmations:
        source = confirmation["source"]
        text_col, remove_col = st.columns([4, 1])
        with text_col:
            record = f"E{source['record_id']}, " if source["type"] == "evidence" else ""
            employer = f"{source['employer']}: " if source["employer"] else ""
            lapsed = "" if confirmation["applies"] else (
                "\nNo longer applies: this source was changed or removed.")
            st.text(f"{confirmation['word']} — {record}{employer}{source['text']}{lapsed}")
        with remove_col:
            if st.button("Remove", key=f"remove_confirmation_{confirmation['id']}"):
                response = requests.delete(f"{API}/confirmations/{confirmation['id']}", timeout=20)
                if response.status_code == 204:
                    st.rerun()
                else:
                    show_error(response)
    st.caption(
        "Other jobs: words you confirmed for all your work. They are not flagged again in "
        "those jobs. Remove one to have it checked again."
    )
    try:
        accepted_terms = api_get("/accepted-terms")
    except requests.RequestException:
        accepted_terms = []
    if not accepted_terms:
        st.caption("None yet.")
    for term in accepted_terms:
        term_col, remove_col = st.columns([4, 1])
        with term_col:
            st.write(
                f"**{term['word']}** ({FLAG_LABELS.get(term['kind'], term['kind'])})"
                + (f" — {term['note']}" if term["note"] else "")
            )
        with remove_col:
            if st.button("Remove", key=f"remove_term_{term['id']}"):
                response = requests.delete(f"{API}/accepted-terms/{term['id']}", timeout=20)
                if response.status_code == 204:
                    st.rerun()
                else:
                    show_error(response)

with job_tab:
    st.subheader("Add a target opportunity")
    with st.form("job_form"):
        title = st.text_input("Job title", "Applied AI Engineer")
        company = st.text_input("Company (optional)")
        kind = st.selectbox("Kind of role", list(KIND_LABELS), index=None,
                            format_func=KIND_LABELS.get, placeholder="Choose the kind of role",
                            help="You are asked for this before drafting if you leave it empty.")
        description = st.text_area("Paste the full job description", height=280)
        save = st.form_submit_button("Save job description")
    if save:
        try:
            response = requests.post(
                f"{API}/jobs",
                json={"title": title, "company": company, "description": description,
                      "kind_of_role": kind},
                timeout=20
            )
            if response.ok:
                st.session_state["job_id"] = response.json()["id"]
                st.success(f"Saved job #{response.json()['id']}")
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    jobs, selected_job = [], None
    try:
        jobs = api_get("/jobs")
        if jobs:
            labels = {
                f"#{j['id']} — {j['title']} ({j['company']})": j["id"] for j in jobs
            }
            selected = st.selectbox("Saved jobs", list(labels))
            st.session_state["job_id"] = labels[selected]
            selected_job = next(j for j in jobs if j["id"] == labels[selected])
            kind_picker(selected_job, "job")
            if st.button("Delete selected job"):
                response = requests.delete(
                    f"{API}/jobs/{st.session_state['job_id']}", timeout=20
                )
                if response.status_code == 204:
                    for key in ("job_id", "analysis"):
                        st.session_state.pop(key, None)
                    st.success("Job deleted.")
                    st.rerun()
                else:
                    show_error(response)
            if st.button("Analyze requirements"):
                response = requests.post(
                    f"{API}/jobs/{st.session_state['job_id']}/analyze", timeout=LLM_TIMEOUT
                )
                if response.ok:
                    st.session_state["analysis"] = response.json()
                else:
                    show_error(response)
            analysis = st.session_state.get("analysis")
            if analysis:
                if analysis.get("role_summary"):
                    st.markdown("**Role summary**")
                    st.write(analysis["role_summary"])

                requirements = analysis.get("requirements", [])
                if requirements:
                    st.markdown("**Requirements**")
                    importance_color = {
                        "must-have": ":red[must-have]",
                        "important": ":orange[important]",
                        "nice-to-have": ":green[nice-to-have]",
                    }
                    for req in requirements:
                        level = req.get("importance", "").lower()
                        badge = importance_color.get(level, level)
                        keywords = ", ".join(req.get("keywords", []))
                        st.markdown(
                            f"- {badge} &nbsp; **{req.get('requirement', '')}**"
                            + (f" `{keywords}`" if keywords else "")
                        )

                baseline = analysis.get("baseline_match", {})
                if baseline:
                    overlap = baseline.get("keyword_overlap", 0)
                    st.markdown("**Keyword overlap with your resume**")
                    st.progress(overlap / 100, text=f"{overlap}% match")
                    gaps = baseline.get("potential_gaps", [])
                    if gaps:
                        st.caption("Missing keywords: " + ", ".join(gaps[:20]))
    except requests.RequestException:
        st.info("Start the backend to load saved jobs.")

with draft_tab:
    st.subheader("Generate a tailored draft")
    can_draft = ready_to_draft(selected_job, "draft")
    if st.button("Generate draft", type="primary", disabled=not can_draft):
        try:
            with st.spinner("Generating with your local Ollama model..."):
                response = requests.post(
                    f"{API}/jobs/{st.session_state['job_id']}/tailor", timeout=LLM_TIMEOUT
                )
            if response.ok:
                st.session_state["draft"] = response.json()
                st.session_state["draft_job_id"] = st.session_state["job_id"]
                # A new version number gives the review widgets fresh keys, so
                # choices made on a previous draft do not carry over.
                st.session_state["draft_version"] = st.session_state.get("draft_version", 0) + 1
                st.session_state.pop("export_file", None)
            else:
                show_error(response)
        except requests.RequestException as exc:
            st.error(str(exc))
    draft = st.session_state.get("draft")
    if draft:
        version = st.session_state.get("draft_version", 0)
        draft_job_id = st.session_state.get("draft_job_id")
        if draft_job_id != st.session_state.get("job_id"):
            st.info(f"This draft was generated for job #{draft_job_id}. Generate again for the selected job.")
        st.warning("Review every statement. The model can still make mistakes.")
        draft = judge_in_background("draft")
        retrieval_caption(draft.get("retrieval") or {})
        stats = draft.get("validation_summary")
        if stats and stats.get("bullets_needing_review"):
            st.error(
                f"{stats['bullets_needing_review']} of {stats['bullets']} bullet(s) contain claims "
                "the checks could not trace to your sources. They are unticked below."
            )
        evidence_index = draft.get("evidence_index", {})
        try:
            draft_positions = api_get("/positions")
        except requests.RequestException:
            draft_positions = []
        position_labels = {None: "Selected highlights"}
        position_labels.update({p["id"]: f"{p['title']}, {p['company']}" for p in draft_positions})

        st.markdown("### Proposed summary")
        include_summary = st.checkbox("Include summary in export", value=True, key=f"inc_summary_{version}")
        if "summary_sentences" in draft:
            show_sentences(draft["summary_sentences"], f"summary_{version}",
                           draft_job_id, {"draft": draft},
                           lambda: recheck_draft(draft_job_id, draft, version))
        else:
            for message in validation_messages(draft.get("summary_validation")):
                st.warning(message)
        summary = st.text_area(
            "Summary (edit before exporting)", draft.get("summary", ""),
            height=120, key=f"summary_{version}"
        )

        st.markdown("### Suggested bullets")
        st.caption("Tick the bullets you want to keep and edit their wording before exporting.")
        accepted_bullets = []
        for index, item in enumerate(draft.get("suggested_bullets", [])):
            bullet = item.get("proposed_bullet", "")
            messages = validation_messages(item.get("validation"))
            flagged = bool(messages) or judge_flagged(item)
            keep = st.checkbox(
                ("⚠️ " if flagged else "") + bullet[:140] + ("…" if len(bullet) > 140 else ""),
                value=not flagged, key=f"keep_{version}_{index}"
            )
            with st.expander("Review and edit", expanded=flagged):
                if "sentences" in item:
                    show_sentences(item["sentences"], f"{version}_{index}",
                                   draft_job_id, {"draft": draft},
                                   lambda: recheck_draft(draft_job_id, draft, version))
                else:
                    for message in messages:
                        st.warning(message)
                    confirm_words(
                        item.get("validation") or {}, f"{version}_{index}",
                        lambda: recheck_draft(draft_job_id, draft, version),
                    )
                st.write("**Original context:**", item.get("original_context", ""))
                st.write("**Evidence used:**", item.get("evidence_used", ""))
                cited = item.get("evidence_ids", [])
                st.write(
                    "**Cited records:**",
                    ", ".join(
                        f"E{i} ({evidence_index.get(str(i), 'not supplied')})" for i in cited
                    ) or "none (resume only)"
                )
                edited = st.text_area(
                    "Bullet text", bullet, height=90, key=f"bullet_{version}_{index}"
                )
                st.code(edited, language=None)
                suggested = item.get("suggested_position_id")
                options = list(position_labels)
                placed = st.selectbox(
                    "Place under", options,
                    index=options.index(suggested) if suggested in options else 0,
                    format_func=position_labels.get, key=f"position_{version}_{index}",
                    help="Used by the Classic and Compact templates."
                )
            if keep and edited.strip():
                accepted_bullets.append({"text": edited.strip(), "position_id": placed})

        gaps = draft.get("gaps", [])
        if gaps:
            st.markdown("### Gaps to investigate")
            for gap in gaps:
                st.warning(gap)

        keywords = draft.get("keywords_to_consider", [])
        selected_keywords = []
        if keywords:
            st.markdown("### Supported keywords")
            selected_keywords = st.multiselect(
                "Keywords to list under Skills in the export",
                keywords, default=keywords, key=f"keywords_{version}"
            )

        if st.button("Re-check edited text",
                     help="Runs the evidence checks again on your edited summary and bullets. "
                          "Does not call the model."):
            recheck_draft(draft_job_id, draft, version)

        st.markdown("### Export")
        total = len(draft.get("suggested_bullets", []))
        st.caption(f"{len(accepted_bullets)} of {total} bullet(s) selected.")
        template_labels = {
            "classic": "Classic: contact, summary, experience, skills, education",
            "compact": "Compact: smaller type, skills before experience",
            "highlights": "Highlights only: tailored summary, bullets and skills",
        }
        t_col, c_col = st.columns([3, 1])
        with t_col:
            template = st.selectbox("Template", list(template_labels), format_func=template_labels.get)
        with c_col:
            include_contact = st.checkbox("Include contact details", value=True)
        if template != "highlights" and not draft_positions:
            st.caption("Add positions in the Master resume tab to include your work history.")
        if st.button("Build DOCX", disabled=not draft_job_id):
            payload = {
                "summary": summary if include_summary else "",
                "bullets": accepted_bullets,
                "keywords": selected_keywords,
                "template": template,
                "include_contact": include_contact,
            }
            try:
                response = requests.post(
                    f"{API}/jobs/{draft_job_id}/export", json=payload, timeout=60
                )
                if response.ok:
                    disposition = response.headers.get("content-disposition", "")
                    match = re.search(r'filename="([^"]+)"', disposition)
                    st.session_state["export_file"] = (
                        match.group(1) if match else "tailored-resume.docx",
                        response.content,
                    )
                else:
                    show_error(response)
            except requests.RequestException as exc:
                st.error(str(exc))
        export_file = st.session_state.get("export_file")
        if export_file:
            st.download_button(
                "Download DOCX", data=export_file[1], file_name=export_file[0],
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
            )

        eval_case_form(draft_job_id, f"eval_case_{version}", draft=draft)

with letter_tab:
    st.subheader("Draft a cover letter")
    st.caption(
        "Written from your resume and verified evidence for the selected job, with the same "
        "checks as resume drafts. The greeting, closing and contact details are added at export."
    )
    can_write = ready_to_draft(selected_job, "letter")
    reason = reason_box(selected_job) if can_write else None
    can_write = reason is not None
    if can_write and selected_job["kind_of_role"] in CHOSEN_FACT_KINDS:
        choose_letter_facts(selected_job["id"], reason)
    elif st.button("Generate cover letter", type="primary", disabled=not can_write):
        write_letter(st.session_state["job_id"], reason)
    letter = st.session_state.get("letter")
    if letter:
        version = st.session_state.get("letter_version", 0)
        letter_job_id = st.session_state.get("letter_job_id")
        if letter_job_id != st.session_state.get("job_id"):
            st.info(f"This letter was written for job #{letter_job_id}. Generate again for the selected job.")
        st.warning("Review every statement. The model can still make mistakes.")
        letter = judge_in_background("letter")
        retrieval_caption(letter.get("retrieval") or {})
        stats = letter.get("validation_summary") or {}
        if stats.get("paragraphs_needing_review"):
            st.error(
                f"{stats['paragraphs_needing_review']} of {stats['paragraphs']} paragraph(s) "
                "contain claims the checks could not trace to your sources."
            )
        length = letter.get("length") or {}
        if length:
            target = f"{length.get('min')}–{length.get('max')} words"
            if length.get("expanded_from"):
                st.caption(f"Lengthened from {length['expanded_from']} to {length['words']} "
                           "words with source facts the first draft did not use. Check the "
                           "added sentences like the rest.")
            if length.get("can_lengthen") is False:
                st.caption(f"{length['words']} words without the opening, the closing and your "
                           f"reason for changing role; the target is {target}.")
            elif length.get("short"):
                st.info(f"This letter has {length['words']} words; the target is {target}. "
                        "Use \"Lengthen letter\" below to add unused facts from your sources, "
                        "or add your own.")
            elif length.get("long"):
                st.info(f"This letter has {length['words']} words; the target is {target}.")
            if length.get("expand_note"):
                st.caption(length["expand_note"])
        evidence_index = letter.get("evidence_index", {})
        for index, item in enumerate(letter.get("paragraphs", [])):
            messages = validation_messages(item.get("validation"))
            # The label ignores judge flags: a new label could reset the box and lose edits.
            part = {"opening": " (opening)", "closing": " (closing)",
                    "reason": " (your reason for changing role)"}.get(item.get("part"), "")
            st.text_area(
                ("⚠️ " if messages else "") + f"Paragraph {index + 1}{part}", item.get("text", ""),
                height=140, key=f"letter_p_{version}_{index}",
            )
            if item.get("part") == "reason":
                st.caption("Your own words, not checked. An edit here changes this letter only.")
                continue
            if "sentences" in item:
                show_sentences(item["sentences"], f"letter_{version}_{index}",
                               letter_job_id, {"letter": letter},
                               lambda: recheck_letter(letter_job_id, letter, version))
            else:
                for message in messages:
                    st.warning(message)
                confirm_words(
                    item.get("validation") or {}, f"letter_{version}_{index}",
                    lambda: recheck_letter(letter_job_id, letter, version),
                )
            cited = item.get("evidence_ids", [])
            st.caption("Cited records: " + (", ".join(
                f"E{i} ({evidence_index.get(str(i), 'not supplied')})" for i in cited
            ) or "none (resume only)"))

        if letter.get("gaps"):
            st.markdown("### Gaps to investigate")
            for gap in letter["gaps"]:
                st.warning(gap)

        if st.button("Re-check edited letter",
                     help="Runs the evidence checks again on your edited paragraphs. "
                          "Does not call the model."):
            recheck_letter(letter_job_id, letter, version)
        # Lengthening is drafting too, so it needs the kind of role of the letter's job.
        letter_job = next((j for j in jobs if j["id"] == letter_job_id), None)
        if length.get("short") and length.get("can_lengthen", True) and st.button(
                "Lengthen letter", disabled=not (letter_job or {}).get("kind_of_role"),
                help="Asks the model to add facts from your resume and evidence that the "
                     "letter does not use yet, keeping your edits. The result is checked again."):
            recheck_letter(letter_job_id, letter, version, action="expand")

        eval_case_form(letter_job_id, f"eval_letter_{version}",
                       letter=letter_with_edits(letter, version))

        st.markdown("### Export")
        g_col, c_col, i_col = st.columns([2, 2, 1])
        with g_col:
            greeting = st.text_input("Greeting", "Dear Hiring Manager,")
        with c_col:
            closing = st.text_input("Closing", "Sincerely,")
        with i_col:
            letter_contact = st.checkbox("Include contact details", value=True,
                                         key="letter_contact")
        edited = letter_with_edits(letter, version)["paragraphs"]
        if st.button("Build cover letter DOCX", disabled=not letter_job_id):
            try:
                response = requests.post(
                    f"{API}/jobs/{letter_job_id}/cover-letter/export",
                    json={"paragraphs": [p["text"] for p in edited], "greeting": greeting,
                          "closing": closing, "include_contact": letter_contact},
                    timeout=60,
                )
                if response.ok:
                    disposition = response.headers.get("content-disposition", "")
                    match = re.search(r'filename="([^"]+)"', disposition)
                    st.session_state["letter_file"] = (
                        match.group(1) if match else "cover-letter.docx", response.content,
                    )
                else:
                    show_error(response)
            except requests.RequestException as exc:
                st.error(str(exc))
        letter_file = st.session_state.get("letter_file")
        if letter_file:
            st.download_button(
                "Download cover letter", data=letter_file[1], file_name=letter_file[0],
                mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                type="primary",
            )
