from pathlib import Path
import io
import pymupdf
from docx import Document

def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        pdf = pymupdf.open(stream=data, filetype="pdf")
        text = "\n".join(page.get_text("text") for page in pdf)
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
        raise ValueError("No extractable text found. Scanned PDFs are not supported yet.")
    return text.strip()
