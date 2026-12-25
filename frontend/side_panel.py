"""A draft or letter as a document, with the selected sentence in a panel beside it.

For the kinds of role whose drafts are checked by sentence. The backend decides what is
flagged and what can be done about it. This file only shows that and passes on what the user
does. name is "draft" or "letter": the key of the output in the session and in requests.
"""
import re
import requests
import streamlit as st
from api_client import API, show_error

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
PART_LABELS = {"opening": "Opening", "closing": "Closing"}


# --- Session -----------------------------------------------------------------------------

def passages(output):
    """Every passage of a draft or letter as (part, index, item, sentences)."""
    if "suggested_bullets" in output:
        yield "summary", 0, output, output["summary_sentences"]
        for index, item in enumerate(output["suggested_bullets"]):
            yield "bullet", index, item, item["sentences"]
    else:
        for index, item in enumerate(output["paragraphs"]):
            yield "paragraph", index, item, item["sentences"]


def by_sentence(output):
    """Whether the checks gave this draft or letter sentences to select."""
    # The user's reason has no sentences to check, whatever the kind of role.
    return "summary_sentences" in output or any(
        "sentences" in item for item in output.get("paragraphs", [])
        if not is_reason(item))


def attention(sentences):
    return sum(s["needs_attention"] for s in sentences)


def show_new(name, output):
    """Keep a new draft or letter in the session, without what the user chose for the last."""
    st.session_state[name] = output
    text_changed(name)
    # Unlike the version, this stays while the user edits.
    st.session_state[f"{name}_number"] = st.session_state.get(f"{name}_number", 0) + 1
    st.session_state.pop(f"{name}_selected", None)
    if name == "draft" and by_sentence(output):
        start_choices(output)


def text_changed(name):
    """The judge is asked again, and a file built before is out of date."""
    st.session_state[f"{name}_version"] = st.session_state.get(f"{name}_version", 0) + 1
    st.session_state.pop("export_file" if name == "draft" else "letter_file", None)


def start_choices(draft):
    """The user's choices for each bullet of a new draft: flagged ones start unticked."""
    for key in [k for k in st.session_state if re.fullmatch(r"(?:tick|place)_\w+", str(k))]:
        del st.session_state[key]
    st.session_state["draft_choices"] = [
        {"keep": not flagged, "flagged": flagged, "unticked_here": flagged,
         "position_id": item.get("suggested_position_id")}
        for item in draft["suggested_bullets"] for flagged in [bool(attention(item["sentences"]))]]


def keep_result(name, output):
    """Show a newly checked draft or letter. A bullet is unticked when it becomes flagged, and
    ticked when its flags are gone if it was unticked here rather than by the user."""
    st.session_state[name] = output
    if name != "draft":
        return
    for index, (item, choice) in enumerate(
            zip(output["suggested_bullets"], st.session_state["draft_choices"])):
        flagged = bool(attention(item["sentences"]))
        waiting = any(s.get("judge") == "checking" for s in item["sentences"])
        if flagged and not choice["flagged"]:
            choice.update(flagged=True, unticked_here=choice["keep"], keep=False)
        elif choice["flagged"] and not flagged and not waiting:  # the judge may flag it again
            choice.update(flagged=False, unticked_here=False,
                          keep=choice["keep"] or choice["unticked_here"])
        st.session_state[f"tick_{index}"] = choice["keep"]


def store(name, output):
    """As keep_result, after a change of the text or sources."""
    keep_result(name, output)
    text_changed(name)


def call(name, method, path, **options):
    """The answer of the backend, or None after keeping its error for the next page run:
    callbacks run before the page, so an error written there would be lost."""
    try:
        response = requests.request(method, f"{API}{path}", timeout=60, **options)
    except requests.RequestException as exc:
        st.session_state[f"{name}_error"] = str(exc)
        return None
    if not response.ok:
        st.session_state[f"{name}_error"] = response
        return None
    return response.json()


def recheck(name):
    path = "recheck" if name == "draft" else "cover-letter/recheck"
    checked = call(name, "POST", f"/jobs/{st.session_state[f'{name}_job_id']}/{path}",
                   json={name: st.session_state[name]})
    if checked and by_sentence(checked):
        store(name, checked)
    elif checked:  # the job's kind of role was changed since
        show_new(name, checked)


