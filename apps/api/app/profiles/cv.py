"""CV PDF handling: bytes in, plain text out (doc 03: pypdf -> LLM structuring).

An uploaded file is hostile input until proven otherwise, so this module
enforces its own limits rather than trusting the client's Content-Type:
a magic-byte check, a size cap, a page cap and a character cap. The last one
also protects the model, since a 3B context window is small and a pathological
PDF could otherwise push the real content out of it.
"""

from __future__ import annotations

import io

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.errors import AppError

PDF_MAGIC = b"%PDF-"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_PAGES = 30
MAX_CHARACTERS = 40_000
MIN_USEFUL_CHARACTERS = 200


class CvText:
    """Extracted CV text plus what had to be trimmed to get it."""

    def __init__(self, text: str, pages: int, warnings: list[str]) -> None:
        self.text = text
        self.pages = pages
        self.warnings = warnings


def extract_cv_text(data: bytes, *, filename: str | None = None) -> CvText:
    """Pull plain text out of a PDF, or raise AppError with a usable message."""
    if not data:
        raise AppError("empty_file", "The uploaded file is empty.", 400)

    if len(data) > MAX_UPLOAD_BYTES:
        raise AppError(
            "file_too_large",
            f"CV must be smaller than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
            413,
        )

    # Trust the bytes, not the declared content type or the extension.
    if not data.startswith(PDF_MAGIC):
        raise AppError(
            "unsupported_file_type",
            f"{filename or 'The file'} is not a PDF. Export your CV as PDF and try again.",
            415,
        )

    warnings: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            # An empty user password is common for "protected" CVs.
            try:
                reader.decrypt("")
            except Exception as exc:  # pragma: no cover - pypdf raises several types
                raise AppError(
                    "encrypted_pdf",
                    "This PDF is password protected. Remove the password and try again.",
                    400,
                ) from exc

        page_count = len(reader.pages)
        pages = reader.pages[:MAX_PAGES]
        if page_count > MAX_PAGES:
            warnings.append(f"Only the first {MAX_PAGES} of {page_count} pages were read.")

        chunks: list[str] = []
        for page in pages:
            try:
                chunks.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001 - one bad page must not fail the upload
                warnings.append("A page could not be read and was skipped.")
    except AppError:
        raise
    except (PdfReadError, OSError, ValueError) as exc:
        raise AppError(
            "unreadable_pdf", f"This PDF could not be read: {exc}", 400
        ) from exc

    text = "\n".join(chunks).strip()

    # Judge extraction on what the PDF actually yielded, before our own cap is
    # applied: truncating to protect the context window must never be reported
    # as "this PDF has no text".
    if len(text) < MIN_USEFUL_CHARACTERS:
        raise AppError(
            "no_text_in_pdf",
            "Almost no text could be read from this PDF. If it is a scan or an "
            "image, export a text-based PDF and try again.",
            422,
        )

    if len(text) > MAX_CHARACTERS:
        text = text[:MAX_CHARACTERS]
        warnings.append(f"Only the first {MAX_CHARACTERS} characters were analysed.")

    return CvText(text=text, pages=len(pages), warnings=warnings)
