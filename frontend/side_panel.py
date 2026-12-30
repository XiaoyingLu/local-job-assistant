"""A draft or letter as a document, with the selected sentence in a panel beside it.

For the kinds of role whose drafts are checked by sentence. The backend decides what is
flagged and what can be done about it. This file only shows that and passes on what the user
does. A document is an open draft or letter, see saved_work.Document.
"""
import re
from concurrent.futures import Future, ThreadPoolExecutor
import requests
import streamlit as st
from api_client import API
from saved_work import UNANSWERED, attention, count_judge, documents

FLAG_LABELS = {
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
JUDGE_FLAG = ("Whole sentence: may not be backed by your sources, according to the judge model. "
              "It can be wrong.")
# Statuses of the judge that say nothing yet, so the sentence must not look clean.
UNCHECKED = {"checking": (":material/hourglass_top:", "Still checking"),
             "not_checked": (":material/rule:", "Not fully checked")}
# Sentences read as text: to the left and in full. The panel stays in view beside a long
# document.
STYLE = """<style>
[class*="st-key-document_"] [class*="st-key-pick_"] button {
  justify-content: flex-start; text-align: left; height: auto; }
[class*="st-key-document_"] [class*="st-key-pick_"] button * {
  white-space: normal; overflow: visible; text-align: left; }
[data-testid="stColumn"]:has([class*="st-key-panel_"]) {
  position: sticky; top: 4rem; align-self: flex-start;
  max-height: calc(100vh - 5rem); overflow-y: auto; }
</style>"""
PANEL_TABS = {"sentence": "Sentence", "headline": "Headline", "left_out": "Left out"}
PART_LABELS = {"opening": "Opening", "closing": "Closing"}


# --- The document's sentences -------------------------------------------------------------

def passages(output):
    """Every passage of a draft or letter as (part, index, item, sentences)."""
    if "suggested_bullets" in output:
        yield "summary", 0, output, output["summary_sentences"]
        for index, item in enumerate(output["suggested_bullets"]):
            yield "bullet", index, item, item["sentences"]
    else:
        for index, item in enumerate(output["paragraphs"]):
            yield "paragraph", index, item, item["sentences"]


# --- What the user does --------------------------------------------------------------------

# As in saved_work.Document, whatever these need from the session is read before the first request.

def select(document, place):
    document.selected = place


def open_sentence(document, place):
    """Select a sentence and show it in the panel, whichever tab is open."""
    select(document, place)
    st.session_state[f"{document.name}_panel"] = "sentence"


def revise(document, action, place, **fields):
    part, index, sentence = place
    with document.lock:
        result = document.call("POST", f"/jobs/{document.job_id}/revise", json={
            document.name: document.output, "action": action, "part": part, "index": index,
            "sentence": sentence, **fields})
        if not result:
            return
        selected = result["selected"]
        select(document,
               selected and (selected["part"], selected["index"], selected["sentence"]))
        document.change(result[document.name])


def save_edit(document, place, key, shown_id):
    if document.text_id != shown_id:
        return  # leaving the box has saved it, before the click on the button
    text = st.session_state[key]
    with document.lock:
        if document.text_id != shown_id:
            return  # the same, but its answer came only now
        if place[0] == "paragraph" and is_reason(document.output["paragraphs"][place[1]]):
            place = (*place[:2], None)
        revise(document, "replace", place, text=text)


def add_text(document, place, key):
    revise(document, "add", place, text=st.session_state[key])


def about(document, sentence):
    """The body of a request about one sentence, as it is shown."""
    return {document.name: document.output, "sentence": sentence["text"],
            "source": sentence["source"]}


def confirm(document, sentence, word):
    confirm_with(document, "confirmations", {**about(document, sentence), "word": word})


def confirm_sentence(document, sentence):
    confirm_with(document, "sentence-confirmations", about(document, sentence))


def confirm_with(document, path, body):
    opened = documents().values()
    if document.call("POST", f"/jobs/{document.job_id}/{path}", json=body):
        recheck_all(opened)


def recheck_all(opened):
    """Check a job's draft and letter again, after a change that both may show."""
    for document in opened:
        document.recheck()


# Not shared with the judge, whose requests can take minutes.
@st.cache_resource
def explain_threads():
    return ThreadPoolExecutor(max_workers=2)


def request_explanation(job_id, body):
    """The explanation, or why there is none, as (whether it worked, text). Runs in a thread,
    so it must not use Streamlit."""
    try:
        # No limit on the answer: Ollama may finish judging first, and the backend has its own.
        response = requests.post(f"{API}/jobs/{job_id}/explain", json=body, timeout=(10, None))
        answer = response.json()
        return response.ok, answer["explanation"] if response.ok else str(answer["detail"])
    except (requests.RequestException, ValueError, KeyError) as exc:
        return False, str(exc)


def explanation_key(document, sentence):
    """Another text or source is another question."""
    source = sentence["source"] or {}
    return (document.job_id, sentence["text"], source.get("text"),
            source.get("employer"))


def explain(document, sentence):
    st.session_state.setdefault("explanations", {})[explanation_key(document, sentence)] = (
        explain_threads().submit(
            request_explanation, document.job_id, about(document, sentence)))


def save_source(document, source, key):
    """Save a new text for a resume line or record, then check what is open again."""
    text = st.session_state[key]
    opened = documents().values()
    explanations = st.session_state.setdefault("explanations", {})
    if source["type"] == "resume":
        st.session_state.pop("resume_text", None)  # the page loads it again
        if not document.call("PUT", "/resume/latest/line",
                             json={"source": source, "new_text": text}):
            return
    else:
        path = f"/experience/{source['record_id']}"
        record = document.call("GET", path)
        if not record or not document.call("PUT", path, json={**record, "content": text}):
            return
    # The judge may have read this source for any sentence.
    explanations.clear()
    recheck_all(opened)


def add_line(draft, line):
    revise(draft, "add_line", ("bullet", 0, None), source=line)


def approve_headline(draft, terms):
    if draft.call("PUT", f"/jobs/{draft.job_id}/headline", json={"terms": terms}):
        draft.file = None


def choose_from(document, choice, key):
    """Save the value of the widget with this key as a choice for the whole document."""
    document.choose(**{choice: st.session_state[key]})


def set_keep(draft, index, key):
    draft.choose_for_bullet(index, keep=st.session_state[key], unticked_here=False)


def set_position(draft, index, key):
    draft.choose_for_bullet(index, position_id=st.session_state[key] or None)


# --- Text -------------------------------------------------------------------------------------

def plain(text):
    """Text with the symbols that Markdown would read as formatting escaped."""
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~$:&^=])", r"\\\1", " ".join(text.split()))