def recheck_open():
    """Check whatever is open again, after a change that both a draft and a letter may show."""
    for name in ("draft", "letter"):
        if name in st.session_state and by_sentence(st.session_state[name]):
            recheck(name)


# --- What the user does --------------------------------------------------------------------

def select(name, place):
    st.session_state[f"{name}_selected"] = place


def revise(name, action, place, **fields):
    part, index, sentence = place
    result = call(name, "POST", f"/jobs/{st.session_state[f'{name}_job_id']}/revise", json={
        name: st.session_state[name], "action": action, "part": part, "index": index,
        "sentence": sentence, **fields})
    if not result:
        return
    store(name, result[name])
    selected = result["selected"]
    select(name, selected and (selected["part"], selected["index"], selected["sentence"]))


def save_edit(name, place, key, version):
    if st.session_state[f"{name}_version"] != version:
        return  # leaving the box has saved it, before the click on the button
    if place[0] == "paragraph" and is_reason(st.session_state[name]["paragraphs"][place[1]]):
        place = (*place[:2], None)
    revise(name, "replace", place, text=st.session_state[key])


def add_text(name, place, key):
    revise(name, "add", place, text=st.session_state[key])


def confirm(name, sentence, word):
    if call(name, "POST", f"/jobs/{st.session_state[f'{name}_job_id']}/confirmations", json={
            name: st.session_state[name], "sentence": sentence["text"], "word": word,
            "source": sentence["source"]}):
        recheck_open()


def save_source(name, source, key):
    """Save a new text for a resume line or record, then check what is open again."""
    text = st.session_state[key]
    if source["type"] == "resume":
        resume = call(name, "PUT", "/resume/latest/line", json={"source": source, "new_text": text})
        if not resume:
            return
        st.session_state["resume_text"] = resume["raw_text"]
    else:
        path = f"/experience/{source['record_id']}"
        record = call(name, "GET", path)
        if not record or not call(name, "PUT", path, json={**record, "content": text}):
            return
    recheck_open()


def set_keep(index, key):
    st.session_state["draft_choices"][index].update(
        keep=st.session_state[key], unticked_here=False)


def set_position(index, key):
    st.session_state["draft_choices"][index]["position_id"] = st.session_state[key] or None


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
    return ":material/person_check:" if sentence["confirmed_words"] else ":material/check:"


def earlier_text(flag):
    """Why a word that was confirmed before is flagged again."""
    earlier = flag.get("earlier_confirmation") or {}
    if earlier.get("reason") == "source_changed":
        employer = f"{earlier['employer']}: " if earlier["employer"] else ""
        return ("You confirmed this word, but the source has changed since. It was: "
                f"{employer}{earlier['source_text']}")
    if earlier.get("reason") == "confirmed_everywhere":
        return "You confirmed this word before, for all your work rather than this source."
    return ""


def is_reason(item):
    return item.get("part") == "reason"


# --- The document ---------------------------------------------------------------------------------

def sentence_buttons(name, part, index, sentences, selected):
    for number, sentence in enumerate(sentences):
        place = (part, index, number)
        st.button(marked(sentence), key=f"pick_{name}_{part}_{index}_{number}", icon=icon(sentence),
                  type="secondary" if place == selected else "tertiary",
                  on_click=select, args=(name, place))


def bullet_groups(draft, positions):
    """The bullets by the position they are placed under, in the order of the document."""
    choices = st.session_state["draft_choices"]
    # Bullets without a position come last, as in the export.
    for position_id in [*filter(None, positions), None]:
        label = positions[position_id]
        group = [index for index in range(len(draft["suggested_bullets"]))
                 if position_of(choices[index], positions) == position_id]
        if group:
            yield label, group


def position_of(choice, positions):
    return choice["position_id"] if choice["position_id"] in positions else None


def order(name, output, positions):
    """Every place of the document that can be selected, from top to bottom."""
    if name == "draft":
        bullets = [index for _, group in bullet_groups(output, positions) for index in group]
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
    st.session_state.setdefault("tick_summary", True)
    include = st.checkbox("**Summary**", key="tick_summary",
                          help="Untick to leave the summary out of the export.")
    sentence_buttons("draft", "summary", 0, draft["summary_sentences"], selected)
    choices = st.session_state["draft_choices"]
    for label, group in bullet_groups(draft, positions):
        st.markdown(f"**{plain(label)}**")
        for index in group:
            key = f"tick_{index}"
            st.session_state.setdefault(key, choices[index]["keep"])
            tick, text = st.columns([1, 16], gap="small")
            with tick:
                st.checkbox(f"Include bullet {index + 1}", key=key,
                            label_visibility="collapsed", on_change=set_keep,
                            args=(index, key))
            with text:
                sentence_buttons("draft", "bullet", index,
                                 draft["suggested_bullets"][index]["sentences"], selected)
    return include


