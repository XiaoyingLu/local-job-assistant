"""Replace personal and employer details in eval cases built from real data.

Known values (your profile, the companies in your positions and evidence) are
replaced everywhere, longest first, with neutral placeholders. Any remaining
email addresses, phone numbers and URLs are replaced by pattern. This is a
best-effort pass: review the saved case before sharing it.
"""
import re
from backend.app.profile_extract import EMAIL_RE, PHONE_RE, URL_RE


def build_replacements(profile: dict, companies: list[str]) -> dict[str, str]:
    replacements = {}
    name = (profile.get("full_name") or "").strip()
    if name:
        replacements[name] = "Alex Candidate"
        for part in name.split():
            part = part.strip("()[]\"',.")
            if len(part) > 2:
                replacements[part] = "Candidate"
    for field, placeholder in (("email", "candidate@example.com"), ("phone", "555-0100"),
                               ("location", "Sample City")):
        value = (profile.get(field) or "").strip()
        if value:
            replacements[value] = placeholder
    for link in profile.get("links") or []:
        if link.strip():
            replacements[link.strip()] = "https://example.com/profile"
    letters = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    seen = set()
    for company in companies:
        company = (company or "").strip()
        if company and company.lower() not in seen:
            seen.add(company.lower())
            replacements[company] = f"Company {next(letters, 'Z')}"
    return replacements


def anonymize_text(text: str, replacements: dict[str, str]) -> str:
    for original in sorted(replacements, key=len, reverse=True):
        pattern = rf"(?<![\w@]){re.escape(original)}(?![\w])"
        text = re.sub(pattern, replacements[original], text, flags=re.IGNORECASE)
    text = EMAIL_RE.sub("candidate@example.com", text)
    text = URL_RE.sub("https://example.com/profile", text)
    return PHONE_RE.sub(
        lambda m: "555-0100" if 10 <= len(re.sub(r"\D", "", m.group())) <= 15
        and not re.fullmatch(r"\d{4}\s*[-–]\s*\d{4}", m.group().strip()) else m.group(),
        text,
    )


def anonymize(value, replacements: dict[str, str]):
    """Anonymize every string inside a JSON-like value."""
    if isinstance(value, str):
        return anonymize_text(value, replacements)
    if isinstance(value, list):
        return [anonymize(item, replacements) for item in value]
    if isinstance(value, dict):
        return {key: anonymize(item, replacements) for key, item in value.items()}
    return value
