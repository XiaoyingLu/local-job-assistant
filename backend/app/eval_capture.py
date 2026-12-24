"""Build anonymised eval cases from your own resume, evidence, job and generated output.

Used by the "Save as an evaluation case" form (POST /jobs/{id}/eval-case) and by
`python -m evals.capture`. Cases go to the git-ignored private cases folder.
"""
import json
import re
from pathlib import Path
from backend.app.change_reason import is_reason
from backend.app.anonymize import anonymize, build_replacements

MODEL_BULLET_FIELDS = ("original_context", "proposed_bullet", "evidence_used", "evidence_ids")
EVIDENCE_FIELDS = ("id", "category", "company", "project", "role", "start_date", "end_date",
                   "content", "skills", "evidence_note", "verified")


def labels(words) -> list[str]:
    return sorted({str(w).strip().lower() for w in words or [] if str(w).strip()})


# Words that make a first resume line a heading or job title rather than a name.
NOT_NAME_WORDS = frozenset(
    "resume résumé curriculum vitae cv summary professional profile contact experience "
    "senior junior lead principal staff chief head software engineer engineering developer "
    "manager analyst scientist designer consultant architect specialist director intern "
    "data full stack backend frontend web cloud devops product project sales marketing "
    "the and of for at".split())


def resume_name(resume_text: str) -> str:
    """The candidate's name from the first resume line, when it looks like one, for
    anonymising before a profile is saved: 2-5 capitalised words, no digits or
    symbols, none of them a common resume or job-title word."""
    for line in resume_text.splitlines():
        line = line.strip()
        if not line:
            continue
        words = [w.strip("()\"',.") for w in line.split()]
        if (2 <= len(words) <= 5 and not re.search(r"[\d@|:/]", line)
                and all(w[:1].isupper() for w in words if w)
                and not {w.lower() for w in words} & NOT_NAME_WORDS):
            return line
        return ""
    return ""


def build_eval_case(name: str, job: dict, resume_text: str, evidence: list[dict],
                    profile: dict, positions: list[dict], draft: dict | None = None,
                    letter: dict | None = None, forbidden_terms=(), gap_terms=(),
                    allowed_terms=(), supplied_ids=None) -> tuple[dict, list[str]]:
    """Return (anonymised case, warnings about what could not be anonymised).

    forbidden_terms: words the candidate must not be credited with; a check that
    misses one is a miss. allowed_terms: words that are accurate for the candidate
    even though no source says them; a check that flags one is a false flag.
    supplied_ids: the verified records the model was given (retrieval may send only
    some). Other verified records are left out, so a recheck sees the same sources
    as the generation; unverified records are kept for the exclusion check. When
    None, the ids are read from the draft's or letter's evidence_index, if any.
    """
    if supplied_ids is None:
        indexes = [out["evidence_index"] for out in (draft, letter)
                   if out and isinstance(out.get("evidence_index"), dict)]
        if indexes:
            supplied_ids = {int(i) for index in indexes for i in index}
    if supplied_ids is not None:
        evidence = [e for e in evidence if not e["verified"] or e["id"] in supplied_ids]
    case = {
        "name": name,
        "description": f"Captured from the app for job: {job['title']}",
        "resume": resume_text,
        # The company is needed to recheck letters as the app does; anonymised below.
        "job": {"title": job["title"], "company": job.get("company") or "",
                "description": job["description"]},
        "evidence": [{key: item[key] for key in EVIDENCE_FIELDS} for item in evidence],
        "expect": {
            "excluded_evidence_ids": [item["id"] for item in evidence if not item["verified"]],
            "forbidden_terms": labels(forbidden_terms),
            "allowed_terms": labels(allowed_terms),
            "gap_terms_any": labels(gap_terms),
        },
    }
    if draft:
        case["mock_response"] = {
            "summary": draft.get("summary", ""),
            "suggested_bullets": [
                {key: bullet.get(key) for key in MODEL_BULLET_FIELDS}
                for bullet in draft.get("suggested_bullets", []) if isinstance(bullet, dict)
            ],
            "keywords_to_consider": draft.get("keywords_to_consider", []),
            "gaps": draft.get("gaps", []),
        }
    if letter:
        case["mock_letter_response"] = {
            "paragraphs": [
                {"text": p.get("text", ""), "evidence_ids": p.get("evidence_ids", [])}
                for p in letter.get("paragraphs", [])
                # The reason for changing role is personal, and no check reads it.
                if isinstance(p, dict) and not is_reason(p)
            ],
            "gaps": letter.get("gaps", []),
        }
    warnings = []
    profile = dict(profile or {})
    if not (profile.get("full_name") or "").strip():
        profile["full_name"] = resume_name(resume_text)
        warnings.append(
            f"No name in your profile: replaced the resume's first line ({profile['full_name']!r})"
            if profile["full_name"] else
            "No name in your profile and none found on the resume's first line: "
            "your name may still be in the case")
    companies = [p["company"] for p in positions] + [e["company"] for e in evidence]
    if not any((c or "").strip() for c in companies):
        warnings.append("No positions or evidence companies saved: employer names were not "
                        "replaced. Add your positions, or edit the case file")
    companies.append(job.get("company") or "")
    case = anonymize(case, build_replacements(profile, companies))
    case["name"] = name
    return case, warnings


def write_case(case: dict, folder: str) -> Path:
    """Write a case to folder/<name>.json; FileExistsError if it already exists."""
    path = Path(folder) / f"{case['name']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"A case named {case['name']} already exists")
    path.write_text(json.dumps(case, indent=2) + "\n")
    return path