def show_letter(letter, selected):
    for part, index, item, sentences in passages(letter):
        if is_reason(item):
            place = (part, index, 0)
            st.caption("Your reason for changing role")
            st.button(plain(item["text"]), key=f"pick_letter_reason_{index}",
                      icon=":material/edit_note:",
                      type="secondary" if place == selected else "tertiary",
                      on_click=select, args=("letter", place))
            continue
        st.caption(PART_LABELS.get(item.get("part"), f"Paragraph {index + 1}"))
        sentence_buttons("letter", part, index, sentences, selected)


# --- The panel ---------------------------------------------------------------------------------------

def edit_box(name, place, text, key):
    # Leaving the box saves it. The button does so too, to try again after an error.
    save = {"args": (name, place, key, st.session_state[f"{name}_version"])}
    st.text_area("Edit", text, key=key, height=120, on_change=save_edit, **save,
                 help="Checked again when you save. Leave it empty to remove the sentence.")
    st.button("Save and re-check", key=f"save_{key}", on_click=save_edit, **save)


def show_flag(name, place, sentence, flag, key):
    st.text(f"⚑ {flag['word']}: "
            + FLAG_LABELS.get(flag["kind"], flag["kind"]).format(**flag))
    if earlier := earlier_text(flag):
        st.text(earlier)
    if flag["confirmable"]:
        st.button(f"“{plain(flag['word'])}” is accurate for this source", key=f"confirm_{key}",
                  on_click=confirm, args=(name, sentence, flag["word"]),
                  help="Accepted whenever a draft rewrites this source, until you edit the "
                       "source. Manage confirmations in the Experience library tab.")
    elif flag.get("movable"):
        st.button(f"Move to {plain(flag['source_employer'])}", key=f"move_{key}",
                  icon=":material/move_down:", on_click=revise, args=(name, "move", place),
                  help="Moves the sentence to the paragraph about this employer, or to a new one.")


def show_source(name, place, source, key):
    if not source:
        st.text("No clear match in your sources.")
        return
    record = f"Record E{source['record_id']}" if source["type"] == "evidence" else "Resume line"
    st.caption(plain(", ".join(p for p in (record, source["employer"]) if p)))
    st.text(source["text"])
    with st.container(horizontal=True):
        st.button("Use the source's wording", key=f"wording_{key}", on_click=revise,
                  args=(name, "source_wording", place), kwargs={"source": source})
        with st.popover("Edit source", icon=":material/edit_note:"):
            st.caption(("Saves a new version of your resume text." if source["type"] == "resume"
                        else "Updates the record in your Experience library.")
                       + " Confirmations given for this source lapse.")
            source_key = f"source_{key}"
            st.text_area("Source text", source["text"], key=source_key, height=120)
            st.button("Save source and re-check", key=f"save_{source_key}", type="primary",
                      on_click=save_source, args=(name, source, source_key))


def show_sentence(name, place, sentence, version):
    # A new version gives fresh boxes, so none shows the text from before a change.
    key = f"{name}_{version}_" + "_".join(map(str, place))
    for number, flag in enumerate(sentence["flags"]):
        show_flag(name, place, sentence, flag, f"{key}_{number}")
    if any(not flag["confirmable"] and not flag.get("movable") for flag in sentence["flags"]):
        st.caption("Without a button, a flag cannot be confirmed: change the sentence, or its "
                   "source if that is incomplete.")
    if sentence.get("judge") == "flagged":
        st.text(f"⚑ {JUDGE_FLAG}")
    if sentence["confirmed_words"]:
        st.text("Confirmed by you: " + ", ".join(sentence["confirmed_words"]))
    if not sentence["needs_attention"]:
        st.caption("No open flags.")
    st.markdown("**Source**")
    show_source(name, place, sentence.get("source"), key)
    edit_box(name, place, sentence["text"], f"edit_{key}")