def marked(sentence):
    """A sentence with its flagged words highlighted, and all of it, in a lighter colour
    beside such words, when a flag names no word that stands in it."""
    text = sentence["text"]
    if not sentence["needs_attention"]:
        return plain(text)
    found = [False] * len(text)
    whole = sentence.get("judge") == "flagged"
    for flag in sentence["flags"]:
        matches = list(re.finditer(
            rf"(?<!\w){re.escape(flag['word'])}(?!\w)", text, re.IGNORECASE))
        whole = whole or not matches
        for match in matches:
            found[match.start():match.end()] = [True] * len(match.group())
    if whole and not any(found):
        return f":orange-background[{plain(text)}]"
    pieces = re.finditer(r"1+|0+", "".join("1" if f else "0" for f in found))
    return "".join(
        f":orange-background[{plain_part(text[p.start():p.end()])}]" if p.group()[0] == "1"
        else f":yellow-background[{plain_part(text[p.start():p.end()])}]" if whole
        else plain_part(text[p.start():p.end()]) for p in pieces)


def plain_part(text):
    """As plain, but keeping the spaces at the ends."""
    lead = " " if text[:1].isspace() else ""
    tail = " " if text[-1:].isspace() and text.strip() else ""
    return lead + plain(text) + tail


def icon(sentence):
    if sentence["needs_attention"]:
        return ":material/flag:"
    if sentence.get("judge") in UNCHECKED:
        return UNCHECKED[sentence["judge"]][0]
    confirmed = sentence["confirmed_words"] or sentence.get("judge") == "confirmed"
    return ":material/person_check:" if confirmed else ":material/check:"


def earlier_text(earlier, what="word"):
    """Why a word or sentence that was confirmed before is flagged again."""
    earlier = earlier or {}
    why = {"source_changed": "but the source has changed since. It was: ",
           "other_source": "but for another source: "}.get(earlier.get("reason"))
    if why:
        employer = f"{earlier['employer']}: " if earlier["employer"] else ""
        return (f"You confirmed this {what}, {why}"
                f"{employer}{earlier['source_text'] or 'no clear match'}")
    if earlier.get("reason") == "confirmed_everywhere":
        return "You confirmed this word before, for all your work rather than this source."
    return ""


