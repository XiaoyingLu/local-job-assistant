"""Build anonymised eval cases from your own resume, evidence, job and generated output.

Used by the "Save as an evaluation case" form (POST /jobs/{id}/eval-case) and by
`python -m evals.capture`. Cases go to the git-ignored private cases folder.
"""
import json
import re
from pathlib import Path
from backend.app.anonymize import anonymize, build_replacements

MODEL_BULLET_FIELDS = ("original_context", "proposed_bullet", "evidence_used", "evidence_ids")
EVIDENCE_FIELDS = ("id", "category", "company", "project", "role", "start_date", "end_date",
                   "content", "skills", "evidence_note", "verified")


def labels(words) -> list[str]:
    return sorted({str(w).strip().lower() for w in words or [] if str(w).strip()})


def resume_name(resume_text: str) -> str:
    """The candidate's name from the first resume line, when it looks like one
    (2-5 words, no digits, @ or |), for anonymising before a profile is saved."""
    for line in resume_text.splitlines():
        line = line.strip()
        if not line:
            continue
        words = line.split()
        if 2 <= len(words) <= 5 and not re.search(r"[\d@|:/]", line):
            return line
        return ""
    return ""


def build_eval_case(name: str, job: dict, resume_text: str, evidence: list[dict],
                    profile: dict, positions: list[dict], draft: dict | None = None,
                    letter: dict | None = None, forbidden_terms=(), gap_terms=(),
                    allowed_terms=()) -> tuple[dict, list[str]]:
    """Return (anonymised case, warnings about what could not be anonymised).

    forbidden_terms: words the candidate must not be credited with; a check that
    misses one is a miss. allowed_terms: words that are accurate for the candidate
    even though no source says them; a check that flags one is a false flag.
    """
    case = {
        "name": name,
        "description": f"Captured from the app for job: {job['title']}",
        "resume": resume_text,
        "job": {"title": job["title"], "description": job["description"]},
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
                for p in letter.get("paragraphs", []) if isinstance(p, dict)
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
