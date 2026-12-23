"""PROTOTYPE - throwaway, never merge. Ticket #37.

Question: how should the draft tab show flags and collect confirmations?
Three layouts, switchable with ?variant=A|B|C or the bar at the bottom:
  A  Inline       flags and actions under each sentence, like today's tab
  B  One by one   a guided review: headline, then one flagged sentence at a time, then export
  C  Side panel   the draft reads as a document; the selected sentence opens beside it

Verdict: C, plus a "Next flag" button (not built here). Full answer in ticket #37.

Fictional candidate, fake checks, everything in memory. No backend, no Ollama.
Run: streamlit run frontend/prototype_draft_flags.py
"""
import re
import time

import streamlit as st

st.set_page_config(page_title="PROTOTYPE: draft flags", page_icon="🧪", layout="wide")

NW, HC, STUDY = "Northwind Parcel", "Harbor Clinic Systems", "Study"
TITLES = {NW: "Software Engineer", HC: "Junior Developer"}
FACTS = {
    "F0": (NW, "Software Engineer with 4 years of experience."),
    "F1": (NW, "Explained the tracking API to partner teams and answered their integration questions."),
    "F2": (NW, "Wrote SQL queries to check inventory counts across 3 warehouses."),
    "F3": (NW, "Took part in moving the billing service to PostgreSQL."),
    "F4": (NW, "Built a Python script that loads daily order files."),
    "F5": (HC, "Fixed bugs in the appointment booking page."),
    "F6": (HC, "Wrote help pages for clinic staff."),
    "F7": (STUDY, "Coursework: built a churn dashboard in Tableau."),
    "F8": (HC, "Tested releases before each monthly update."),
    "F9": (NW, "Joined the on-call rota for the tracking service."),
}
# id: (section, fact, text)
RESUME = {
    "S1": ("Summary", "F0", "Software Engineer with 4 years of experience."),
    "S2": ("Summary", "F2", "Analyzed inventory counts in SQL across 3 warehouses."),
    "S3": (NW, "F1", "Presented the tracking API to partner teams and answered their integration questions."),
    "S4": (NW, "F1", "Ran technical discovery with partner teams for the tracking API."),
    "S5": (NW, "F3", "Ran the move of the billing service to PostgreSQL."),
    "S6": (NW, "F4", "Built a complex Python script that loads daily order files."),
    "S7": (NW, "F2", "Analyzed inventory counts with SQL queries across 5 warehouses."),
    "S8": (HC, "F5", "Investigated and fixed bugs in the appointment booking page."),
    "S9": (STUDY, "F7", "Built a churn dashboard in Tableau."),
}
LETTER_TEXT = {
    "F1": "I explained the tracking API to partner teams and answered their integration questions.",
    "F2": "I analyzed inventory counts in SQL across 3 warehouses.",
    "F3": "I ran the move of the billing service to PostgreSQL.",
    "F4": "I built a Python script that loads daily order files.",
    "F5": "I fixed bugs in the appointment booking page.",
    "F6": "I wrote help pages for clinic staff.",
    "F7": "In my coursework, I built a churn dashboard in Tableau.",
    "F8": "I tested releases before each monthly update.",
    "F9": "I joined the on-call rota for the tracking service.",
}
SUGGESTED = ["F1", "F2", "F5", "F6", "F7"]
OPENING = ("I am applying for the Data Analyst role at Example Goods. I am a Software Engineer "
           "with 4 years of experience.")
CLOSING = "I would welcome the chance to talk about the role."
OLD_WORDS = ["investigated", "optimized"]
PRACTICE = ["technical discovery", "a/b testing", "stakeholder management"]
SCOPE = ["led", "owned", "managed", "designed"]
INFLATING = ["complex", "robust", "proven", "adept"]
BORDERLINE = ["analyzed", "investigated", "optimized"]
VARIANTS = {"A": "A · Inline", "B": "B · One by one", "C": "C · Side panel"}

