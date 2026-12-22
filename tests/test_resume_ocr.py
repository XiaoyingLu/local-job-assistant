import pymupdf
import pytest
from fastapi.testclient import TestClient
from backend.app import config, resume_parser
from backend.app.db import init_db
from backend.app.main import app
from backend.app.resume_parser import extract_document


def text_pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    for line in lines:
        doc.new_page().insert_text((72, 72), line, fontsize=14)
    return doc.tobytes()


def scanned_pdf(lines: list[str]) -> bytes:
    """Pages that are only images of text, like a scanner produces."""
    doc = pymupdf.open()
    for line in lines:
        source = pymupdf.open()
        source.new_page().insert_text((72, 72), line, fontsize=14)
        pixmap = source[0].get_pixmap(dpi=100)
        page = doc.new_page()
        page.insert_image(page.rect, pixmap=pixmap)
    return doc.tobytes()


def test_text_pdf_pages_are_joined_without_ocr(monkeypatch):
    monkeypatch.setattr(resume_parser, "ocr_page", lambda page, language: pytest.fail("OCR called"))
    result = extract_document("r.pdf", text_pdf(["Jane Doe, Software Engineer", "Page two content here"]))
    assert result["ocr_pages"] == 0
    assert "Jane Doe, Software Engineer\n" in result["text"]
    assert "Page two content here" in result["text"]


def test_scanned_pages_use_ocr(monkeypatch):
    calls = []

    def fake_ocr(page, language):
        calls.append((page.number, language))
        return f"OCR text of page {page.number + 1}"

    monkeypatch.setattr(resume_parser, "ocr_page", fake_ocr)
    monkeypatch.setattr(config.settings, "ocr_language", "eng+deu")
    result = extract_document("r.pdf", scanned_pdf(["One", "Two"]))
    assert result == {"text": "OCR text of page 1\nOCR text of page 2", "ocr_pages": 2}
    assert calls == [(0, "eng+deu"), (1, "eng+deu")]


def test_missing_tesseract_gives_install_instructions(monkeypatch):
    def no_tesseract(page, language):
        raise RuntimeError("No tessdata specified and Tesseract is not installed")

    monkeypatch.setattr(resume_parser, "ocr_page", no_tesseract)
    with pytest.raises(ValueError, match="brew install tesseract"):
        extract_document("r.pdf", scanned_pdf(["One"]))


def test_ocr_disabled_explains_instead_of_returning_nothing(monkeypatch):
    monkeypatch.setattr(config.settings, "ocr_enabled", False)
    with pytest.raises(ValueError, match="looks scanned"):
        extract_document("r.pdf", scanned_pdf(["One"]))


def test_upload_reports_ocr_pages(tmp_path, monkeypatch):
    monkeypatch.setattr(config.settings, "database_path", str(tmp_path / "t.sqlite3"))
    monkeypatch.setattr(resume_parser, "ocr_page", lambda page, language: "Scanned resume text")
    init_db()
    with TestClient(app) as client:
        response = client.post(
            "/resume/upload",
            files={"file": ("scan.pdf", scanned_pdf(["x"]), "application/pdf")},
        )
        assert response.status_code == 200
        assert response.json()["ocr_pages"] == 1
        assert client.get("/resume/latest").json()["raw_text"] == "Scanned resume text"

        monkeypatch.setattr(resume_parser, "ocr_page", lambda page, language: (_ for _ in ()).throw(
            RuntimeError("Tesseract is not installed")))
        failed = client.post(
            "/resume/upload",
            files={"file": ("scan.pdf", scanned_pdf(["x"]), "application/pdf")},
        )
        assert failed.status_code == 400
        assert "tesseract" in failed.json()["detail"].lower()
