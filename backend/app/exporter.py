"""Build ATS-safe DOCX resumes.

Every template is single column and uses only built-in Word paragraph and list
styles: no tables, text boxes, columns, headers/footers or images, which ATS
parsers often mangle.
"""
import io
from dataclasses import dataclass
from docx import Document
from docx.shared import Inches, Pt


@dataclass(frozen=True)
class Template:
    font: str
    size: float
    margin: float  # inches
    space_after: float  # points after body paragraphs
    sections: tuple[str, ...]


TEMPLATES = {
    "classic": Template(
        "Calibri", 11, 1.0, 4,
        ("summary", "experience", "highlights", "skills", "education"),
    ),
    "compact": Template(
        "Arial", 10, 0.6, 1,
        ("summary", "skills", "experience", "highlights", "education"),
    ),
    # Draft-only layout: tailored content without work history or education.
    "highlights": Template(
        "Calibri", 11, 1.0, 4,
        ("summary", "highlights", "skills"),
    ),
}

SECTION_TITLES = {
    "summary": "Professional Summary",
    "experience": "Professional Experience",
    "highlights": "Selected Highlights",
    "skills": "Skills",
    "education": "Education",
}


def date_range(start: str, end: str) -> str:
    return " – ".join(part for part in (start.strip(), end.strip()) if part)


def build_resume_docx(
    summary: str,
    bullets: list,
    job_title: str = "",
    company: str = "",
    keywords: list[str] | None = None,
    template: str = "highlights",
    profile: dict | None = None,
    positions: list[dict] | None = None,
    headline: str = "",
) -> bytes:
    """Build a resume.

    bullets holds strings (placed under Selected Highlights) or dicts with text
    and position_id (placed under that position; unknown ids fall back to
    highlights). positions are listed in the given order, each with its bullets,
    so the full work history appears even where no bullet was tailored. headline is
    the one approved for this job, printed instead of the profile's.
    """
    style = TEMPLATES[template]
    profile = profile or {}
    positions = positions or []
    doc = Document()
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(style.margin)
        section.top_margin = section.bottom_margin = Inches(min(style.margin, 0.8))
    normal = doc.styles["Normal"]
    normal.font.name = style.font
    normal.font.size = Pt(style.size)
    normal.paragraph_format.space_after = Pt(style.space_after)
    for name in ("Heading 1", "Heading 2", "Heading 3", "List Bullet"):
        doc.styles[name].font.name = style.font

    def paragraph(text, style_name=None, bold=False):
        p = doc.add_paragraph(style=style_name)
        run = p.add_run(text)
        run.bold = bold
        return p

    # Header: contact block when a profile exists, otherwise a draft title.
    name = profile.get("full_name", "").strip()
    if name:
        doc.add_heading(name, level=1)
        if printed := headline or profile.get("headline", "").strip():
            paragraph(printed)
        contact = [profile.get(k, "").strip() for k in ("email", "phone", "location")]
        contact += [link.strip() for link in profile.get("links", []) if link.strip()]
        if any(contact):
            paragraph(" | ".join(c for c in contact if c))
    else:
        doc.add_heading("Tailored Resume Draft", level=1)
        target = " at ".join(part for part in (job_title.strip(), company.strip()) if part)
        if target:
            paragraph(f"Target role: {target}")
        if headline:
            paragraph(headline)

    by_position: dict[int, list[str]] = {}
    highlights: list[str] = []
    position_ids = {p["id"] for p in positions}
    use_positions = "experience" in style.sections and positions
    for bullet in bullets:
        if isinstance(bullet, str):
            text, position_id = bullet, None
        else:
            text, position_id = bullet.get("text", ""), bullet.get("position_id")
        text = (text or "").strip()
        if not text:
            continue
        if use_positions and position_id in position_ids:
            by_position.setdefault(position_id, []).append(text)
        else:
            highlights.append(text)

    terms = [k.strip() for k in (keywords or []) if k and k.strip()]
    education = [
        line.strip() for line in profile.get("education", "").splitlines() if line.strip()
    ]
    content = {
        "summary": summary.strip(),
        "experience": positions if use_positions else [],
        "highlights": highlights,
        "skills": terms,
        "education": education,
    }

    for section in style.sections:
        value = content[section]
        if not value:
            continue
        doc.add_heading(SECTION_TITLES[section], level=2)
        if section == "summary":
            paragraph(value)
        elif section == "skills":
            paragraph(", ".join(value))
        elif section in ("highlights", "education"):
            for line in value:
                paragraph(line, "List Bullet" if section == "highlights" else None)
        elif section == "experience":
            for position in value:
                title_line = f"{position['title']}, {position['company']}"
                paragraph(title_line, bold=True)
                meta = " | ".join(part for part in (
                    position.get("location", "").strip(),
                    date_range(position.get("start_date", ""), position.get("end_date", "")),
                ) if part)
                if meta:
                    paragraph(meta)
                for line in by_position.get(position["id"], []):
                    paragraph(line, "List Bullet")

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def build_cover_letter_docx(
    paragraphs: list[str],
    profile: dict | None = None,
    job_title: str = "",
    company: str = "",
    greeting: str = "Dear Hiring Manager,",
    closing: str = "Sincerely,",
    date_text: str = "",
) -> bytes:
    """Build a plain single-column cover letter in the classic template's style.

    The contact block appears when a profile is given; the signature uses the
    profile's name when there is one.
    """
    style = TEMPLATES["classic"]
    profile = profile or {}
    doc = Document()
    for section in doc.sections:
        section.left_margin = section.right_margin = Inches(style.margin)
        section.top_margin = section.bottom_margin = Inches(0.8)
    normal = doc.styles["Normal"]
    normal.font.name = style.font
    normal.font.size = Pt(style.size)
    normal.paragraph_format.space_after = Pt(8)
    doc.styles["Heading 1"].font.name = style.font

    name = profile.get("full_name", "").strip()
    if name:
        doc.add_heading(name, level=1)
        contact = [profile.get(k, "").strip() for k in ("email", "phone", "location")]
        contact += [link.strip() for link in profile.get("links", []) if link.strip()]
        if any(contact):
            doc.add_paragraph(" | ".join(c for c in contact if c))
    if date_text.strip():
        doc.add_paragraph(date_text.strip())
    target = " at ".join(part for part in (job_title.strip(), company.strip()) if part)
    if target:
        doc.add_paragraph(f"Re: {target}")
    if greeting.strip():
        doc.add_paragraph(greeting.strip())
    for text in paragraphs:
        if text.strip():
            doc.add_paragraph(text.strip())
    if closing.strip():
        doc.add_paragraph(closing.strip())
    if name:
        doc.add_paragraph(name)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