S = st.session_state
if "facts" not in S:
    S.facts = {k: v[1] for k, v in FACTS.items()}
    S.resume = {k: {"id": k, "section": v[0], "fact": v[1], "text": v[2],
                    "ready": time.time() + 8} for k, v in RESUME.items()}
    S.letter = None
    S.word_ok = []       # {"word", "fact", "source"}: one word for one source fact
    S.sentence_ok = []   # {"text", "fact", "source"}: one exact sentence
    S.focus_ok = None
    S.explained = {}
    S.skipped = []
    S.selected = "S2"


# ---------- fake checks and confirmation rules ----------
def has(word, text):
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.I) is not None


def judge_state(s):
    if S.get("judge") == "Cannot run":
        return "off"
    return "done" if time.time() >= s["ready"] else "checking"


def raw_flags(s):
    text, src = s["text"], S.facts[s["fact"]]
    employer = FACTS[s["fact"]][0]
    out = []

    def add(kind, word, msg, confirm=None):
        out.append({"kind": kind, "word": word, "msg": msg, "confirm": confirm})

    for n in re.findall(r"\d+", text):
        if n not in re.findall(r"\d+", src):
            add("number", n, f"“{n}” is not the number in the source.")
    for w in PRACTICE:
        if has(w, text) and not has(w, src):
            add("practice", w, f"“{w}” names an established practice the source does not describe.")
    for w in SCOPE:
        if has(w, text) and not has(w, src):
            add("scope", w, f"“{w}” claims a bigger part than the source states.")
    for w in INFLATING:
        if has(w, text) and not has(w, src):
            add("inflating", w, f"“{w}” is praise the source does not use.")
    for w in BORDERLINE:
        if has(w, text) and not has(w, src):
            add("borderline", w, f"“{w}” is not in the source and may suggest different work.", "word")
    if employer == STUDY and "coursework" in src.lower() and "coursework" not in text.lower():
        add("qualifier", None, "The source is coursework, and the sentence does not say so.")
    if s["section"] in TITLES and s.get("letter") and employer in TITLES and employer != s["section"]:
        add("employer", None, f"This happened at {employer}, but the paragraph is about {s['section']}.")
    if judge_state(s) == "done" and re.search(r"\bran the move\b", text, re.I) and "took part" in src.lower():
        add("judge", None, "The second check found something the source may not support. It gives no reason.",
            "sentence")
    return out


def flags(s):
    """Open flags, and the confirmations that cleared or lapsed for this sentence."""
    src = S.facts[s["fact"]]
    open_, cleared = [], []
    for f in raw_flags(s):
        if f["confirm"] == "word":
            mine = [c for c in S.word_ok if c["word"] == f["word"] and c["fact"] == s["fact"]]
            if any(c["source"] == src for c in mine):
                cleared.append(f"You confirmed “{f['word']}” for this source line")
                continue
            if mine:
                f["note"] = f"You confirmed “{f['word']}” before, but the source line has changed since."
            elif f["word"] in OLD_WORDS:
                f["note"] = f"You confirmed “{f['word']}” everywhere in the old version. Is it right for this line?"
        if f["confirm"] == "sentence":
            mine = [c for c in S.sentence_ok if c["text"] == s["text"] and c["fact"] == s["fact"]]
            if any(c["source"] == src for c in mine):
                cleared.append("You confirmed this whole sentence")
                continue
            if mine:
                f["note"] = "You confirmed this sentence before, but the source line has changed since."
        open_.append(f)
    return open_, cleared


def confirm(s, f):
    src = S.facts[s["fact"]]
    if f["confirm"] == "word":
        S.word_ok.append({"word": f["word"], "fact": s["fact"], "source": src})
    else:
        S.sentence_ok.append({"text": s["text"], "fact": s["fact"], "source": src})


def set_text(s, text):
    if text.strip() != s["text"]:
        s["text"] = text.strip()
        s["ready"] = time.time() + 4   # only the changed sentence is judged again
        S.explained.pop(s["id"], None)


def save_edit(s):
    set_text(s, S[f"edit_{s['id']}"])