def is_reason(item):
    return item.get("part") == "reason"


# --- The document ---------------------------------------------------------------------------------

def sentence_buttons(document, part, index, sentences, selected):
    for number, sentence in enumerate(sentences):
        place = (part, index, number)
        st.button(marked(sentence), key=f"pick_{document.name}_{part}_{index}_{number}",
                  icon=icon(sentence),
                  help=UNCHECKED.get(sentence.get("judge"), (None, None))[1],
                  type="secondary" if place == selected else "tertiary",
                  on_click=open_sentence, args=(document, place))


def bullet_groups(draft, positions):
    """The bullets by the position they are placed under, in the order of the document."""
    choices = draft.choices["bullets"]
    # Bullets without a position come last, as in the export.
    for position_id in [*filter(None, positions), None]:
        label = positions[position_id]
        group = [index for index in range(len(draft.output["suggested_bullets"]))
                 if position_of(choices[index], positions) == position_id]
        if group:
            yield label, group


def position_of(choice, positions):
    return choice["position_id"] if choice["position_id"] in positions else None


def order(document, positions):
    """Every place of the document that can be selected, from top to bottom."""
    output = document.output
    if document.name == "draft":
        bullets = [index for _, group in bullet_groups(document, positions) for index in group]
        rows = [("summary", 0, output["summary_sentences"])] + [
            ("bullet", index, output["suggested_bullets"][index]["sentences"]) for index in bullets]
        return [((part, index, number), s) for part, index, sentences in rows
                for number, s in enumerate(sentences)]
    places = []
    for part, index, item, sentences in passages(output):
        if is_reason(item):
            places.append(((part, index, 0), None))
        places += [((part, index, number), s) for number, s in enumerate(sentences)]
    return places


def show_draft(draft, positions, selected):
    # The choices decide what the boxes show, also when a check has just changed them.
    key = f"tick_{draft.opening_id}_summary"
    st.session_state[key] = draft.choices["summary"]
    st.checkbox("**Summary**", key=key, on_change=choose_from, args=(draft, "summary", key),
                help="Untick to leave the summary out of the export.")
    sentence_buttons(draft, "summary", 0, draft.output["summary_sentences"], selected)
    for label, group in bullet_groups(draft, positions):
        st.markdown(f"**{plain(label)}**")
        for index in group:
            key = f"tick_{draft.opening_id}_{index}"
            st.session_state[key] = draft.choices["bullets"][index]["keep"]
            tick, text = st.columns([1, 16], gap="small")
            with tick:
                st.checkbox(f"Include bullet {index + 1}", key=key,
                            label_visibility="collapsed", on_change=set_keep,
                            args=(draft, index, key))
            with text:
                sentence_buttons(draft, "bullet", index,
                                 draft.output["suggested_bullets"][index]["sentences"], selected)


def show_letter(letter, selected):
    for part, index, item, sentences in passages(letter.output):
        if is_reason(item):
            place = (part, index, 0)
            st.caption("Your reason for changing role")
            st.button(plain(item["text"]), key=f"pick_letter_reason_{index}",
                      icon=":material/edit_note:",
                      type="secondary" if place == selected else "tertiary",
                      on_click=select, args=(letter, place))
            continue
        st.caption(PART_LABELS.get(item.get("part"), f"Paragraph {index + 1}"))
        sentence_buttons(letter, part, index, sentences, selected)


# --- The panel ---------------------------------------------------------------------------------------

def edit_box(document, place, text, key):
    # Leaving the box saves it. The button does so too, to try again after an error.
    save = {"args": (document, place, key, document.text_id)}
    st.text_area("Edit", text, key=key, height=120, on_change=save_edit, **save,
                 help="Checked again when you save. Leave it empty to remove the sentence.")
    st.button("Save and re-check", key=f"save_{key}", on_click=save_edit, **save)


