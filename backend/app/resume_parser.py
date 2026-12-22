from pathlib import Path
import io
import pymupdf
from docx import Document
from backend.app.config import settings

# A page with fewer visible characters than this, but with images, is treated as scanned.
MIN_PAGE_CHARS = 20

OCR_INSTALL_HINT = (
    "This PDF looks scanned (its pages are images without text). Reading it needs "
    "Tesseract OCR: install it (macOS: `brew install tesseract`; Debian/Ubuntu: "
    "`sudo apt install tesseract-ocr`) and restart the backend, or upload a DOCX or TXT "
    "version of your resume."
)


def ocr_page(page, language: str) -> str:
    """Read one page image with Tesseract through PyMuPDF."""
    textpage = page.get_textpage_ocr(full=True, dpi=300, language=language)
    return page.get_text("text", textpage=textpage)


def pdf_text(data: bytes) -> tuple[str, int]:
    """Text of every page, using OCR for pages that are images. Returns the text
    and the number of pages that needed OCR."""
    pdf = pymupdf.open(stream=data, filetype="pdf")
    pages, ocr_pages = [], 0
    for page in pdf:
        text = page.get_text("text")
        if len(text.strip()) < MIN_PAGE_CHARS and page.get_images():
            if not settings.ocr_enabled:
                raise ValueError(OCR_INSTALL_HINT)
            try:
                text = ocr_page(page, settings.ocr_language)
            except RuntimeError as exc:
                if "tesseract" in str(exc).lower() or "tessdata" in str(exc).lower():
                    raise ValueError(OCR_INSTALL_HINT) from exc
                raise ValueError(f"OCR failed on page {page.number + 1}: {exc}") from exc
            ocr_pages += 1
        pages.append(text)
    return "\n".join(pages), ocr_pages


def extract_document(filename: str, data: bytes) -> dict:
    """Extract text from a resume file. Returns text and ocr_pages (pages read by OCR)."""
    suffix = Path(filename).suffix.lower()
    ocr_pages = 0
    if suffix == ".pdf":
        text, ocr_pages = pdf_text(data)
    elif suffix == ".docx":
        doc = Document(io.BytesIO(data))
        text = "\n".join(p.text for p in doc.paragraphs)
        for table in doc.tables:
            for row in table.rows:
                text += "\n" + " | ".join(cell.text for cell in row.cells)
    elif suffix == ".txt":
        text = data.decode("utf-8", errors="replace")
    else:
        raise ValueError("Supported formats: PDF, DOCX, TXT")
    if not text.strip():
        raise ValueError("No extractable text found in this file.")
    return {"text": text.strip(), "ocr_pages": ocr_pages}


def extract_text(filename: str, data: bytes) -> str:
    return extract_document(filename, data)["text"]