def save_source(fact):
    S.facts[fact] = S[f"src_{fact}"].strip()
    for s in all_sentences():
        if s["fact"] == fact:
            s["ready"] = time.time() + 4


def use_source(s):
    src = S.facts[s["fact"]]
    if s.get("letter"):
        m = re.match(r"coursework: (.*)", src, re.I)
        src = f"In my coursework, I {m[1]}" if m else "I " + src[0].lower() + src[1:]
    set_text(s, src)
    S.pop(f"edit_{s['id']}", None)


def move_paragraph(s):
    s["section"] = FACTS[s["fact"]][0]


def explain(s):
    S.explained[s["id"]] = ("The source says you took part in the move. “Ran” suggests you were in "
                            "charge of it.")


def all_sentences():
    return list(S.resume.values()) + list((S.letter or {}).values())


def write_letter():
    kept = [f for f in LETTER_TEXT if S.get(f"fact_{f}")]
    S.letter = {}
    for f in kept:
        section = FACTS[f][0]
        if f == "F6" and any(FACTS[k][0] == NW for k in kept):
            section = NW     # planted wrong-employer error
        S.letter["L" + f] = {"id": "L" + f, "section": section, "fact": f, "text": LETTER_TEXT[f],
                             "letter": True, "ready": time.time() + 8}
    S.skipped = [x for x in S.skipped if not x.startswith("L")]


# ---------- small shared pieces ----------
def marked(s):
    open_, _ = flags(s)
    text = s["text"]
    words = [f["word"] for f in open_ if f["word"]]
    if open_ and not words:
        return f":orange-background[{text}]"
    for w in words:
        text = re.sub(rf"(?<!\w)({re.escape(w)})(?!\w)", r":orange-background[\1]", text, flags=re.I)
    return text


def status_badge(s):
    open_, cleared = flags(s)
    if open_:
        fixable = all(not f["confirm"] for f in open_)
        st.badge("Fix needed" if fixable else "Check this", icon=":material/flag:", color="orange")
    elif judge_state(s) == "checking":
        st.badge("Still checking", icon=":material/hourglass_top:", color="gray")
    elif judge_state(s) == "off":
        st.badge("Not fully checked", icon=":material/rule:", color="gray")
    elif cleared:
        st.badge("Confirmed by you", icon=":material/person_check:", color="blue")
    else:
        st.badge("No flags", icon=":material/check:", color="green")


def overall(items):
    n = sum(bool(flags(s)[0]) for s in items)
    if S.get("judge") == "Cannot run":
        st.warning("The second check could not run, so only the word checks were applied. "
                   "You can still export.", title="Not fully checked")
    elif any(judge_state(s) == "checking" for s in items):
        st.info("Word flags are shown now. More flags may appear.", title="Still checking")
    st.markdown(f"**{n} of {len(items)} sentences need your attention.**" if n
                else f"**No open flags in {len(items)} sentences.**")


def flag_actions(s, f, i):
    """The message and what can be done about one flag."""
    st.markdown(f":material/flag: {f['msg']}")
    if f.get("note"):
        st.caption(f["note"])
    with st.container(horizontal=True):
        k = f"{s['id']}_{i}"
        if f["confirm"] == "word":
            st.button(f"“{f['word']}” is accurate here", key=f"ok_{k}", on_click=confirm, args=(s, f))
        elif f["confirm"] == "sentence":
            st.button("The whole sentence is accurate", key=f"ok_{k}", on_click=confirm, args=(s, f))
            st.button("Explain", key=f"why_{k}", on_click=explain, args=(s,), icon=":material/help:")
        elif f["kind"] == "employer":
            st.button(f"Move to the {FACTS[s['fact']][0]} paragraph", key=f"mv_{k}",
                      on_click=move_paragraph, args=(s,))
        else:
            st.caption("Cannot be confirmed: change the sentence, or the source if it is incomplete.")
    if f["kind"] == "judge" and s["id"] in S.explained:
        st.caption(f"Possible reason, may be wrong: {S.explained[s['id']]}")


