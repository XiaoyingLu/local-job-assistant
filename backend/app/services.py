import json
import re
from backend.app.ollama_client import generate

STOPWORDS = {
    "and", "or", "the", "a", "an", "to", "of", "in", "for", "with", "on",
    "by", "is", "are", "be", "as", "will", "you", "your", "we", "our",
    "this", "that", "from", "have", "has", "experience", "work", "working"
}

def terms(text: str) -> set[str]:
    return {
        token.lower()
        for token in re.findall(r"[A-Za-z][A-Za-z0-9+#.-]{1,}", text)
        if token.lower() not in STOPWORDS
    }

def baseline_match(job_description: str, resume_text: str) -> dict:
    job_terms, resume_terms = terms(job_description), terms(resume_text)
    matched = sorted(job_terms & resume_terms)
    missing = sorted(job_terms - resume_terms)
    return {
        "matched_keywords": matched,
        "potential_gaps": missing,
        "keyword_overlap": round(len(matched) / max(len(job_terms), 1) * 100)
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
    raw = generate(prompt, json_mode=True)
    try:
        data = json.loads(raw)
        if not isinstance(data.get("requirements"), list):
            raise ValueError("Missing requirements array")
        return data
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Invalid job analysis JSON: {raw}") from exc

def tailor_resume(job_description: str, resume_text: str, evidence: list[str]) -> dict:
    evidence_block = "\\n".join(f"- {item}" for item in evidence) or "(No separate evidence records)"
    prompt = f"""
Tailor the resume for the target job. Use only facts explicitly present in the source
resume or evidence. Do not add facts or upgrade seniority. Preserve employer names,
dates, technologies and metrics. Never claim a job skill without source evidence.

Return JSON with:
- summary: proposed professional summary
- suggested_bullets: array of objects with original_context, proposed_bullet, evidence_used
- keywords_to_consider: array of source-supported terms
- gaps: array of requirements not evidenced in the source

JOB DESCRIPTION:
{job_description}

SOURCE RESUME:
{resume_text}

EXPERIENCE EVIDENCE:
{evidence_block}
"""
    raw = generate(prompt, json_mode=True)
    try:
        data = json.loads(raw)
        for key in ("summary", "suggested_bullets", "keywords_to_consider", "gaps"):
            if key not in data:
                raise ValueError(f"Missing {key}")
        return data
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise RuntimeError(f"Invalid tailoring JSON: {raw}") from exc
