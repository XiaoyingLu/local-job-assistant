import json
import re
from backend.app.config import settings
from backend.app.ollama_client import generate
from backend.app.matching import GENERIC_KEYS, SCOPE_KEYS, canonical, key_set, keyed_terms

STOPWORDS = {
    "and", "or", "the", "a", "an", "to", "of", "in", "for", "with", "on",
    "by", "is", "are", "be", "as", "will", "you", "your", "we", "our",
    "this", "that", "from", "have", "has", "experience", "work", "working"
}

def terms(text: str) -> set[str]:
    # Strip sentence punctuation so "Kubernetes." matches "Kubernetes", while
    # keeping inner dots and symbols such as "node.js", "c++" and "c#".
    tokens = (token.rstrip(".-").lower() for token in re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{1,}", text))
    return {token for token in tokens if len(token) > 1 and token not in STOPWORDS}

def baseline_match(job_description: str, resume_text: str) -> dict:
    """Keyword overlap that treats plurals, verb forms and known synonyms as matches."""
    job_keys = keyed_terms(job_description, terms(job_description))
    resume_keys = key_set(resume_text, terms(resume_text))
    matched = sorted(word for key, word in job_keys.items() if key in resume_keys)
    missing = sorted(word for key, word in job_keys.items() if key not in resume_keys)
    return {
        "matched_keywords": matched,
        "potential_gaps": missing,
        "keyword_overlap": round(len(matched) / max(len(job_keys), 1) * 100)
    }

def analyze_job(description: str) -> dict:
    prompt = f"""
Analyze this job description. Extract a concise role summary, concrete requirements,
and keywords. Do not infer requirements absent from the text.
Return JSON: role_summary (string), requirements (array of objects with requirement,
importance [must-have/important/nice-to-have], keywords [array]), keywords (array).

JOB DESCRIPTION:
{description}
"""
    raw = generate(prompt, json_mode=True, model=settings.model_for("analyze"))
    try:
        data = json.loads(raw)
        if not isinstance(data.get("requirements"), list):
            raise ValueError("Missing requirements array")
        return data
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Invalid job analysis JSON: {raw}") from exc

def format_evidence(item: dict) -> str:
    """One evidence line, labelled [E<id>] so the model can cite it. An item without an
    evidence_note (see sentence_checks.without_notes) gets no note."""
    line = (
        f"[E{item['id']}] Company: {item['company']} | Project: {item['project']} | "
        f"Role: {item['role']} | Category: {item['category']} | "
        f"Details: {item['content']} | Skills: {', '.join(item['skills'])}"
    )
    return line + (f" | Evidence note: {item['evidence_note']}" if "evidence_note" in item else "")

# Each rule targets a failure seen in evals (see evals/cases): scope_inflation,
# invented_metrics, mixed facts, and job requirements copied into claims.
TAILOR_RULES = """\
1. Keep the strength of each source verb. If the source says contributed to, helped,
   supported, participated in, assisted or reviewed, keep that meaning. Write led,
   owned, managed, mentored, designed, architected, spearheaded or directed only if the
   source uses that word for the same work. Reviewing code is not mentoring.
2. Use only numbers that appear in the source, unchanged. Do not add percentages,
   counts, team sizes, durations or uptime figures, and do not estimate or round to a
   new value. If the source gives no number, write the bullet without one.
3. Each bullet rewrites one resume line or the evidence records it cites. Do not
   combine facts from different lines, jobs or records into one bullet.
4. A job requirement that the source does not show goes in gaps, never in a bullet,
   the summary or keywords_to_consider, even if it is worded as familiarity.
5. Rewording is fine (choose the job's terms where they mean the same thing), but it
   must not add skills, tools, scope or seniority.
6. Do not add outcomes, benefits or abilities the source does not state, such as
   "ensuring reliability", "improving efficiency" or "demonstrating my ability to ...".
   State what was done and the result the source gives, and stop there."""

# Wording rules for drafts that restate source facts. They follow the six rules of a resume
# (TAILOR_RULES) or a short letter.
WORDING_RULES = """\
7. Keep the label on study and unpaid work. If the source calls something coursework,
   a course project, volunteering, a side project or a hobby, in its text or in the
   heading above it, every sentence about it must say so, with the source's own word:
   "As coursework, built a weather app in Kotlin", or for a line under the heading SIDE
   PROJECTS, "As a side project, built ...". Never use another label than the source's.
8. Do not praise the work or the applicant with words the source does not use, such as
   complex, robust, advanced, strong, proven, adept, skilled, expert or extensive.
9. The job description tells you which source facts to choose. Its phrases describe the
   employer's work, not the applicant's. Never write one as something the applicant did,
   knows or is able to do, unless a source fact describes that same activity."""

# TAILOR_RULES plus rules against general claims, which held most of the unsupported
# claims in drafts for solutions engineer and data analyst jobs.
RESTATE_RULES = TAILOR_RULES + "\n" + WORDING_RULES + """
10. The summary has two or three short sentences. The first gives the held job title and
   the years of experience exactly as the source states them. Each other sentence
   restates one or two particular pieces of work from the source that matter most for
   this job, for example "Built a booking page in Vue and wrote its unit tests". Do not
   write general descriptions such as "experienced in ...", "skilled in ...",
   "background in ..." or "ability to ...". Do not mention the target job."""

def tailor_resume(job_description: str, resume_text: str, evidence: list[dict],
                  accepted: dict[str, set[str]] | None = None,
                  rules: str = TAILOR_RULES) -> dict:
    """Generate a tailored draft from the resume and verified evidence records.

    Each item in evidence is a serialized experience record (with id). The model
    must cite record ids per bullet; the result is then checked by validate_draft.
    """
    if evidence:
        evidence_block = "\n".join(format_evidence(item) for item in evidence)
        valid_ids = ", ".join(str(item["id"]) for item in evidence)
        id_rule = f"The only valid evidence ids are: {valid_ids}. Never cite any other id."
    else:
        evidence_block = "(No separate evidence records)"
        id_rule = "There are no evidence records, so evidence_ids must always be []."
    prompt = f"""
Tailor the resume for the target job. Use only facts explicitly present in the source
resume or evidence. Preserve employer names, dates, technologies and metrics.
Each evidence record starts with an id such as [E12]. {id_rule}

Rules for every bullet and the summary:
{rules}

Return JSON with:
- summary: proposed professional summary
- suggested_bullets: array of objects with original_context, proposed_bullet,
  evidence_used (short explanation), evidence_ids (array of the integer ids of the
  evidence records the bullet relies on, e.g. [12]; empty if it relies only on the resume)
- keywords_to_consider: array of source-supported terms
- gaps: array of requirements not evidenced in the source

JOB DESCRIPTION:
{job_description}

SOURCE RESUME:
{resume_text}

EXPERIENCE EVIDENCE:
{evidence_block}
"""
    raw = generate(prompt, json_mode=True, model=settings.model_for("tailor"))
    try:
        data = json.loads(raw)
        for key in ("summary", "suggested_bullets", "keywords_to_consider", "gaps"):
            if key not in data:
                raise ValueError(f"Missing {key}")
        if not isinstance(data["suggested_bullets"], list):
            raise ValueError("suggested_bullets must be an array")
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Invalid tailoring JSON: {raw}") from exc
    return validate_draft(data, job_description, resume_text, evidence, accepted)

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")

def numbers(text: str) -> set[str]:
    """Numeric facts in text, normalized so 1,200 and 1200 compare equal."""
    return {match.replace(",", "") for match in NUMBER_RE.findall(text or "")}

# Citations the model sometimes writes into the text itself: "(E11)", "[E3, E4]".
INLINE_CITATION_RE = re.compile(r"\s*[\[(]\s*E\d+(?:\s*[,;]\s*E?\d+)*\s*[\])]")

def split_inline_citations(text: str) -> tuple[str, list[int]]:
    """Remove inline evidence citations from text and return them as ids, so "(E11)"
    is neither exported nor read as the number 11."""
    ids = [int(i) for match in INLINE_CITATION_RE.findall(text) for i in re.findall(r"\d+", match)]
    return INLINE_CITATION_RE.sub("", text).strip(), ids

def parse_evidence_ids(value) -> list[int]:
    """Accept ids as ints or strings such as 'E12' or '12'."""
    if not isinstance(value, list):
        value = [value] if value not in (None, "") else []
    ids = []
    for entry in value:
        match = re.search(r"\d+", str(entry))
        if match and int(match.group()) not in ids:
            ids.append(int(match.group()))
    return ids

def evidence_source_text(item: dict) -> str:
    return (
        f"{item['company']} {item['project']} {item['role']} {item['content']} "
        f"{' '.join(item['skills'])} {item['start_date']} {item['end_date']}"
    )

def specific_keys(text: str) -> set[str]:
    """Canonical keys of the non-generic words in text, plus its numbers."""
    return (key_set(text, terms(text)) - GENERIC_KEYS) | numbers(text)

BULLET_MARKS = " \t-•*·∗‣▪◦●"
BULLET_START_RE = re.compile(r"^\s*[-•*·∗‣▪◦●](?:\s|$)")

def is_heading(line: str) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", line)
    return len(letters) >= 4 and letters.isupper()

# Words a wrapped line can stop on in the middle of a phrase.
CONTINUATION_WORDS = frozenset(
    "and or of with to the a an for in on at by from using across into via as that "
    "which including between within over through".split())

def ends_mid_phrase(line: str) -> bool:
    line = line.rstrip()
    if line.endswith((",", "&", "-", "–", "/")):
        return True
    words = line.split()
    return bool(words) and words[-1] in CONTINUATION_WORDS

def resume_lines(resume_text: str) -> list[str]:
    """The resume's logical lines: one per bullet, heading or paragraph.

    Text extracted from PDFs wraps one bullet over several lines, sometimes with
    the bullet mark on a line of its own. A line continues the previous one only
    when the wrap is evident: it starts in lower case or with a digit, or the
    previous line stops mid-phrase (on a comma or a word such as "and", "of" or
    "using"). A bullet mark, a blank line or an upper-case heading such as WORK
    EXPERIENCE always starts a new line, so lines without bullet marks or
    closing periods (as in DOCX uploads) stay separate."""
    return [text for text, _, _ in resume_line_spans(resume_text)]

def resume_line_spans(resume_text: str) -> list[tuple[str, int, int]]:
    """The lines of resume_lines, each with the first and last line of the text it takes up."""
    units: list[tuple[str, int, int]] = []
    current, first, last = "", 0, 0
    for number, raw in enumerate(resume_text.splitlines()):
        if not raw.strip():
            if current:
                units.append((current, first, last))
            current = ""
            continue
        marked = bool(BULLET_START_RE.match(raw))
        text = raw.strip(BULLET_MARKS)
        if not current:
            current, first = text, number
        elif (not marked and not is_heading(text) and not is_heading(current)
              and (re.match(r"[a-z0-9]", text) or ends_mid_phrase(current))):
            current = f"{current} {text}".strip()
        else:
            units.append((current, first, last))
            current, first = text, number
        last = number
    if current:
        units.append((current, first, last))
    return units

def best_resume_line(text: str, resume_text: str, min_shared: int = 2) -> str | None:
    """The resume line a statement most likely rewrites, by shared specific words
    and numbers. None when no line shares at least min_shared, since then the
    source cannot be identified with any confidence."""
    wanted = specific_keys(text)
    best, best_score = None, 0
    for line in resume_lines(resume_text):
        score = len(wanted & specific_keys(line))
        if score > best_score:
            best, best_score = line, score
    return best if best_score >= min_shared else None

def mixed_source_terms(text: str, valid_ids: list[int], resume_text: str,
                       evidence_by_id: dict[int, dict]) -> list[str]:
    """Specific words and numbers missing from a statement's own source but present
    in another source: a sign that facts from different work were combined.

    The own source is the cited records when the statement cites any; otherwise
    the resume line it most likely rewrites (see best_resume_line). A statement
    whose specific words all come from one resume line is not mixed, even if it
    cites a record by mistake. Generic resume words ("improved", "team") are ignored.
    """
    line = best_resume_line(text, resume_text)
    if line is not None and specific_keys(text) <= specific_keys(line):
        return []
    if valid_ids:
        own_text = " ".join(evidence_source_text(evidence_by_id[i]) for i in valid_ids)
        other_text = resume_text
    else:
        if line is None:
            return []
        own_text = line
        other_text = "\n".join(l for l in resume_lines(resume_text) if l != own_text)
    other_text += " " + " ".join(
        evidence_source_text(item) for i, item in evidence_by_id.items() if i not in valid_ids
    )
    own_keys = key_set(own_text, terms(own_text))
    other_keys = key_set(other_text, terms(other_text))
    mixed = {
        word for key, word in keyed_terms(text, terms(text)).items()
        if key not in GENERIC_KEYS and key not in own_keys and key in other_keys
    }
    mixed |= (numbers(text) - numbers(own_text)) & numbers(other_text)
    return sorted(mixed)

# Outcome clauses: ", ensuring data accuracy", ", improving system performance",
# "showcasing my ability to optimize workflows". Models add them to make a claim
# sound bigger; they are made of common words, so the job-term check misses them.
OUTCOME_VERBS = (
    "ensuring|improving|enabling|driving|delivering|reducing|increasing|enhancing|"
    "streamlining|optimizing|boosting|accelerating|maximizing|minimizing|supporting|"
    "strengthening|resulting in|leading to|contributing to|showcasing|demonstrating|"
    "highlighting|reflecting"
)
# A clause runs to the next comma, period or semicolon, except inside a number
# such as 4,000 or 2.5.
CLAUSE_END = r"(?:[^,.;]|[,.](?=\d))*"
OUTCOME_RE = re.compile(
    rf"(?:,|\bto|\band|\bwhich)\s+(?:thereby\s+|directly\s+)?((?:{OUTCOME_VERBS})\b{CLAUSE_END})"
    rf"|\b((?:my |the )?(?:ability|proficiency|expertise|capacity) (?:to|in) {CLAUSE_END})",
    re.IGNORECASE,
)
# Filler inside such clauses that claims nothing by itself.
OUTCOME_FILLER = frozenset(canonical(w) for w in (
    "team teams company business users customers organization stakeholders ability "
    "proficiency expertise capacity my their our through during use using making via "
    "across within while including other various overall system systems rate rates "
    "reduction reductions increase increases improvement improvements decrease "
    "was were been being is are this that these those it".split()
))

def unsupported_outcomes(text: str, source_keys: set[str],
                         ignore_keys: frozenset[str] | set[str] = frozenset()
                         ) -> tuple[list[str], list[str]]:
    """Words in outcome clauses that no source contains, and those clauses.

    A clause such as "reducing failures by 35%" passes when its words are in the
    sources; "ensuring data accuracy" is reported when "accuracy" is not.
    """
    words, clauses = set(), []
    for match in OUTCOME_RE.finditer(text or ""):
        clause = (match.group(1) or match.group(2)).strip()
        verb = clause.split()[0].lower()
        # keyed_terms keeps phrases such as "machine learning" together.
        missing = {
            word for key, word in keyed_terms(clause, terms(clause)).items()
            if word != verb and key not in source_keys
            and key not in OUTCOME_FILLER and key not in ignore_keys
            and not word.isdigit()
        }
        if missing:
            words |= missing
            clauses.append(clause)
    return sorted(words), clauses

# Main-clause actions: "Coordinated the transition", "I designed workflows for ...",
# "I have led", "built and deployed". A model upgrades the verb of a claim ("helped
# with" becomes "coordinated") with common words that the job-term check misses, so
# each action verb is compared with the statement's own source.
IRREGULAR_PAST = frozenset(
    "led built ran wrote drove made took oversaw grew won began taught brought held "
    "kept sold found rebuilt rewrote set spun".split())
# Present-tense verbs that claim scope: "I lead", "Own the pipeline".
PRESENT_ACTIONS = frozenset(
    "lead own manage architect design drive oversee spearhead mentor coordinate "
    "direct build develop".split())
# Words between the subject and its verb: "I have also led", "I've recently built".
SUBJECT_FILLER = frozenset(
    "also have had has then successfully recently previously directly personally "
    "independently further later often".split())
# Words ending in -ed that are rarely the verb of a claim.
NOT_ACTIONS = frozenset(
    "need speed seed feed based related embedded advanced distributed detailed "
    "experienced skilled dedicated varied limited interested excited red bed".split())
# Verbs that claim no more than the source can: never an embellishment.
NEUTRAL_ACTIONS = frozenset(canonical(w) for w in (
    "worked contributed helped supported assisted participated collaborated gained "
    "learned applied used completed joined served started focused".split()))
# Verbs that claim design, ownership or leadership. One of these must come from
# the statement's own source; rewording "wrote" as "developed" is fine, but
# "contributed to" as "coordinated" or "designed" is not.
STRONG_ACTIONS = frozenset(canonical(w) for w in (
    "lead own manage architect design spearhead direct oversee mentor drive coordinate "
    "head establish pioneer champion orchestrate initiate launch supervise train coach "
    "guide define redesign modernize transform".split()))
# Verbs of a minor part in the work. When the own source uses one, any other
# active verb ("migrated" for "assisted with the migration") is an upgrade.
WEAK_ACTIONS = frozenset(canonical(w) for w in (
    "contributed helped assisted supported participated reviewed shadowed".split()))
# Verbs that say the same thing: rewording "cut latency" as "reduced latency" is fine.
ACTION_SYNONYMS = {
    canonical(word): canonical(group.split()[0])
    for group in (
        "reduce cut lower decrease shorten minimize",
        "improve enhance boost strengthen",
        "increase raise grow expand",
        "write author",
        "migrate move port",
        "automate script",
        "fix resolve",
    )
    for word in group.split()
}
SENTENCE_RE = re.compile(r"(?<=[.!?;])\s+")

def action_key(word: str) -> str:
    key = canonical(word)
    return ACTION_SYNONYMS.get(key, key)

def looks_like_action(word: str, present: bool) -> bool:
    word = word.lower()
    if word in NOT_ACTIONS or "-" in word or "'" in word:
        return False
    return (word in IRREGULAR_PAST or (word.endswith("ed") and len(word) >= 5)
            or (present and word in PRESENT_ACTIONS))

def action_verbs(sentence: str) -> list[str]:
    """The verbs of a sentence's main clauses: the first word of a resume bullet,
    the verb after "I" or "we", and verbs joined to them by "and"."""
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", sentence.replace("’", "'"))
    lowered = [w.lower() for w in words]
    starts = [0] + [i + 1 for i, w in enumerate(lowered) if w in ("i", "we", "i've", "we've")]
    found: list[int] = []
    for start in starts:
        i = start
        perfect = False
        while i < len(words) and lowered[i] in SUBJECT_FILLER:
            perfect = perfect or lowered[i] in ("have", "has", "had")
            i += 1
        # After "have" the verb is a past participle: "I have direct experience"
        # claims no action, "I have directed" does.
        if i < len(words) and i not in found and looks_like_action(words[i], present=not perfect):
            found.append(i)
    if found:
        # "designed and built", "built the API and automated deployments"
        for i in range(found[0] + 1, len(words) - 1):
            if lowered[i] == "and":
                j = i + 1
                while j < len(words) - 1 and lowered[j] in SUBJECT_FILLER:
                    j += 1
                if j not in found and looks_like_action(words[j], present=False):
                    found.append(j)
    return [words[i] for i in sorted(found)]

def source_actions(text: str) -> set[str]:
    """Action keys of the verbs a source uses: the verbs of its main clauses and
    every past-tense word. Nouns do not count, so "contributed to the design"
    does not support "designed"."""
    keys = set()
    for unit in resume_lines(text or ""):
        for sentence in SENTENCE_RE.split(unit):
            keys |= {action_key(v) for v in action_verbs(sentence)}
    keys |= {action_key(w) for w in re.findall(r"[A-Za-z][A-Za-z'-]*", text or "")
             if looks_like_action(w, present=False)}
    return keys

def own_sources(sentence: str, cited_texts: list[str], resume_text: str) -> list[str]:
    """A sentence's own sources: the cited records that share at least two specific words
    with it, and the resume line it most likely rewrites."""
    wanted = specific_keys(sentence)
    line = best_resume_line(sentence, resume_text)
    return [t for t in cited_texts if len(wanted & specific_keys(t)) >= 2] + ([line] if line else [])

def unsupported_actions(text: str, cited_texts: list[str], resume_text: str,
                        all_sources: str,
                        ignore_keys: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Main-clause verbs that upgrade what the statement's own source says.

    The own source of each sentence is the resume line it most likely rewrites (see
    best_resume_line) plus the cited records that share at least two specific words
    with it. A verb is reported when the own source does not use it and either it
    claims design, ownership or leadership (STRONG_ACTIONS) or the own source
    describes a minor part (WEAK_ACTIONS). So "I designed workflows for agent
    orchestration" is reported when the line about orchestration says "built", even
    if the resume says "designed" about other work.

    When no own source is found, strong verbs are compared with all cited records,
    or with every source when none is cited, and the minor-part rule is not applied:
    a weak verb somewhere else says nothing about this statement."""
    missing = set()
    for sentence in SENTENCE_RE.split(text or ""):
        verbs = action_verbs(sentence)
        if not verbs:
            continue
        own_text = " ".join(own_sources(sentence, cited_texts, resume_text))
        own_keys = source_actions(own_text)
        minor_part = bool({canonical(w) for w in own_keys} & WEAK_ACTIONS)
        if not own_text:
            own_keys = source_actions(" ".join(cited_texts) or all_sources)
        for verb in verbs:
            key = canonical(verb)
            if (key in NEUTRAL_ACTIONS or key in ignore_keys
                    or action_key(verb) in own_keys):
                continue
            if key in STRONG_ACTIONS or minor_part:
                missing.add(verb.lower())
    return sorted(missing)

# Self-praise that no source states. Letters report it even when the job description
# does not use the word, unlike other job terms (always_check in check_claim).
PRAISE_KEYS = frozenset(canonical(w) for w in (
    "expert", "expertise", "proficient", "proficiency", "robust"))

def all_source_text(resume_text: str, evidence_by_id: dict[int, dict]) -> str:
    return resume_text + " " + " ".join(
        f"{e['company']} {e['project']} {e['role']} {e['content']} {' '.join(e['skills'])}"
        for e in evidence_by_id.values()
    )

def check_claim(text: str, cited_ids: list[int], job_description: str, resume_text: str,
                evidence_by_id: dict[int, dict], check_mixing: bool = True,
                ignore_keys: frozenset[str] | set[str] = frozenset(),
                always_check: frozenset[str] | set[str] = frozenset()) -> dict:
    """Deterministic checks for one generated statement.

    - invalid_evidence_ids: cited ids that were not supplied to the model
    - unsupported_numbers: numbers absent from the resume and the cited evidence
    - unsupported_job_terms: job-description terms absent from every source, which
      often means a requirement was copied into the claim without evidence (generic
      resume words such as "team" or "service" are ignored)
    - mixed_source_terms: specific words found only in sources other than the
      statement's own (see mixed_source_terms)
    - unsupported_outcomes: words in an added outcome clause (", ensuring data
      accuracy") that no source contains; outcome_clauses holds the clauses
    - unsupported_actions: main-clause verbs ("coordinated", "designed") that the
      statement's own source does not use (see unsupported_actions)

    ignore_keys are canonical keys never reported as unsupported job terms (used for
    cover-letter phrasing such as "join" or "opportunity"). always_check are keys
    reported when no source has them, even if the job description does not either.
    """
    valid_ids = [i for i in cited_ids if i in evidence_by_id]
    cited_text = " ".join(
        f"{evidence_by_id[i]['content']} {evidence_by_id[i]['start_date']} {evidence_by_id[i]['end_date']}"
        for i in valid_ids
    )
    all_sources = all_source_text(resume_text, evidence_by_id)
    job_keys = key_set(job_description, terms(job_description))
    source_keys = key_set(all_sources, terms(all_sources))
    unsupported_terms = {
        word for key, word in keyed_terms(text, terms(text)).items()
        if (key in job_keys or key in always_check)
        and key not in source_keys and key not in ignore_keys
        and (key not in GENERIC_KEYS or key in SCOPE_KEYS)
    }
    # Words already reported as job terms are not repeated as outcomes.
    outcome_words, outcome_clauses = unsupported_outcomes(
        text, source_keys, set(ignore_keys) | {canonical(w) for w in unsupported_terms})
    actions = unsupported_actions(
        text, [evidence_source_text(evidence_by_id[i]) for i in valid_ids],
        resume_text, all_sources,
        set(ignore_keys) | {canonical(w) for w in unsupported_terms}
        | {canonical(w) for w in outcome_words})
    result = {
        "invalid_evidence_ids": [i for i in cited_ids if i not in evidence_by_id],
        "unsupported_numbers": sorted(numbers(text) - numbers(resume_text + " " + cited_text)),
        "unsupported_job_terms": sorted(unsupported_terms),
        "mixed_source_terms": (
            mixed_source_terms(text, valid_ids, resume_text, evidence_by_id)
            if check_mixing else []
        ),
        "unsupported_outcomes": outcome_words,
        "outcome_clauses": outcome_clauses,
        "unsupported_actions": actions,
    }
    result["needs_review"] = any(result.values())
    return result

# Flags the user may confirm as accurate. Unsupported numbers and invalid evidence
# ids are not acceptable: they need a fix in the sources or the bullet.
ACCEPTABLE_KINDS = ("unsupported_job_terms", "mixed_source_terms", "unsupported_outcomes",
                    "unsupported_actions")
FLAG_KINDS = ("invalid_evidence_ids", "unsupported_numbers") + ACCEPTABLE_KINDS

def apply_accepted(validation: dict, accepted: dict[str, set[str]] | None) -> dict:
    """Move flagged words the user has confirmed into accepted_terms and recompute
    needs_review. accepted maps a flag kind to canonical keys of confirmed words."""
    validation["accepted_terms"] = []
    for kind in ACCEPTABLE_KINDS:
        keys = (accepted or {}).get(kind, set())
        kept = []
        for word in validation.get(kind, []):
            if canonical(str(word)) in keys:
                validation["accepted_terms"].append(str(word))
            else:
                kept.append(word)
        validation[kind] = kept
    validation["accepted_terms"] = sorted(set(validation["accepted_terms"]))
    # Keep only the outcome clauses that still contain an unconfirmed word.
    remaining = {w.lower() for w in validation.get("unsupported_outcomes", [])}
    validation["outcome_clauses"] = [
        clause for clause in validation.get("outcome_clauses", [])
        if remaining & {w.lower() for w in terms(clause)}
    ]
    validation["needs_review"] = any(validation.get(kind) for kind in FLAG_KINDS)
    return validation

def evidence_index(evidence: list[dict]) -> dict[str, str]:
    """Short labels for the supplied records, keyed by id, for display and recheck."""
    return {
        str(item["id"]): " — ".join(
            p for p in (item["project"] or item["company"], item["role"]) if p
        ) or item["category"]
        for item in evidence
    }

def validate_draft(draft: dict, job_description: str, resume_text: str,
                   evidence: list[dict], accepted: dict[str, set[str]] | None = None) -> dict:
    """Normalize evidence references and attach validation results to the draft.

    accepted holds words the user confirmed as accurate (see apply_accepted).
    """
    evidence_by_id = {item["id"]: item for item in evidence}
    bullets = []
    for item in draft.get("suggested_bullets", []):
        if not isinstance(item, dict):
            item = {"proposed_bullet": str(item)}
        # Left by the sentence checks if the job's kind of role was changed since.
        item.pop("sentences", None)
        item["proposed_bullet"], inline_ids = split_inline_citations(
            str(item.get("proposed_bullet", "")))
        item["evidence_ids"] = parse_evidence_ids(
            parse_evidence_ids(item.get("evidence_ids")) + inline_ids)
        item["validation"] = apply_accepted(check_claim(
            item["proposed_bullet"], item["evidence_ids"],
            job_description, resume_text, evidence_by_id
        ), accepted)
        bullets.append(item)
    draft["suggested_bullets"] = bullets
    draft.pop("summary_sentences", None)
    # The summary may draw on any supplied record, so check it against all of them.
    draft["summary"] = split_inline_citations(str(draft.get("summary", "")))[0]
    draft["summary_validation"] = apply_accepted(check_claim(
        str(draft.get("summary", "")), sorted(evidence_by_id), job_description, resume_text,
        evidence_by_id, check_mixing=False
    ), accepted)
    draft["evidence_index"] = evidence_index(evidence)
    draft["validation_summary"] = {
        "bullets": len(bullets),
        "bullets_needing_review": sum(b["validation"]["needs_review"] for b in bullets),
        "bullets_with_evidence": sum(bool(b["evidence_ids"]) for b in bullets),
    }
    return draft

def suggest_positions(draft: dict, evidence: list[dict], positions: list[dict]) -> dict:
    """Suggest which work-history position each bullet belongs under.

    Uses the company (and role, to break ties) of the first cited evidence record;
    for resume-only bullets, a position whose company is named in the bullet or its
    original context. Leaves suggested_position_id as None when nothing matches,
    so the bullet goes under Selected Highlights unless the user places it.
    """
    evidence_by_id = {item["id"]: item for item in evidence}

    def norm(value):
        return re.sub(r"\s+", " ", (value or "").strip().lower())

    for bullet in draft.get("suggested_bullets", []):
        bullet["suggested_position_id"] = None
        cited = [evidence_by_id[i] for i in bullet.get("evidence_ids", []) if i in evidence_by_id]
        candidates = []
        if cited and norm(cited[0]["company"]):
            record = cited[0]
            candidates = [p for p in positions if norm(p["company"]) == norm(record["company"])]
            by_role = [p for p in candidates if norm(p["title"]) == norm(record["role"])]
            candidates = by_role or candidates
        else:
            context = norm(f"{bullet.get('original_context', '')} {bullet.get('proposed_bullet', '')}")
            candidates = [
                p for p in positions
                if norm(p["company"]) and re.search(
                    rf"(?<![a-z0-9]){re.escape(norm(p['company']))}(?![a-z0-9])", context
                )
            ]
        if candidates:
            bullet["suggested_position_id"] = candidates[0]["id"]
    return draft


# Words a cover letter uses to talk about the application itself. Job descriptions
# often contain them too, but in a letter they claim no skill or scope.
LETTER_WORDS = {
    "join", "opportunity", "mission", "role", "position", "company", "team", "excited",
    "excite", "passion", "passionate", "apply", "interest", "interested", "believe",
    "look", "forward", "welcome", "value", "values", "culture", "grow", "growth", "learn",
    "hire", "hiring", "candidate", "contribute", "eager", "thrilled", "fit", "bring",
    "impact", "goal", "goals", "vision", "product", "customers", "people", "strong",
    "emphasis", "align", "aligns", "requirement", "requirements", "require", "requires",
    "required", "need", "needs", "demonstrate", "reflect", "ability", "hands-on",
    "makes", "allow", "further", "furthermore", "closely", "well", "intersection",
}
LETTER_KEYS = frozenset(canonical(word) for word in LETTER_WORDS)

# A phrase about the employer: "your emphasis on security and auditability",
# "your mission of empowering institutions". It runs to the end of the sentence,
# or to the first word where the candidate's own claim resumes: I, my, me, or a
# word that starts a new clause (because, since, having, while, where, so).
EMPLOYER_PHRASE_RE = re.compile(
    r"\byour\b(?:(?!\b(?:I|my|me|mine|myself|because|since|having|while|whereas|where|so)\b)"
    r"(?:[^.;!?]|[.,](?=\d)))*", re.IGNORECASE)

# The rest of a phrase that names what the employer does, without "your". It ends
# where an employer phrase does, and also at words that lead back to the candidate's
# own work ("contribute to the platform with my Kafka skills", "... by running Kafka").
EMPLOYER_REST = (
    r"(?:(?!\b(?:I|my|me|mine|myself|because|since|having|while|whereas|where|so|"
    r"with|by|as|using|through|given|drawing|bringing|leveraging|applying|after)\b)"
    r"(?:[^.;!?]|[.,](?=\d)))*")

# What the candidate hopes to contribute to: "interested in contributing to the
# services that ...". Only wishes count: "I contributed to ..." and "my experience
# contributing to ..." are claims.
PROSPECT_RE = re.compile(
    r"\b(?:interested in|excited (?:to|about)|eager to|keen to|opportunity to|"
    r"look(?:ing)? forward to|(?:allow|enable) me to)\s+(?:\w+ly\s+)?"
    r"contribut(?:e|ing)\s+(?:\w+ly\s+)?to\b" + EMPLOYER_REST, re.IGNORECASE)

# Set phrases of a letter whose words mean something else elsewhere: "I am writing
# to" (not writing documentation), "my background" (not background jobs).
LETTER_PHRASE_RE = re.compile(
    r"(?<=\bI am )writing(?= to\b)|(?<=\bmy )background\b"
    r"(?!\s+(?:jobs?|process\w*|tasks?|workers?|threads?|queues?)\b)", re.IGNORECASE)

def without_employer_phrases(text: str, company: str = "") -> str:
    """Text with phrases describing the employer removed: restating what the job
    asks for claims nothing about the candidate. With a company name, phrases such
    as "Acme's mission of ..." are removed too."""
    text = PROSPECT_RE.sub(" ", EMPLOYER_PHRASE_RE.sub(" ", text))
    if company and company.strip():
        text = re.sub(rf"(?<!\w){re.escape(company.strip())}['’]s?(?!\w)" + EMPLOYER_REST,
                      " ", text, flags=re.IGNORECASE)
    return text

LETTER_RULES = """\
1. Keep the strength of each source verb. If the source says contributed to, helped,
   supported, participated in, assisted or reviewed, keep that meaning. Write led,
   owned, managed, mentored, designed, architected, spearheaded or directed only if the
   source uses that word for the same work. Reviewing code is not mentoring.
2. Use only numbers that appear in the source, unchanged. Do not add percentages,
   counts, team sizes, durations or years of experience that the source does not state.
3. Describe each achievement as it happened in its own job or record; do not merge
   facts from different work into one achievement.
4. Do not claim a job requirement the source does not show, even as familiarity or
   eagerness to use it. List it in gaps instead.
5. Rewording is fine (choose the job's terms where they mean the same thing), but it
   must not add skills, tools, scope or seniority.
6. Do not add outcomes, benefits or abilities the source does not state, such as
   "ensuring reliability", "improving efficiency" or "demonstrating my ability to ...".
   State what was done and the result the source gives, and stop there."""

# The length the letter prompt asks for, in words, and the length below which a
# letter is expanded once from source facts it does not use yet.
LETTER_MIN_WORDS, LETTER_MAX_WORDS = 250, 350
LETTER_EXPAND_BELOW = 200

def letter_sources(evidence: list[dict]) -> tuple[str, str]:
    """The evidence block and the evidence-id rule for a letter prompt."""
    if evidence:
        valid_ids = ", ".join(str(item["id"]) for item in evidence)
        return ("\n".join(format_evidence(item) for item in evidence),
                f"The only valid evidence ids are: {valid_ids}. Never cite any other id.")
    return ("(No separate evidence records)",
            "There are no evidence records, so evidence_ids must always be [].")

def parse_letter(raw: str) -> dict:
    try:
        data = json.loads(raw)
        if not isinstance(data.get("paragraphs"), list) or not data["paragraphs"]:
            raise ValueError("paragraphs must be a non-empty array")
    except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError(f"Invalid cover letter JSON: {raw}") from exc
    for paragraph in data["paragraphs"]:
        if isinstance(paragraph, dict):
            paragraph.pop("part", None)  # only the app says which paragraphs are not the model's
    return {"paragraphs": data["paragraphs"], "gaps": data.get("gaps") or []}

def write_cover_letter(job_description: str, job_title: str, company: str,
                       resume_text: str, evidence: list[dict],
                       accepted: dict[str, set[str]] | None = None,
                       expand: bool | None = None) -> dict:
    """Draft a cover letter body from the resume and verified evidence records.

    Returns paragraphs (each with evidence_ids and a validation) and gaps. The
    greeting, closing and contact details are added at export. Models often write
    much less than asked; a letter under LETTER_EXPAND_BELOW words is expanded once
    from unused source facts (see expand_cover_letter) unless expand is False
    (default: settings.letter_expand).
    """
    evidence_block, id_rule = letter_sources(evidence)
    target = " at ".join(part for part in (job_title.strip(), company.strip()) if part)
    prompt = f"""
Write the body of a cover letter for the role{f" of {target}" if target else ""}.
Use only facts explicitly present in the source resume or evidence. Say what the
company does only as the job description states it; do not invent reasons, products
or values. Each evidence record starts with an id such as [E12]. {id_rule}

Write 3 or 4 short paragraphs, {LETTER_MIN_WORDS} to {LETTER_MAX_WORDS} words in total, in the first person:
an opening that names the role, one or two paragraphs that connect specific source
facts to the job's main requirements, and a short closing. No greeting, sign-off,
name or contact details: they are added later.

Rules for every paragraph:
{LETTER_RULES}

Return JSON with:
- paragraphs: array of objects with text and evidence_ids (array of the integer ids
  of the evidence records the paragraph relies on; empty if only the resume)
- gaps: array of job requirements the sources do not show

JOB DESCRIPTION:
{job_description}

SOURCE RESUME:
{resume_text}

EXPERIENCE EVIDENCE:
{evidence_block}
"""
    raw = generate(prompt, json_mode=True, model=settings.model_for("tailor"))
    letter = validate_letter(parse_letter(raw), job_description, job_title, company,
                             resume_text, evidence, accepted)
    if (settings.letter_expand if expand is None else expand) and \
            letter["length"]["words"] < LETTER_EXPAND_BELOW:
        letter = expand_cover_letter(letter, job_description, job_title, company,
                                     resume_text, evidence, accepted)
    return letter

def letter_words(letter: dict) -> int:
    return sum(len(str(p.get("text", "")).split()) for p in letter.get("paragraphs", []))

YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")

def is_position_line(line: str) -> bool:
    """A job title, employer and dates ("Backend Engineer, Northwind (2019 - Present)"):
    context for the facts below it, not a fact to build a sentence on."""
    return bool(YEAR_RE.search(line)) and len(line.split()) <= 8 and not action_verbs(line)

def unused_source_facts(letter: dict, resume_text: str, evidence: list[dict]) -> list[str]:
    """Resume lines and evidence records the letter does not draw on yet: those
    sharing fewer than two specific words with it. Headings, contact lines and
    lines under five words are left out, and so are cited records."""
    used = specific_keys(" ".join(str(p.get("text", "")) for p in letter.get("paragraphs", [])))
    cited = {i for p in letter.get("paragraphs", []) for i in parse_evidence_ids(p.get("evidence_ids"))}
    facts = []
    for line in resume_lines(resume_text):
        if (is_heading(line) or len(line.split()) < 5 or "@" in line
                or is_position_line(line) or len(specific_keys(line) & used) >= 2):
            continue
        facts.append(f"[resume] {line}")
    for item in evidence:
        # Only the details count: the company or role named in the letter is no fact used.
        if item["id"] not in cited and len(specific_keys(item["content"]) & used) < 2:
            facts.append(format_evidence(item))
    return facts

def expand_cover_letter(letter: dict, job_description: str, job_title: str, company: str,
                        resume_text: str, evidence: list[dict],
                        accepted: dict[str, set[str]] | None = None) -> dict:
    """Lengthen a short letter with one more request that adds source facts the
    letter does not use yet, under the same rules. The result is checked like any
    letter. If the request fails, there are no unused facts, or the result is not
    longer, the original letter is returned. letter["length"] records the outcome."""
    before = letter_words(letter)
    facts = unused_source_facts(letter, resume_text, evidence)
    if not facts:
        letter["length"]["expand_note"] = "No unused source facts to add."
        return letter
    current = json.dumps({
        "paragraphs": [{"text": p.get("text", ""), "evidence_ids": p.get("evidence_ids", [])}
                       for p in letter.get("paragraphs", [])],
        "gaps": letter.get("gaps", []),
    }, indent=1)
    _, id_rule = letter_sources(evidence)
    prompt = f"""
This cover letter body has {before} words; it should have {LETTER_MIN_WORDS} to
{LETTER_MAX_WORDS}. Lengthen it by adding one or two paragraphs, or sentences to the
middle paragraphs, built only from the UNUSED SOURCE FACTS below: pick those most
relevant to the job. Keep the existing paragraphs, their facts and their order; do not
make an existing claim bigger. Do not repeat a fact the letter already states. Do not
pad with general statements about yourself or the company. {id_rule}

Rules for every paragraph:
{LETTER_RULES}

Return the whole letter as JSON with paragraphs (array of objects with text and
evidence_ids) and gaps, in the same form as the current letter.

CURRENT LETTER:
{current}

JOB DESCRIPTION:
{job_description}

UNUSED SOURCE FACTS:
{chr(10).join(facts)}
"""
    try:
        raw = generate(prompt, json_mode=True, model=settings.model_for("tailor"))
        longer = validate_letter(parse_letter(raw), job_description, job_title, company,
                                 resume_text, evidence, accepted)
    except RuntimeError as exc:
        letter["length"]["expand_note"] = f"Could not lengthen the letter: {str(exc)[:200]}"
        return letter
    if longer["length"]["words"] <= before:
        letter["length"]["expand_note"] = "The lengthened letter was not longer; kept the original."
        return letter
    longer["length"]["expanded_from"] = before
    return longer

def checked_letter_text(text: str, job_title: str, company: str) -> str:
    """The part of a letter that may claim something about the user: without phrases about
    the employer, set phrases, the role title and the company name."""
    checked = LETTER_PHRASE_RE.sub(" ", without_employer_phrases(text, company))
    for name in (job_title, company):
        if name and name.strip():
            checked = re.sub(re.escape(name.strip()), " ", checked, flags=re.IGNORECASE)
    return checked

def validate_letter(letter: dict, job_description: str, job_title: str, company: str,
                    resume_text: str, evidence: list[dict],
                    accepted: dict[str, set[str]] | None = None) -> dict:
    """Attach validation to each paragraph of a cover letter.

    Paragraphs naturally combine several facts, so the mixed-source check is off;
    the role title, the company name and phrases about the employer ("your focus
    on ...") are removed before checking, since they claim nothing about you.
    """
    evidence_by_id = {item["id"]: item for item in evidence}
    paragraphs = []
    for item in letter.get("paragraphs", []):
        if not isinstance(item, dict):
            item = {"text": str(item)}
        item.pop("sentences", None)
        item["text"], inline_ids = split_inline_citations(str(item.get("text", "")))
        item["evidence_ids"] = parse_evidence_ids(
            parse_evidence_ids(item.get("evidence_ids")) + inline_ids)
        checked = checked_letter_text(item["text"], job_title, company)
        item["validation"] = apply_accepted(check_claim(
            checked, item["evidence_ids"], job_description, resume_text, evidence_by_id,
            check_mixing=False, ignore_keys=LETTER_KEYS, always_check=PRAISE_KEYS,
        ), accepted)
        paragraphs.append(item)
    letter["paragraphs"] = paragraphs
    letter["evidence_index"] = evidence_index(evidence)
    letter["validation_summary"] = {
        "paragraphs": len(paragraphs),
        "paragraphs_needing_review": sum(p["validation"]["needs_review"] for p in paragraphs),
    }
    words = letter_words(letter)
    letter["length"] = {
        **{k: v for k, v in (letter.get("length") or {}).items()
           if k in ("expanded_from", "expand_note")},
        "words": words, "min": LETTER_MIN_WORDS, "max": LETTER_MAX_WORDS,
        "short": words < LETTER_MIN_WORDS, "long": words > LETTER_MAX_WORDS,
    }
    return letter