def show_flag(document, place, sentence, flag, key):
    st.text(f"⚑ {flag['word']}: "
            + FLAG_LABELS.get(flag["kind"], flag["kind"]).format(**flag))
    if earlier := earlier_text(flag.get("earlier_confirmation")):
        st.text(earlier)
    if flag["confirmable"]:
        st.button(f"“{plain(flag['word'])}” is accurate for this source", key=f"confirm_{key}",
                  on_click=confirm, args=(document, sentence, flag["word"]),
                  help="Accepted whenever a draft rewrites this source, until you edit the "
                       "source. Manage confirmations in the Experience library tab.")
    elif flag.get("movable"):
        st.button(f"Move to {plain(flag['source_employer'])}", key=f"move_{key}",
                  icon=":material/move_down:", on_click=revise, args=(document, "move", place),
                  help="Moves the sentence to the paragraph about this employer, or to a new one.")


def show_judge_flag(document, sentence, key):
    st.text(f"⚑ {JUDGE_FLAG}")
    if earlier := earlier_text(sentence.get("judge_earlier_confirmation"), "sentence"):
        st.text(earlier)
    asked = st.session_state.get("explanations", {}).get(explanation_key(document, sentence))
    waiting = asked is not None and not asked.done()
    failed = asked is not None and not waiting and not asked.result()[0]
    with st.container(horizontal=True):
        st.button("This sentence is accurate", key=f"confirm_sentence_{key}",
                  on_click=confirm_sentence, args=(document, sentence),
                  help="Clears only this flag, and only for this exact sentence, until you edit "
                       "it or its source. Flags on words stay. Manage confirmations in the "
                       "Experience library tab.")
        if asked is None or waiting or failed:
            st.button("Try to explain again" if failed else "Explain", key=f"explain_{key}",
                      icon=":material/help:", disabled=waiting, on_click=explain,
                      args=(document, sentence),
                      help="Asks your general model why this sentence may have been flagged. "
                           "Can take a minute. It changes no flag.")
    if waiting:
        wait_for_explanation(asked)
    elif failed:
        st.warning(plain(f"No explanation: {asked.result()[1]}"))
    elif asked is not None:
        st.caption("Possible reason, from another model. It may be wrong:")
        st.text(asked.result()[1])


@st.fragment(run_every=2)
def wait_for_explanation(asked: Future):
    if asked.done():
        st.rerun()
    st.caption("Asking for an explanation. You can go on reviewing.")


def show_source(document, place, source, key):
    if not source:
        st.text("No clear match in your sources.")
        return
    record = f"Record E{source['record_id']}" if source["type"] == "evidence" else "Resume line"
    st.caption(plain(", ".join(p for p in (record, source["employer"]) if p)))
    st.text(source["text"])
    with st.container(horizontal=True):
        st.button("Use the source's wording", key=f"wording_{key}", on_click=revise,
                  args=(document, "source_wording", place), kwargs={"source": source})
        with st.popover("Edit source", icon=":material/edit_note:"):
            st.caption(("Saves a new version of your resume text." if source["type"] == "resume"
                        else "Updates the record in your Experience library.")
                       + " Confirmations given for this source lapse.")
            source_key = f"source_{key}"
            st.text_area("Source text", source["text"], key=source_key, height=120)
            st.button("Save source and re-check", key=f"save_{source_key}", type="primary",
                      on_click=save_source, args=(document, source, source_key))


def show_flags(document, place, sentence, key):
    for number, flag in enumerate(sentence["flags"]):
        show_flag(document, place, sentence, flag, f"{key}_{number}")
    if any(not flag["confirmable"] and not flag.get("movable") for flag in sentence["flags"]):
        st.caption("Without a button, a flag cannot be confirmed: change the sentence, or its "
                   "source if that is incomplete.")
    if sentence.get("judge") == "flagged":
        show_judge_flag(document, sentence, key)
    if sentence["confirmed_words"]:
        st.text("Confirmed by you: " + ", ".join(sentence["confirmed_words"]))
    if sentence.get("judge") == "confirmed":
        st.text("You confirmed this whole sentence, which the judge model had flagged.")
    if sentence.get("judge") in UNCHECKED:
        st.caption(f"{UNCHECKED[sentence['judge']][1]}: no answer from the judge model"
                   + (" yet." if sentence["judge"] == "checking" else "."))
    elif not sentence["needs_attention"]:
        st.caption("No open flags.")