def source_editor(s):
    f = s["fact"]
    with st.popover("Edit source", icon=":material/edit_note:"):
        st.caption("Changes your resume line or record. Confirmations tied to it lapse.")
        st.text_area("Source line", S.facts[f], key=f"src_{f}")
        st.button("Save source", key=f"srcbtn_{f}", on_click=save_source, args=(f,))


def edit_box(s):
    st.text_area("Sentence", s["text"], key=f"edit_{s['id']}", height=80,
                 on_change=save_edit, args=(s,))


def headline(key):
    st.markdown("**Headline** for this job")
    options = ["SQL", "Python", "Partner integrations", "Tableau (coursework)"]
    picked = st.pills("Focus, from terms in your sources", options, selection_mode="multi",
                      default=options[:2], key=key)
    text = "Software Engineer" + (" | " + ", ".join(picked) if picked else "")
    st.markdown(f"#### {text}")
    if S.focus_ok == text:
        st.badge("Approved for this job", icon=":material/check:", color="green")
    elif st.button("Approve headline", key=key + "_ok"):
        S.focus_ok = text
        st.rerun()
    else:
        st.caption("Until you approve it, the export prints your normal headline: Software Engineer.")


def omitted_lines():
    used = {s["fact"] for s in S.resume.values()}
    for f in [f for f in FACTS if f not in used]:
        with st.container(horizontal=True, vertical_alignment="center"):
            st.markdown(f"{S.facts[f]} :gray[({FACTS[f][0]})]")
            if st.button("Add to draft", key=f"add_{f}"):
                S.resume["X" + f] = {"id": "X" + f, "section": FACTS[f][0], "fact": f,
                                     "text": S.facts[f], "ready": time.time() + 4}
                st.rerun()


def export_box(items, key):
    left = [s for s in items if flags(s)[0]]
    if left:
        st.warning(f"{len(left)} flagged sentence(s) are still in this document.")
    st.button("Build DOCX (does nothing here)", key=key, type="primary")


def fact_picker():
    """Before a letter is written: the model suggests 4 to 6 facts, the user swaps them."""
    st.markdown("#### Facts for the letter")
    st.caption("The model suggests these for this job. The letter will use only what you tick: 4 to 6.")
    left, right = st.columns(2)
    for col, title, ids in ((left, "Suggested", SUGGESTED),
                            (right, "Everything else", [f for f in LETTER_TEXT if f not in SUGGESTED])):
        with col:
            st.markdown(f"**{title}**")
            for f in ids:
                st.checkbox(f"{S.facts[f]} :gray[({FACTS[f][0]})]", value=f in SUGGESTED,
                            key=f"fact_{f}", persist_state="session")
    n = sum(bool(S.get(f"fact_{f}")) for f in LETTER_TEXT)
    st.text_area("Why this kind of role? (optional, in your own words)", key="reason",
                 persist_state="session",
                 help="Used word for word in the letter. If empty, the letter gives no reason.")
    st.button("Write letter" if not S.letter else "Write again", type="primary", on_click=write_letter,
              disabled=not 4 <= n <= 6)
    st.caption(f"{n} ticked")


def by_section(items):
    out = {}
    for s in items:
        out.setdefault(s["section"], []).append(s)
    return out


def lead(section, letter):
    if not letter:
        return section if section not in TITLES else f"{TITLES[section]}, {section}"
    return f"At {section}, as a {TITLES[section]}:" if section in TITLES else "Study:"