def show_add(place, reason, version):
    with st.expander("Add your own sentence"):
        key = f"add_{version}"
        st.text_area("Your sentence", key=key, height=80,
                     help="Checked like the rest, so a claim your sources do not show is flagged.")
        with st.container(horizontal=True):
            if not reason:
                st.button("Add after this sentence", key=f"after_{key}", on_click=add_text,
                          args=("letter", place, key))
            st.button("Add as a new paragraph", key=f"paragraph_{key}", on_click=add_text,
                      args=("letter", (*place[:2], None), key))


def show_placement(index, item, evidence_index, positions):
    choice = st.session_state["draft_choices"][index]
    key = f"place_{index}"
    # 0 stands for no position, since a box holding None shows as not filled in.
    st.session_state.setdefault(key, position_of(choice, positions) or 0)
    st.selectbox("Place under", [position_id or 0 for position_id in positions],
                 format_func=lambda shown: positions[shown or None], key=key,
                 on_change=set_position, args=(index, key), help="Used by the Classic and Compact templates.")
    show_cited(item, evidence_index)


def show_cited(item, evidence_index):
    st.caption("Cited records: " + (", ".join(
        plain(f"E{i} ({evidence_index.get(str(i), 'not supplied')})")
        for i in item.get("evidence_ids", [])) or "none (resume only)"))


# --- Both ------------------------------------------------------------------------------------------------

def review(name, positions=None):
    """Show the draft or letter of the session with its panel. positions are the labels by id
    that a bullet can be placed under. Returns whether the summary is included."""
    output = st.session_state[name]
    version = st.session_state.get(f"{name}_version", 0)
    error = st.session_state.pop(f"{name}_error", None)
    if isinstance(error, str):
        st.error(error)
    elif error is not None:
        show_error(error)
    places = order(name, output, positions)
    flagged = [place for place, s in places if s and s["needs_attention"]]
    ids = [place for place, _ in places]
    selected = st.session_state.get(f"{name}_selected")
    if selected not in ids:
        selected = (flagged or ids or [None])[0]
        select(name, selected)
    count = output["validation_summary"]["sentences"]
    st.markdown(f"**{len(flagged)} of {count} sentences need your attention.**" if flagged
                else f"**No open flags in {count} sentences.**")
    include = True
    st.html(STYLE)
    document, panel = st.columns([3, 2], gap="medium")
    with document, st.container(border=True, key=f"document_{name}"):
        if name == "draft":
            include = show_draft(output, positions, selected)
        else:
            show_letter(output, selected)
    with panel, st.container(border=True, key=f"panel_{name}"):
        later = [p for p in flagged if selected and ids.index(p) > ids.index(selected)]
        others = [p for p in later + flagged if p != selected]
        st.button("Next flag", key=f"next_{name}", icon=":material/arrow_forward:",
                  disabled=not others, on_click=select, args=(name, others[0] if others else None))
        if selected:
            show_selected(name, output, selected, dict(places)[selected], version, positions)
    return include


def show_selected(name, output, place, sentence, version, positions):
    part, index, _ = place
    if sentence:
        show_sentence(name, place, sentence, version)
    else:
        st.caption("Your own words, not checked. An edit here changes this letter only.")
        edit_box(name, place, output["paragraphs"][index]["text"], f"edit_reason_{version}")
    if part == "bullet":
        show_placement(index, output["suggested_bullets"][index],
                       output.get("evidence_index", {}), positions)
    elif part == "paragraph":
        if sentence:
            show_cited(output["paragraphs"][index], output.get("evidence_index", {}))
        show_add(place, not sentence, version)


def chosen_bullets(draft):
    return [{"text": item["proposed_bullet"], "position_id": choice["position_id"]}
            for item, choice in zip(draft["suggested_bullets"], st.session_state["draft_choices"])
            if choice["keep"]]


def draft_with_choices(draft):
    """The draft with the user's placement of each bullet, for an evaluation case."""
    return {**draft, "suggested_bullets": [
        {**item, "suggested_position_id": choice["position_id"]} for item, choice
        in zip(draft["suggested_bullets"], st.session_state["draft_choices"])]}


def export_warning(name, output, include_summary=True):
    """Warn about the flagged sentences that the export will contain."""
    count = 0
    for part, index, _, sentences in passages(output):
        if (part == "paragraph" or part == "summary" and include_summary
                or part == "bullet" and st.session_state["draft_choices"][index]["keep"]):
            count += attention(sentences)
    if count:
        st.warning(f"{count} flagged sentence(s) will be in this export. You can still build it.")
