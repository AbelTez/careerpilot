"""The supervised apply assistant (doc 14).

What it does: opens the employer's own form in a visible browser, fills what it
can from the approved application, uploads the approved PDFs, and stops.

What it never does: click the final Submit. Doc 14 rule 4 is absolute, and the
code has no call that could. The button is scrolled into view and highlighted
so the person watching can read the form and press it themselves.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.automation.fields import (
    FILE_FIELDS,
    TEXT_FIELDS,
    FieldSpec,
    is_sensitive,
    looks_like_captcha,
    looks_like_login_wall,
    match_field,
    normalise_label,
    platform_for,
    selectors_for,
    skip_for_platform,
)
from app.automation.questions import match_question
from app.automation.schemas import (
    AssistOutcome,
    AssistSessionResult,
    AssistStep,
    FilledField,
    PauseReason,
    UnansweredQuestion,
)
from app.core.config import settings

logger = logging.getLogger("careerpilot.assist")

PAGE_TIMEOUT_MS = 30_000
FILL_TIMEOUT_MS = 5_000
MAX_VALUE_PREVIEW = 40

# Highlights the real Submit button instead of pressing it.
HIGHLIGHT_JS = """
(selector) => {
  const el = document.querySelector(selector);
  if (!el) return false;
  el.style.outline = '3px solid #F59E0B';
  el.style.outlineOffset = '3px';
  el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  return true;
}
"""


@dataclass
class AssistContext:
    """Everything a session is allowed to use. Nothing else is available to it."""

    application_id: Any
    apply_url: str
    values: dict[str, str]
    resume_path: Path | None = None
    cover_letter_path: Path | None = None
    approved_answers: dict[str, str] = field(default_factory=dict)
    trace_dir: Path | None = None
    # Optional: enables doc 14's model-matched screening questions. Without it
    # only the regex-known questions are answered, which is still safe.
    gateway: Any | None = None


class SessionRecorder:
    """Collects what happened, for application_events and the UI panel."""

    def __init__(self) -> None:
        self.filled: list[FilledField] = []
        self.uploaded: list[str] = []
        self.unanswered: list[UnansweredQuestion] = []
        self.pauses: list[PauseReason] = []
        self.events: list[tuple[AssistStep, str, datetime]] = []

    def log(self, step: AssistStep, detail: str) -> None:
        self.events.append((step, detail, datetime.now(UTC)))
        logger.info("assist %s: %s", step.value, detail)

    def note_filled(self, label: str, value: str, selector: str | None = None) -> None:
        preview = value[:MAX_VALUE_PREVIEW] + ("…" if len(value) > MAX_VALUE_PREVIEW else "")
        self.filled.append(
            FilledField(label=label, selector=selector, value_preview=preview)
        )
        self.log(AssistStep.FIELD_FILLED, f"{label} = {preview}")

    def note_pause(self, reason: PauseReason, detail: str) -> None:
        if reason not in self.pauses:
            self.pauses.append(reason)
        self.log(AssistStep.PAUSED, f"{reason.value}: {detail}")


async def _set_value(locator: Any, value: str) -> bool:
    """Fill a control, choosing the right verb for its element type.

    fill() does not work on a <select>, and work authorisation -- one of the
    most common ATS questions -- is almost always a dropdown, so without this
    the assistant reported it as unanswerable even with an approved answer.
    """
    try:
        tag = (await locator.evaluate("el => el.tagName")).lower()
    except Exception:  # noqa: BLE001
        return False

    if tag == "select":
        # Try the value, then the visible label, then a case-insensitive match
        # against the real options, since forms spell "Yes" however they like.
        for attempt in ({"value": value}, {"label": value}):
            try:
                await locator.select_option(timeout=FILL_TIMEOUT_MS, **attempt)
                return True
            except Exception:  # noqa: BLE001
                continue
        try:
            options = await locator.evaluate(
                "el => Array.from(el.options).map(o => [o.value, o.text])"
            )
            wanted = value.strip().lower()
            for opt_value, opt_text in options:
                if wanted in (str(opt_value).lower(), str(opt_text).strip().lower()):
                    await locator.select_option(value=opt_value, timeout=FILL_TIMEOUT_MS)
                    return True
        except Exception:  # noqa: BLE001
            return False
        return False

    if tag == "input":
        try:
            input_type = (
                await locator.evaluate("el => (el.type || '').toLowerCase()")
            )
        except Exception:  # noqa: BLE001
            input_type = ""
        if input_type == "checkbox":
            # Never tick a checkbox: the only one on these forms is the human
            # check, which doc 14 rule 5 reserves for the user.
            return False

    try:
        await locator.fill(value, timeout=FILL_TIMEOUT_MS)
        return True
    except Exception:  # noqa: BLE001
        return False


async def _fill_by_label(page: Any, label: str, value: str) -> bool:
    """Try the label first, which is what doc 14 asks for."""
    try:
        locator = page.get_by_label(label, exact=False).first
    except Exception:  # noqa: BLE001 - a miss is expected; fall through to CSS
        return False
    return await _set_value(locator, value)


async def _fill_by_css(page: Any, selectors: tuple[str, ...], value: str) -> str | None:
    for selector in selectors:
        try:
            await page.fill(selector, value, timeout=FILL_TIMEOUT_MS)
            return selector
        except Exception:  # noqa: BLE001
            continue
    return None


async def _visible_labels(page: Any) -> list[tuple[str, str]]:
    """Every form label on the page, with the id it points at."""
    return list(
        await page.evaluate(
            """
            () => Array.from(document.querySelectorAll('label'))
              .map(l => [ (l.textContent || '').trim(), l.getAttribute('for') || '' ])
              .filter(([t]) => t.length > 0)
            """
        )
    )


async def _detect_blockers(page: Any, rec: SessionRecorder) -> None:
    """Doc 14 rule 5: find the things a person has to handle."""
    body = (await page.inner_text("body")) or ""
    if looks_like_captcha(body):
        rec.note_pause(PauseReason.CAPTCHA, "the form asks a human to confirm")
    if looks_like_login_wall(body):
        rec.note_pause(PauseReason.LOGIN_WALL, "the form wants an account")


async def _answer_questions(
    page: Any, ctx: AssistContext, rec: SessionRecorder, handled: set[str]
) -> None:
    """Fill custom questions from approved answers; leave the rest alone."""
    for text, target_id in await _visible_labels(page):
        folded = normalise_label(text)
        if not folded or folded in handled:
            continue
        if match_field(text, TEXT_FIELDS) or match_field(text, FILE_FIELDS):
            continue  # a standard field, already attempted
        if looks_like_captcha(text):
            continue  # already reported as a blocker

        # Voluntary self-identification: skipped silently, not even listed as
        # an open question, because it is not the assistant's business.
        if is_sensitive(text) or is_sensitive(target_id):
            rec.log(AssistStep.PAUSED, f"skipped a voluntary field: {text[:60]}")
            handled.add(folded)
            continue

        key, reason = await match_question(ctx.gateway, text, ctx.approved_answers)
        answer = ctx.approved_answers.get(key or "")
        if key and answer:
            filled = await _fill_by_label(page, text, answer)
            if not filled and target_id:
                try:
                    filled = await _set_value(page.locator(f"#{target_id}"), answer)
                except Exception:  # noqa: BLE001
                    filled = False
            if filled:
                rec.log(
                    AssistStep.QUESTION_ANSWERED,
                    f"{text[:70]} = {answer[:40]} ({reason})",
                )
                handled.add(folded)
                continue
            reason = "Found an answer but could not fill the field."

        # Doc 14 rule 5: anything uncertain is the user's, not ours.
        rec.unanswered.append(UnansweredQuestion(label=text[:200], reason=reason))
        rec.note_pause(PauseReason.UNKNOWN_QUESTION, text[:70])


async def run_assist_session(
    ctx: AssistContext, *, headless: bool | None = None
) -> AssistSessionResult:
    """Drive one supervised session and hand over.

    Headed by default (doc 14 rule 3): the user watches it work. `headless` is
    only forced in tests, never when acting for a person.
    """
    from playwright.async_api import async_playwright

    visible = settings.apply_assist_headless is False if headless is None else not headless
    rec = SessionRecorder()
    trace_path: Path | None = None

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=not visible)
        context = await browser.new_context(accept_downloads=False)
        if ctx.trace_dir:
            ctx.trace_dir.mkdir(parents=True, exist_ok=True)
            await context.tracing.start(screenshots=True, snapshots=True, sources=False)
        page = await context.new_page()
        page.set_default_timeout(PAGE_TIMEOUT_MS)

        try:
            await page.goto(ctx.apply_url, wait_until="domcontentloaded")
            rec.log(AssistStep.OPENED, ctx.apply_url)

            await _detect_blockers(page, rec)

            # Greenhouse asks for first and last name, Lever for one full
            # name, so the wrong pair would be filled on either without this.
            platform = platform_for(ctx.apply_url)
            rec.log(AssistStep.OPENED, f"detected {platform.value} form")

            handled: set[str] = set()
            for spec in TEXT_FIELDS:
                if skip_for_platform(spec.key, platform):
                    continue
                value = ctx.values.get(spec.key)
                if not value:
                    continue
                label_used = spec.labels[0]
                if await _fill_by_label(page, label_used, value):
                    rec.note_filled(label_used, value)
                    handled.add(normalise_label(label_used))
                    continue
                selector = await _fill_by_css(
                    page, selectors_for(spec, platform), value
                )
                if selector:
                    rec.note_filled(spec.key, value, selector)
                    handled.add(normalise_label(label_used))

            await _upload_files(page, ctx, rec, platform)
            await _answer_questions(page, ctx, rec, handled)

            # Doc 14 rule 4. Highlight, never click.
            for selector in (
                "button#submit_application",
                "button[type='submit']",
                "input[type='submit']",
            ):
                try:
                    if await page.evaluate(HIGHLIGHT_JS, selector):
                        break
                except Exception:  # noqa: BLE001
                    continue

            rec.note_pause(
                PauseReason.READY_FOR_SUBMIT,
                "filled what it could; you review and press Submit",
            )
            rec.log(
                AssistStep.HANDOVER,
                f"{len(rec.filled)} fields, {len(rec.uploaded)} files, "
                f"{len(rec.unanswered)} questions left for you",
            )
            outcome = AssistOutcome.HANDOVER
            message = _handover_message(rec)
        except Exception as exc:  # noqa: BLE001 - report, never crash the worker
            logger.exception("assist session failed")
            rec.log(AssistStep.FAILED, f"{type(exc).__name__}: {exc}"[:200])
            outcome = AssistOutcome.FAILED
            message = f"The assistant stopped early: {type(exc).__name__}."
        finally:
            if ctx.trace_dir:
                trace_path = ctx.trace_dir / f"assist-{ctx.application_id}.zip"
                try:
                    await context.tracing.stop(path=str(trace_path))
                except Exception:  # noqa: BLE001
                    trace_path = None
            await context.close()
            await browser.close()

    return AssistSessionResult(
        application_id=ctx.application_id,
        outcome=outcome,
        url=ctx.apply_url,
        filled=rec.filled,
        uploaded=rec.uploaded,
        unanswered=rec.unanswered,
        pause_reasons=rec.pauses,
        message=message,
        trace_path=str(trace_path) if trace_path else None,
        submitted=False,
    )


async def _upload_files(
    page: Any, ctx: AssistContext, rec: SessionRecorder, platform: Any
) -> None:
    """Attach the approved PDFs, reporting a failure rather than hiding it."""
    for spec, path in (
        (FILE_FIELDS[0], ctx.resume_path),
        (FILE_FIELDS[1], ctx.cover_letter_path),
    ):
        if path is None or not path.is_file():
            continue
        if skip_for_platform(spec.key, platform):
            continue  # Lever has no separate cover-letter upload
        if not await _set_input_files(page, spec, path, platform):
            rec.note_pause(
                PauseReason.UPLOAD_FAILED, f"could not attach the {spec.key}"
            )
            continue
        rec.uploaded.append(spec.key)
        rec.log(AssistStep.FILE_UPLOADED, f"{spec.key} = {path.name}")


async def _set_input_files(
    page: Any, spec: FieldSpec, path: Path, platform: Any = None
) -> bool:
    # Real forms hide the file input and show a styled button instead
    # (Greenhouse uses class="visually-hidden", Lever
    # "invisible-resume-upload"). set_input_files works on a hidden input, so
    # the selectors are tried directly rather than clicking the button.
    candidates = selectors_for(spec, platform) if platform else spec.css
    for selector in candidates:
        try:
            await page.set_input_files(selector, str(path), timeout=FILL_TIMEOUT_MS)
            return True
        except Exception:  # noqa: BLE001
            continue
    try:
        await page.get_by_label(spec.labels[0], exact=False).first.set_input_files(
            str(path), timeout=FILL_TIMEOUT_MS
        )
        return True
    except Exception:  # noqa: BLE001
        return False


def _handover_message(rec: SessionRecorder) -> str:
    parts = [f"Filled {len(rec.filled)} field(s)"]
    if rec.uploaded:
        parts.append(f"uploaded {len(rec.uploaded)} document(s)")
    if rec.unanswered:
        parts.append(f"{len(rec.unanswered)} question(s) need you")
    if PauseReason.CAPTCHA in rec.pauses:
        parts.append("and there is a human check to tick")
    return ", ".join(parts) + ". Review everything, then press Submit yourself."
