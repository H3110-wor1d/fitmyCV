from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import fitz
from docx import Document


def extract_text_from_pdf_bytes(content: bytes) -> str:
    with fitz.open(stream=content, filetype="pdf") as document:
        return "\n".join(page.get_text("text") for page in document)


def extract_text_from_docx_bytes(content: bytes) -> str:
    document = Document(io.BytesIO(content))
    return "\n".join(paragraph.text for paragraph in document.paragraphs if paragraph.text.strip())


def extract_resume_text(filename: str, content: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return extract_text_from_pdf_bytes(content)
    if suffix == ".docx":
        return extract_text_from_docx_bytes(content)
    return content.decode("utf-8", errors="ignore")


def structure_resume_stub(raw_text: str) -> dict[str, Any]:
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    return {
        "name": lines[0] if lines else "",
        "summary": raw_text[:1200],
        "experience": [],
        "skills": [],
        "education": [],
    }
