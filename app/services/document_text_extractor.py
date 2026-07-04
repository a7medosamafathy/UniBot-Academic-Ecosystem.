"""
Multi-format document text extraction for AI quiz and grading flows.
Supports PDF (PyMuPDF), DOCX, PPTX, and plain TXT.
"""

from __future__ import annotations

import io


def extract_text_from_file(file_bytes: bytes, filename: str) -> str:
    """
    Extract plain text from uploaded file bytes.

    Raises:
        ValueError: unsupported format or empty/unreadable content.
    """
    if not file_bytes:
        raise ValueError("The uploaded file is empty.")

    name = (filename or "").lower()

    if name.endswith(".txt"):
        text = file_bytes.decode("utf-8", errors="ignore").strip()
        if not text:
            raise ValueError("The text file appears to be empty.")
        return text

    if name.endswith(".pdf"):
        try:
            import fitz

            doc = fitz.open(stream=file_bytes, filetype="pdf")
            try:
                parts = []
                for page in doc:
                    text = page.get_text("text", sort=True) or ""
                    if not text.strip():
                        blocks = page.get_text("blocks") or []
                        text = "\n".join(
                            b[4] for b in blocks
                            if len(b) > 4 and isinstance(b[4], str) and b[4].strip()
                        )
                    parts.append(text)
            finally:
                doc.close()
            text = "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Could not read PDF: {exc}") from exc
        if not text:
            raise ValueError("No readable text found in the PDF.")
        return text

    if name.endswith(".docx"):
        try:
            from docx import Document

            document = Document(io.BytesIO(file_bytes))
            parts = [paragraph.text.strip() for paragraph in document.paragraphs if paragraph.text.strip()]
            text = "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Could not read DOCX: {exc}") from exc
        if not text:
            raise ValueError("No readable text found in the Word document.")
        return text

    if name.endswith(".pptx"):
        try:
            from pptx import Presentation

            presentation = Presentation(io.BytesIO(file_bytes))
            parts = []
            for slide in presentation.slides:
                for shape in slide.shapes:
                    if hasattr(shape, "text") and shape.text:
                        parts.append(shape.text.strip())
            text = "\n".join(parts).strip()
        except Exception as exc:
            raise ValueError(f"Could not read PPTX: {exc}") from exc
        if not text:
            raise ValueError("No readable text found in the PowerPoint file.")
        return text

    raise ValueError(
        "Unsupported file type. Please upload a PDF, DOCX, PPTX, or TXT file."
    )
