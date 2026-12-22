import io
from docx import Document
from docx.shared import Pt


def build_resume_docx(
    summary: str,
    bullets: list[str],
    job_title: str = "",
    company: str = "",
    keywords: list[str] | None = None,
) -> bytes:
    """Build a single-column, ATS-safe DOCX from reviewed draft content.

    Uses only built-in Word styles (headings, normal paragraphs, list bullets):
    no tables, text boxes, columns or images, which ATS parsers often mangle.
    """
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    target = " at ".join(part for part in (job_title.strip(), company.strip()) if part)
    doc.add_heading("Tailored Resume Draft", level=1)
    if target:
        doc.add_paragraph(f"Target role: {target}")

    if summary.strip():
        doc.add_heading("Professional Summary", level=2)
        doc.add_paragraph(summary.strip())

    selected = [b.strip() for b in bullets if b and b.strip()]
    if selected:
        doc.add_heading("Selected Experience Highlights", level=2)
        for bullet in selected:
            doc.add_paragraph(bullet, style="List Bullet")

    terms = [k.strip() for k in (keywords or []) if k and k.strip()]
    if terms:
        doc.add_heading("Skills", level=2)
        doc.add_paragraph(", ".join(terms))

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()
