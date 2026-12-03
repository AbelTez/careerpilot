"""PDF rendering (doc 03).

Two renderers behind CV_RENDERER:

  weasyprint  the default here. Its system libraries are already present and
              it installs from PyPI, so a PDF works today.
  latex       Jinja2 -> .tex -> latexmk, which needs the TeX Live container
              (several GB). Doc 00 lists WeasyPrint as the sanctioned fallback,
              so latex failing for any reason degrades to it rather than
              failing the request.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.core.config import settings

logger = logging.getLogger("careerpilot.documents.render")

_REPO_ROOT = Path(__file__).resolve().parents[4]
TEMPLATE_DIR = _REPO_ROOT / "packages" / "templates"

LATEX_TIMEOUT_SECONDS = 60


def _html_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml", "j2"]),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _latex_env() -> Environment:
    # No autoescape for TeX: HTML escaping would corrupt the source. Values are
    # escaped with _tex_escape instead.
    return Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=False,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )


_TEX_REPLACEMENTS = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def tex_escape(value: Any) -> str:
    """Escape a value for TeX. Untrusted text must never become markup."""
    text = "" if value is None else str(value)
    return "".join(_TEX_REPLACEMENTS.get(ch, ch) for ch in text)


def render_html(template: str, context: dict[str, Any]) -> str:
    return _html_env().get_template(template).render(**context)


def html_to_pdf(html: str) -> bytes:
    from weasyprint import HTML  # imported lazily: it pulls in cairo and pango

    pdf: bytes = HTML(string=html, base_url=str(TEMPLATE_DIR)).write_pdf()
    return pdf


def latex_available() -> bool:
    return shutil.which("latexmk") is not None or shutil.which("pdflatex") is not None


def render_latex_pdf(template: str, context: dict[str, Any]) -> bytes:
    """Render through latexmk. Raises RuntimeError when the toolchain is absent."""
    escaped = {
        k: ([tex_escape(i) for i in v] if isinstance(v, list) else tex_escape(v))
        for k, v in context.items()
    }
    source = _latex_env().get_template(template).render(**escaped)

    binary = shutil.which("latexmk") or shutil.which("pdflatex")
    if binary is None:
        raise RuntimeError("no LaTeX toolchain on PATH")

    with tempfile.TemporaryDirectory() as tmp:
        tex_path = Path(tmp) / "doc.tex"
        tex_path.write_text(source, encoding="utf-8")
        cmd = (
            [binary, "-pdf", "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
            if binary.endswith("latexmk")
            else [binary, "-interaction=nonstopmode", "-halt-on-error", tex_path.name]
        )
        proc = subprocess.run(  # noqa: S603 - fixed binary, filename is ours
            cmd, cwd=tmp, capture_output=True, timeout=LATEX_TIMEOUT_SECONDS
        )
        pdf_path = Path(tmp) / "doc.pdf"
        if proc.returncode != 0 or not pdf_path.is_file():
            tail = proc.stdout.decode("utf-8", "replace")[-600:]
            raise RuntimeError(f"latex failed: {tail}")
        return pdf_path.read_bytes()


def render_cv_pdf(context: dict[str, Any]) -> tuple[bytes, str]:
    """Render a CV, returning (pdf, renderer_used)."""
    if settings.cv_renderer.strip().lower() == "latex" and latex_available():
        try:
            return render_latex_pdf("cv.tex.j2", context), "latex"
        except Exception:  # noqa: BLE001 - doc 00: fall back, never fail the request
            logger.warning("latex render failed, falling back to weasyprint", exc_info=True)
    return html_to_pdf(render_html("cv.html.j2", context)), "weasyprint"


def render_cover_letter_pdf(context: dict[str, Any]) -> tuple[bytes, str]:
    return html_to_pdf(render_html("cover_letter.html.j2", context)), "weasyprint"