# ---------- A: inline ----------
def variant_a(items, letter):
    overall(items)
    if not letter:
        with st.container(border=True):
            headline("focus_a")
    else:
        st.markdown(f":gray[Fixed opening:] {OPENING} {S.get('reason') or ''}")
    for section, group in by_section(items).items():
        st.markdown(f"#### {lead(section, letter)}")
        for s in group:
            open_, cleared = flags(s)
            with st.container(border=True):
                with st.container(horizontal=True, vertical_alignment="center"):
                    status_badge(s)
                    st.markdown(marked(s))
                for i, f in enumerate(open_):
                    flag_actions(s, f, i)
                for c in cleared:
                    st.caption(c)
                with st.expander("Source and edit", expanded=bool(open_)):
                    st.markdown(f"**Source** ({FACTS[s['fact']][0]}): {S.facts[s['fact']]}")
                    edit_box(s)
                    with st.container(horizontal=True):
                        st.button("Use the source's wording", key=f"use_{s['id']}",
                                  on_click=use_source, args=(s,))
                        if s["id"] == first_with(items, s["fact"]):
                            source_editor(s)
    if letter:
        st.markdown(f":gray[Fixed closing:] {CLOSING}")
    else:
        with st.expander("Resume lines left out of this draft"):
            omitted_lines()
    export_box(items, "exp_a")


def first_with(items, fact):
    return next(s["id"] for s in items if s["fact"] == fact)


# ---------- B: one by one ----------
def variant_b(items, letter):
    queue = [s for s in items if flags(s)[0] and s["id"] not in S.skipped]
    waiting = sum(judge_state(s) == "checking" for s in items)
    later = [s for s in items if flags(s)[0] and s["id"] in S.skipped]
    done = len(items) - len(queue) - len(later)
    st.progress(done / len(items), f"{len(queue)} to review, {len(later)} left for later, {done} without open flags"
                + (f", {waiting} still being checked" if waiting else ""))
    if S.get("judge") == "Cannot run":
        st.warning("Only the word checks were applied. You can still export.", title="Not fully checked")
    if not letter and not S.focus_ok:
        with st.container(border=True):
            st.caption("First")
            headline("focus_b")
            if st.button("Keep my normal headline"):
                S.focus_ok = "Software Engineer"
                st.rerun()
        return
    if queue:
        s = queue[0]
        with st.container(border=True):
            st.caption(f"In: {lead(s['section'], letter)}")
            l, r = st.columns(2)
            with l:
                st.markdown("**The draft says**")
                st.markdown(f"### {marked(s)}")
            with r:
                st.markdown(f"**Your source says** ({FACTS[s['fact']][0]})")
                st.markdown(f"### {S.facts[s['fact']]}")
                source_editor(s)
            st.divider()
            for i, f in enumerate(flags(s)[0]):
                flag_actions(s, f, i)
            edit_box(s)
            with st.container(horizontal=True):
                st.button("Use the source's wording", key=f"use_{s['id']}", on_click=use_source, args=(s,))
                st.button("Leave for later", key=f"skip_{s['id']}", on_click=S.skipped.append, args=(s["id"],))
        return
    if waiting:
        st.info("Nothing to review yet. Still checking.")
    st.markdown("### The whole document")
    st.markdown(OPENING if letter else f"**{S.focus_ok}**")
    if letter and S.get("reason"):
        st.markdown(S["reason"])
    for section, group in by_section(items).items():
        st.markdown(f"**{lead(section, letter)}** " + ("" if letter else "\n")
                    + ("" if letter else "\n") + (" ".join(marked(s) for s in group) if letter
                       else "\n".join(f"- {marked(s)}" for s in group)))
    if letter:
        st.markdown(CLOSING)
    else:
        st.markdown("**Resume lines left out**")
        omitted_lines()
    if later and st.button(f"Review the {len(later)} left for later"):
        S.skipped = [x for x in S.skipped if x not in [s["id"] for s in later]]
        st.rerun()
    export_box(items, "exp_b")


