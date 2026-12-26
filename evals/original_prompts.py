"""The app's first prompts, kept to measure the current ones against. The app no longer uses
them: letters from all sources that ask for 250 to 350 words and are lengthened when short, and
resume drafts written by services.TAILOR_RULES alone.
"""
import json
from backend.app import services
from backend.app.config import settings
from backend.app.services import (
    YEAR_RE, action_verbs, format_evidence, is_heading, letter_words, parse_evidence_ids,
    parse_letter, resume_lines, specific_keys,
)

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


def write_cover_letter(job_description: str, job_title: str, company: str,
                       resume_text: str, evidence: list[dict],
                       expand: bool = True) -> dict:
    """Draft a cover letter body from the resume and verified evidence records.

    Returns paragraphs (each with evidence_ids and a validation) and gaps. The
    greeting, closing and contact details are added at export. Models often write
    much less than asked; a letter under LETTER_EXPAND_BELOW words is expanded once
    from unused source facts (see expand_cover_letter) unless expand is False.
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
    raw = services.generate(prompt, json_mode=True, model=settings.model_for("tailor"))
    letter = validate_letter(parse_letter(raw), job_description, job_title, company,
                             resume_text, evidence)
    if expand and letter["length"]["words"] < LETTER_EXPAND_BELOW:
        letter = expand_cover_letter(letter, job_description, job_title, company,
                                     resume_text, evidence)
    return letter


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
                        resume_text: str, evidence: list[dict]) -> dict:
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
        raw = services.generate(prompt, json_mode=True, model=settings.model_for("tailor"))
        longer = validate_letter(parse_letter(raw), job_description, job_title, company,
                                 resume_text, evidence)
    except RuntimeError as exc:
        letter["length"]["expand_note"] = f"Could not lengthen the letter: {str(exc)[:200]}"
        return letter
    if longer["length"]["words"] <= before:
        letter["length"]["expand_note"] = "The lengthened letter was not longer; kept the original."
        return letter
    longer["length"]["expanded_from"] = before
    return longer


def validate_letter(letter: dict, *sources) -> dict:
    """As services.validate_letter, with the length these prompts ask for."""
    letter = services.validate_letter(letter, *sources)
    words = letter_words(letter)
    letter["length"] = {
        **{k: v for k, v in (letter.get("length") or {}).items()
           if k in ("expanded_from", "expand_note")},
        "words": words, "min": LETTER_MIN_WORDS, "max": LETTER_MAX_WORDS,
        "short": words < LETTER_MIN_WORDS, "long": words > LETTER_MAX_WORDS,
    }
    return letter
