"""PDF handling guards. An uploaded CV is untrusted input."""

from __future__ import annotations

import io

import pytest
from pypdf import PdfWriter

from app.core.errors import AppError
from app.profiles.cv import MAX_UPLOAD_BYTES, extract_cv_text


def make_text_pdf(lines: list[str]) -> bytes:
    """A minimal single-page PDF carrying a real text content stream.

    Hand-built rather than pulling in reportlab: the tests only need pypdf to
    find extractable text, and a test-only rendering dependency is not worth
    shipping in the image.
    """
    content = "BT /F1 11 Tf 40 750 Td 14 TL\n"
    for line in lines:
        esc = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        content += f"({esc}) Tj T*\n"
    content += "ET"
    cb = content.encode("latin-1")

    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(cb)).encode() + b" >>\nstream\n" + cb + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n".encode()
        + b"%%EOF\n"
    )
    return bytes(out)


SAMPLE_CV_LINES = [
    "Selam Tadesse",
    "Junior Backend Engineer, Addis Ababa, Ethiopia",
    "Skills: Python, FastAPI, PostgreSQL, Docker",
    "Experience: Backend Intern at Acme Remote, 2024 to 2025",
    "Built an E-Receipt system with React, Node.js and PostgreSQL.",
    "Education: BSc Software Engineering, Addis Ababa University, 2027",
] * 4  # repeated so the extracted text clears MIN_USEFUL_CHARACTERS


def test_extracts_text_from_a_real_pdf() -> None:
    result = extract_cv_text(make_text_pdf(SAMPLE_CV_LINES), filename="cv.pdf")
    assert result.pages == 1
    assert "Selam Tadesse" in result.text
    assert "FastAPI" in result.text
    assert result.warnings == []


def test_long_text_is_truncated_with_a_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.profiles.cv.MAX_CHARACTERS", 120)
    result = extract_cv_text(make_text_pdf(SAMPLE_CV_LINES))
    assert len(result.text) == 120
    assert any("characters were analysed" in w for w in result.warnings)


def test_rejects_empty_upload() -> None:
    with pytest.raises(AppError) as exc:
        extract_cv_text(b"")
    assert exc.value.code == "empty_file"
    assert exc.value.status_code == 400


def test_rejects_non_pdf_by_magic_bytes_not_filename() -> None:
    """A .pdf extension proves nothing; the bytes decide."""
    with pytest.raises(AppError) as exc:
        extract_cv_text(b"\x89PNG\r\n\x1a\n" + b"0" * 500, filename="cv.pdf")
    assert exc.value.code == "unsupported_file_type"
    assert exc.value.status_code == 415


def test_rejects_oversized_upload() -> None:
    with pytest.raises(AppError) as exc:
        extract_cv_text(b"%PDF-" + b"0" * MAX_UPLOAD_BYTES)
    assert exc.value.code == "file_too_large"
    assert exc.value.status_code == 413


def test_rejects_corrupt_pdf() -> None:
    with pytest.raises(AppError) as exc:
        extract_cv_text(b"%PDF-1.4 this is not really a pdf")
    assert exc.value.code == "unreadable_pdf"


def test_rejects_pdf_with_no_extractable_text() -> None:
    """A scanned CV is an image; say so instead of sending noise to the model."""
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    with pytest.raises(AppError) as exc:
        extract_cv_text(buf.getvalue())
    assert exc.value.code == "no_text_in_pdf"
    assert exc.value.status_code == 422