# ---------- C: side panel ----------
def variant_c(items, letter):
    overall(items)
    ids = [s["id"] for s in items]
    if S.selected not in ids:
        S.selected = next((s["id"] for s in items if flags(s)[0]), ids[0])
    doc, side = st.columns([3, 2])
    with doc, st.container(border=True):
        st.markdown(OPENING if letter else f"### Jordan Reyes\n{S.focus_ok or 'Software Engineer'}")
        if letter and S.get("reason"):
            st.markdown(S["reason"])
        for section, group in by_section(items).items():
            st.markdown(f"**{lead(section, letter)}**")
            for s in group:
                open_, cleared = flags(s)
                icon = (":material/flag:" if open_ else
                        ":material/hourglass_top:" if judge_state(s) == "checking" else
                        ":material/rule:" if judge_state(s) == "off" else
                        ":material/person_check:" if cleared else ":material/check:")
                if st.button(marked(s), key=f"pick_{s['id']}", icon=icon,
                             type="secondary" if s["id"] == S.selected else "tertiary"):
                    S.selected = s["id"]
                    st.rerun()
        if letter:
            st.markdown(CLOSING)
    with side:
        names = ["Sentence"] if letter else ["Sentence", "Headline", "Left out"]
        tabs = st.tabs(names)
        with tabs[0]:
            s = next(x for x in items if x["id"] == S.selected)
            status_badge(s)
            open_, cleared = flags(s)
            for i, f in enumerate(open_):
                flag_actions(s, f, i)
            for c in cleared:
                st.caption(c)
            st.markdown(f"**Source** ({FACTS[s['fact']][0]})  \n{S.facts[s['fact']]}")
            edit_box(s)
            with st.container(horizontal=True):
                st.button("Use the source's wording", key=f"use_{s['id']}", on_click=use_source, args=(s,))
                source_editor(s)
        if not letter:
            with tabs[1]:
                headline("focus_c")
            with tabs[2]:
                omitted_lines()
    export_box(items, "exp_c")


# ---------- page ----------
with st.sidebar:
    st.markdown("### Prototype controls")
    st.caption("Not part of the design. Fictional person; nothing is saved.")
    st.segmented_control("Second check (Granite)", ["Works", "Cannot run"], default="Works", key="judge",
                         required=True)
    if st.button("Start over"):
        for k in list(S.keys()):
            del S[k]
        st.rerun()
    st.markdown("### What is stored")
    st.markdown("**One word for one source line**")
    for c in S.word_ok:
        lapsed = S.facts[c["fact"]] != c["source"]
        st.markdown(f"- “{c['word']}” for: {c['source']}" + (" **(lapsed)**" if lapsed else ""))
    st.markdown("**One whole sentence**")
    for c in S.sentence_ok:
        texts = [s["text"] for s in all_sentences()]
        lapsed = S.facts[c["fact"]] != c["source"] or c["text"] not in texts
        st.markdown(f"- {c['text']}" + (" **(lapsed)**" if lapsed else ""))
    st.markdown("**Old words, no longer applied everywhere**")
    st.markdown("\n".join(f"- “{w}”" for w in OLD_WORDS))

st.html("""<style>.st-key-proto_bar{position:fixed;bottom:16px;left:50%;transform:translateX(-50%);
z-index:999;width:auto;background:#1f2937;padding:8px 16px;border-radius:24px;
box-shadow:0 4px 16px rgba(0,0,0,.35)}</style>""")
if "variant" not in S:
    asked = st.query_params.get("variant", "A")
    S.variant = asked if asked in VARIANTS else "A"


def variant_to_url():
    st.query_params["variant"] = S.variant


with st.container(key="proto_bar"):
    variant = st.segmented_control("Prototype layout", list(VARIANTS), format_func=VARIANTS.get,
                                   key="variant", required=True, label_visibility="collapsed",
                                   on_change=variant_to_url)

st.title("Local AI Job Assistant")
which = st.segmented_control("Document", ["Resume draft", "Cover letter"], default="Resume draft",
                             key="which", required=True, persist_state="session")
is_letter = which == "Cover letter"
if is_letter:
    with st.expander("Choose the facts", expanded=not S.letter):
        fact_picker()
rows = list((S.letter or {}).values()) if is_letter else list(S.resume.values())
if rows:
    {"A": variant_a, "B": variant_b, "C": variant_c}[variant](rows, is_letter)

st.space("large")


@st.fragment(run_every=1)
def wait_for_judge():
    if not any(judge_state(s) == "checking" for s in all_sentences()):
        st.rerun()


if any(judge_state(s) == "checking" for s in all_sentences()):
    wait_for_judge()