def show_sentence(document, place, sentence):
    # A new text id gives fresh boxes, so none shows the text from before a change.
    key = f"{document.name}_{document.text_id}_" + "_".join(map(str, place))
    # One container, whatever is in it: when flags or an explanation arrive, Streamlit would
    # otherwise build the boxes below anew, without the text the user is typing in them.
    with st.container():
        show_flags(document, place, sentence, key)
    st.markdown("**Source**")
    show_source(document, place, sentence.get("source"), key)
    edit_box(document, place, sentence["text"], f"edit_{key}")


def show_add(letter, place, reason):
    with st.expander("Add your own sentence"):
        key = f"add_{letter.text_id}"
        st.text_area("Your sentence", key=key, height=80,
                     help="Checked like the rest, so a claim your sources do not show is flagged.")
        with st.container(horizontal=True):
            if not reason:
                st.button("Add after this sentence", key=f"after_{key}", on_click=add_text,
                          args=(letter, place, key))
            st.button("Add as a new paragraph", key=f"paragraph_{key}", on_click=add_text,
                      args=(letter, (*place[:2], None), key))


def show_placement(draft, index, positions):
    key = f"place_{draft.opening_id}_{index}"
    # 0 stands for no position, since a box holding None shows as not filled in.
    st.session_state[key] = position_of(draft.choices["bullets"][index], positions) or 0
    st.selectbox("Place under", [position_id or 0 for position_id in positions],
                 format_func=lambda shown: positions[shown or None], key=key,
                 on_change=set_position, args=(draft, index, key),
                 help="Used by the Classic and Compact templates.")
    show_cited(draft, draft.output["suggested_bullets"][index])


def show_cited(document, item):
    evidence_index = document.output.get("evidence_index", {})
    st.caption("Cited records: " + (", ".join(
        plain(f"E{i} ({evidence_index.get(str(i), 'not supplied')})")
        for i in item.get("evidence_ids", [])) or "none (resume only)"))


def job_headline(draft):
    """The held title and approved headline of the draft's job, or None if there is no answer."""
    try:
        response = requests.get(f"{API}/jobs/{draft.job_id}/headline", timeout=20)
        return response.json() if response.ok else None
    except requests.RequestException:
        return None


def show_headline(draft):
    st.markdown("**Headline for this job**")
    saved = job_headline(draft)
    if not saved:
        st.caption("Not available for this job.")
        return
    if not saved["title"]:
        st.caption("No held title found. Add your positions in the Master resume tab.")
        return
    st.text(f"Title: {saved['title']}")
    suggested = draft.output.get("focus_terms", [])
    options = suggested + [term for term in saved["terms"] if term not in suggested]
    if options:
        # Other options are another choice.
        key = f"focus_{draft.opening_id}_{'|'.join(options)}"
        chosen = st.pills("Focus, from terms your sources support", options,
                          selection_mode="multi", default=saved["terms"] or options[:3], key=key)
    else:
        chosen = []
        st.caption("None of this draft's keywords can be used as a focus.")
    if len(chosen) > saved["max_terms"]:
        st.caption(f"Choose at most {saved['max_terms']}.")
    if saved["lapsed"]:
        st.warning("Your sources or title changed, so the headline you approved no longer applies.")
    with st.container(horizontal=True):
        st.button("Approve for this job", key=f"approve_headline_{draft.opening_id}", type="primary",
                  disabled=not 0 < len(chosen) <= saved["max_terms"]
                  or set(chosen) == set(saved["terms"]),
                  on_click=approve_headline, args=(draft, chosen))
        if saved["headline"] or saved["lapsed"]:
            st.button("Use my profile headline", key=f"remove_headline_{draft.opening_id}",
                      on_click=approve_headline, args=(draft, []))
    show_printed_headline(saved)


def show_printed_headline(saved):
    """Say which headline the export prints."""
    if saved["headline"]:
        st.caption(f"The export prints: {plain(saved['headline'])}")
    else:
        normal = plain(saved["profile_headline"]) or "none, as your profile has no headline"
        st.caption(f"Until you approve a focus, the export prints your profile headline: {normal}")


def headline_notice(draft):
    if saved := job_headline(draft):
        show_printed_headline(saved)


def show_left_out(draft):
    lines = draft.output.get("left_out", [])
    st.caption("Resume lines this draft does not use. This is information, not a problem to fix."
               if lines else "This draft uses every line of your resume about work or study.")
    for number, line in enumerate(lines):
        with st.container(border=True):
            if line["employer"]:
                st.caption(plain(line["employer"]))
            st.text(line["text"])
            st.button("Add to the draft", key=f"add_line_{draft.text_id}_{number}",
                      icon=":material/add:", on_click=add_line, args=(draft, line),
                      help="Adds it as a bullet under its employer, checked like the others.")


