"""Propose profile details and positions from resume text, for the user to review.

Email, phone and links come from regular expressions. Name, headline, location,
education and positions come from the model, and every value it returns must be
found in the resume text; anything that is not is dropped and reported, so the
model cannot add an employer, title or date the resume does not contain.
"""
import json
import re
from backend.app.config import settings
from backend.app.ollama_client import generate

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")
URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:linkedin\.com|github\.com|gitlab\.com)/[\w\-./]+"
    r"|https?://[\w\-.]+\.[a-z]{2,}(?:/[\w\-./?=&%#]*)?",
    re.IGNORECASE,
)
POSITION_FIELDS = ("company", "title", "location", "start_date", "end_date")


def normalize(text: str) -> str:
    text = (text or "").lower().replace("–", "-").replace("—", "-")
    return re.sub(r"\s+", " ", text).strip()


def grounded(value: str, resume_text: str) -> bool:
    """True when value appears in the resume, verbatim or word for word."""
    value_n, text_n = normalize(value), normalize(resume_text)
    if not value_n:
        return True
    if value_n in text_n:
        return True
    words = re.findall(r"[a-z0-9+#]+", value_n)
    text_words = set(re.findall(r"[a-z0-9+#]+", text_n))
    return bool(words) and all(word in text_words for word in words)


def regex_contacts(resume_text: str) -> dict:
    head = resume_text[:1500]  # contact details sit at the top
    email = EMAIL_RE.search(head)
    phone = next(
        (m.group().strip() for m in PHONE_RE.finditer(head)
         if 10 <= len(re.sub(r"\D", "", m.group())) <= 15
         and not re.fullmatch(r"\d{4}\s*[-–]\s*\d{4}", m.group().strip())),
        "",
    )
    links = []
    for match in URL_RE.finditer(resume_text):
        link = match.group().rstrip(".,;)")
        if "@" not in link and link not in links:
            links.append(link)
    return {"email": email.group() if email else "", "phone": phone, "links": links[:5]}


def extract_profile(resume_text: str) -> dict:
    prompt = f"""
Extract the candidate's profile from this resume. Copy values exactly as written;
do not reword, translate, abbreviate or infer anything. Use "" when absent.

Return JSON with:
- full_name: string
- headline: the professional title line under the name, if any
- location: the candidate's own location, if stated
- education: array of strings, one per degree or certificate, as written
- positions: array of objects with company, title, location, start_date, end_date,
  most recent first. Include every job listed; do not merge or split jobs.

RESUME:
{resume_text}
"""
    raw = generate(prompt, json_mode=True, model=settings.model_for("extract"))
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Expected an object")
    except (json.JSONDecodeError, ValueError) as exc:
        raise RuntimeError(f"Invalid profile JSON: {raw[:500]}") from exc
    return ground_profile(data, resume_text)


def ground_profile(data: dict, resume_text: str) -> dict:
    """Keep only values found in the resume; report what was dropped."""
    dropped = []

    def keep(value, label):
        value = str(value or "").strip()
        if value and not grounded(value, resume_text):
            dropped.append(f"{label}: {value}")
            return ""
        return value

    profile = {
        "full_name": keep(data.get("full_name"), "name"),
        "headline": keep(data.get("headline"), "headline"),
        "location": keep(data.get("location"), "location"),
        **regex_contacts(resume_text),
    }
    education = data.get("education") or []
    if isinstance(education, str):
        education = education.splitlines()
    profile["education"] = "\n".join(
        line for line in (keep(item, "education") for item in education) if line
    )

    positions = []
    for index, item in enumerate(data.get("positions") or []):
        if not isinstance(item, dict):
            continue
        position = {f: keep(item.get(f), f"position {index + 1} {f}") for f in POSITION_FIELDS}
        if position["company"] and position["title"]:
            position["sort_order"] = len(positions)
            positions.append(position)
        elif any(position.values()):
            dropped.append(f"position {index + 1}: missing company or title after checking")
    return {"profile": profile, "positions": positions, "dropped": dropped}
