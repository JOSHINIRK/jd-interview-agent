"""Read a job description from an uploaded file: PDF, Word (.docx) or plain text (.txt / .md)."""
import io
from pathlib import Path

ALLOWED = (".pdf", ".docx", ".txt", ".md")


class FileError(Exception):
    pass


def extract_text(filename: str, data: bytes) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise FileError(f"Unsupported file type '{ext or 'none'}'. Upload a PDF, Word (.docx) or .txt file.")
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join((page.extract_text() or "") for page in reader.pages)
        elif ext == ".docx":
            from docx import Document
            doc = Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for table in doc.tables:
                for row in table.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells if c.text.strip()))
            text = "\n".join(parts)
        else:
            text = data.decode("utf-8-sig", errors="replace")
    except FileError:
        raise
    except Exception as e:
        raise FileError(f"Couldn't read this file ({type(e).__name__}). Is it a valid {ext[1:].upper()} file?") from e
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    cleaned, blank = [], False
    for ln in lines:
        if ln.strip():
            cleaned.append(ln)
            blank = False
        elif not blank and cleaned:
            cleaned.append("")
            blank = True
    out = "\n".join(cleaned).strip()
    if not out:
        raise FileError("No text found in this file. If it is a scanned PDF, copy and paste the text instead.")
    return out