# --- Both ------------------------------------------------------------------------------------------------

def review(document, positions=None):
    """Show a draft or letter with its panel. positions are the labels by id that a bullet can
    be placed under."""
    name, output = document.name, document.output
    if document.error:
        st.error(document.error)
        document.error = None
    places = order(document, positions)
    flagged = [place for place, s in places if s and s["needs_attention"]]
    ids = [place for place, _ in places]
    if document.selected not in ids:
        select(document, (flagged or ids or [None])[0])
    selected = document.selected
    count = output["validation_summary"]["sentences"]
    shown = [s for _, s in places if s]
    unchecked = [f"{label.lower()} {number}" for status, (_, label) in UNCHECKED.items()
                 if (number := count_judge(shown, status))]
    st.markdown((f"**{len(flagged)} of {count} sentences need your attention"
                 if flagged else f"**No open flags {'so far ' if unchecked else ''}"
                                 f"in {count} sentences")
                + "".join(f"; {text}" for text in unchecked) + ".**")
    st.html(STYLE)
    text, panel = st.columns([3, 2], gap="medium")
    with text, st.container(border=True, key=f"document_{name}"):
        if name == "draft":
            show_draft(document, positions, selected)
        else:
            show_letter(document, selected)
    with panel, st.container(border=True, key=f"panel_{name}"):
        tab = panel_tab(output) if name == "draft" else "sentence"
        later = [p for p in flagged if selected and ids.index(p) > ids.index(selected)]
        others = [p for p in later + flagged if p != selected]
        st.button("Next flag", key=f"next_{name}", icon=":material/arrow_forward:",
                  disabled=not others, on_click=open_sentence,
                  args=(document, others[0] if others else None))
        if tab == "headline":
            show_headline(document)
        elif tab == "left_out":
            show_left_out(document)
        elif selected:
            show_selected(document, selected, dict(places)[selected], positions)


def panel_tab(draft):
    """The open tab of a draft's panel. Not st.tabs, which a click on a sentence could not
    switch."""
    def label(tab):
        count = len(draft.get("left_out", [])) if tab == "left_out" else 0
        return PANEL_TABS[tab] + (f" ({count})" if count else "")
    st.session_state.setdefault("draft_panel", "sentence")
    return st.segmented_control("Panel", list(PANEL_TABS), format_func=label, key="draft_panel",
                                label_visibility="collapsed") or "sentence"


def show_selected(document, place, sentence, positions):
    part, index, _ = place
    if sentence:
        show_sentence(document, place, sentence)
    else:
        st.caption("Your own words, not checked. An edit here changes this letter only.")
        edit_box(document, place, document.output["paragraphs"][index]["text"],
                 f"edit_reason_{document.text_id}")
    if part == "bullet":
        show_placement(document, index, positions)
    elif part == "paragraph":
        if sentence:
            show_cited(document, document.output["paragraphs"][index])
        show_add(document, place, not sentence)


def chosen_bullets(draft):
    return [{"text": item["proposed_bullet"], "position_id": choice["position_id"]}
            for item, choice in zip(draft.output["suggested_bullets"], draft.choices["bullets"])
            if choice["keep"]]


def draft_with_choices(draft):
    """The draft with the user's placement of each bullet, for an evaluation case."""
    return {**draft.output, "suggested_bullets": [
        {**item, "suggested_position_id": choice["position_id"]} for item, choice
        in zip(draft.output["suggested_bullets"], draft.choices["bullets"])]}


def export_warning(document):
    """Warn about the flagged and not fully checked sentences that the export will contain."""
    count = unchecked = 0
    for part, index, _, sentences in passages(document.output):
        if (part == "paragraph" or part == "summary" and document.choices["summary"]
                or part == "bullet" and document.choices["bullets"][index]["keep"]):
            count += attention(sentences)
            unchecked += count_judge(sentences, *UNANSWERED)
    if unchecked:
        st.warning(f"This {document.name} was not fully checked: {unchecked} sentence(s) in "
                   "this export have no answer from the judge model. You can still build it.")
    if count:
        st.warning(f"{count} flagged sentence(s) will be in this export. You can still build it.")
