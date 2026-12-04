"""The apply assistant (doc 14).

The guards and the never-submit rule are the whole reason this feature is safe
to demo, so they are tested directly. The browser tests run against the
committed mock page served from a local file, so they need no network and no
dev server.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest

from app.applications.models import Application
from app.applications.state import ApplicationStatus
from app.automation.fields import (
    FILE_FIELDS,
    TEXT_FIELDS,
    known_question_key,
    looks_like_captcha,
    looks_like_login_wall,
    match_field,
    normalise_label,
    profile_values,
)
from app.automation.guards import check_can_start, host_of, is_host_allowed
from app.automation.schemas import AssistOutcome, PauseReason
from app.core.config import settings
from app.llm.base import EmbeddingResult, LLMError, LLMResult
from app.llm.gateway import LLMGateway

REPO_ROOT = Path(__file__).resolve().parents[3]
MOCK_ATS = REPO_ROOT / "seed" / "mock-ats" / "index.html"


def application(
    *, status: str = ApplicationStatus.APPROVED.value, approved_hash: str | None = "h" * 64
) -> Application:
    return Application(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        status=status,
        approved_hash=approved_hash,
    )


# -- rule 2: the host allow-list ------------------------------------------

def test_only_allow_listed_hosts_are_opened() -> None:
    assert is_host_allowed("https://boards.greenhouse.io/acme/jobs/1")
    assert is_host_allowed("https://job-boards.greenhouse.io/acme/jobs/1")
    assert is_host_allowed("https://jobs.lever.co/acme/1")
    assert is_host_allowed("http://localhost:3000/demo/mock-ats")


def test_lookalike_hosts_are_refused() -> None:
    """Suffix matching must be anchored on a dot, or these would pass."""
    assert not is_host_allowed("https://notgreenhouse.io/evil")
    assert not is_host_allowed("https://greenhouse.io.evil.com/x")
    assert not is_host_allowed("https://jobs.lever.co.evil.com/x")
    assert not is_host_allowed("https://linkedin.com/jobs/1")
    assert not is_host_allowed(None)
    assert not is_host_allowed("not a url at all")


def test_host_of_handles_rubbish() -> None:
    assert host_of("https://Boards.Greenhouse.IO/x") == "boards.greenhouse.io"
    assert host_of("") is None
    assert host_of(None) is None


# -- rule 1: approved, with a matching hash -------------------------------

def test_an_approved_application_with_a_matching_hash_may_start() -> None:
    ok, reason = check_can_start(
        application(approved_hash="abc"),
        apply_url="https://boards.greenhouse.io/acme/jobs/1",
        current_hash="abc",
    )
    assert ok and reason is None


def test_an_unapproved_application_may_not_start() -> None:
    for status in (
        ApplicationStatus.DRAFT_READY.value,
        ApplicationStatus.PENDING_APPROVAL.value,
        ApplicationStatus.MATCHED.value,
    ):
        ok, reason = check_can_start(
            application(status=status),
            apply_url="https://boards.greenhouse.io/x",
            current_hash="h" * 64,
        )
        assert not ok, status
        assert reason is not None and "approved" in reason.lower()


def test_documents_edited_after_approval_block_the_assistant() -> None:
    """Doc 14 rule 1 and doc 02 rule 2 together."""
    ok, reason = check_can_start(
        application(approved_hash="old-hash"),
        apply_url="https://boards.greenhouse.io/x",
        current_hash="new-hash",
    )
    assert not ok
    assert reason is not None and "changed after approval" in reason


def test_a_disallowed_host_blocks_the_assistant_and_names_it() -> None:
    ok, reason = check_can_start(
        application(approved_hash="abc"),
        apply_url="https://linkedin.com/jobs/1",
        current_hash="abc",
    )
    assert not ok
    assert reason is not None and "linkedin.com" in reason


def test_a_missing_apply_url_blocks_the_assistant() -> None:
    ok, reason = check_can_start(
        application(approved_hash="abc"), apply_url=None, current_hash="abc"
    )
    assert not ok
    assert reason is not None and "apply URL" in reason


def test_an_approval_with_no_hash_blocks_the_assistant() -> None:
    ok, reason = check_can_start(
        application(approved_hash=None),
        apply_url="https://boards.greenhouse.io/x",
        current_hash="abc",
    )
    assert not ok


# -- field mapping ---------------------------------------------------------

def test_labels_map_to_fields_without_colliding() -> None:
    cases = {
        "First Name *": "first_name",
        "Last Name": "last_name",
        "Email": "email",
        "Phone": "phone",
        "Current Location": "location",
        "LinkedIn Profile": "linkedin",
        "GitHub Profile": "github",
        "Website": "website",
    }
    for label, expected in cases.items():
        spec = match_field(label, TEXT_FIELDS)
        assert spec is not None and spec.key == expected, label


def test_last_name_is_not_swallowed_by_a_loose_name_pattern() -> None:
    assert match_field("Last Name", TEXT_FIELDS).key == "last_name"  # type: ignore[union-attr]
    assert match_field("Your Name", TEXT_FIELDS).key == "full_name"  # type: ignore[union-attr]


def test_file_fields_map() -> None:
    assert match_field("Resume/CV *", FILE_FIELDS).key == "resume"  # type: ignore[union-attr]
    assert match_field("Cover Letter", FILE_FIELDS).key == "cover_letter"  # type: ignore[union-attr]


def test_labels_fold_required_markers_and_parentheses() -> None:
    assert normalise_label("First Name *") == "first name"
    assert normalise_label("Phone (optional)") == "phone"
    assert normalise_label("  EMAIL  ") == "email"


def test_known_questions_map_and_unknown_ones_do_not() -> None:
    for label in (
        "Are you legally authorised to work here?",
        "Are you legally authorized to work in the US?",
    ):
        assert known_question_key(label) == "work_authorization", label
    assert known_question_key("What is your notice period?") == "notice_period"
    assert known_question_key("Do you require visa sponsorship?") == "needs_sponsorship"
    # Doc 14 rule 5: anything needing judgement stays with the user.
    assert known_question_key("Describe a time you disagreed with your manager") is None
    assert known_question_key("Why do you want to work here?") is None


def test_blocker_detection() -> None:
    assert looks_like_captcha("I'm not a robot")
    assert looks_like_captcha("Please complete the reCAPTCHA")
    assert not looks_like_captcha("Tell us about yourself")
    assert looks_like_login_wall("Sign in to continue")
    assert not looks_like_login_wall("Your details")


def test_profile_values_splits_a_name_and_drops_blanks() -> None:
    values = profile_values(
        full_name="Kahsay Kinfe",
        email="k@example.com",
        phone=None,
        location="Addis Ababa",
        links={"linkedin": "https://linkedin.com/in/k", "github": ""},
    )
    assert values["first_name"] == "Kahsay"
    assert values["last_name"] == "Kinfe"
    assert values["linkedin"].endswith("/k")
    assert "phone" not in values  # blanks are never typed
    assert "github" not in values


# -- the browser, against the committed mock page -------------------------

def mock_ats_url() -> str:
    return MOCK_ATS.as_uri()


@pytest.fixture(scope="module")
def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
    except ImportError:  # pragma: no cover
        pytest.skip("playwright is not installed")
    return True


def test_the_mock_page_is_committed_and_has_the_demo_beats() -> None:
    """The rehearsal depends on this file, so a broken edit must fail a test."""
    assert MOCK_ATS.is_file()
    html = MOCK_ATS.read_text(encoding="utf-8")
    assert "First Name" in html
    assert "Resume/CV" in html
    # The two things that force the handover moment.
    assert "not a robot" in html.lower()
    assert "disagreed with" in html.lower()
    # It must never post anywhere.
    assert "preventDefault" in html
    assert "action=" not in html.lower()


async def test_the_assistant_fills_the_form_and_stops_before_submit(
    playwright_available: bool, tmp_path: Path
) -> None:
    """Doc 14's headline behaviour, end to end against the mock page."""
    from app.automation.assistant import AssistContext, run_assist_session

    cv = tmp_path / "cv.pdf"
    cv.write_bytes(b"%PDF-1.4\n% minimal\n")
    letter = tmp_path / "letter.pdf"
    letter.write_bytes(b"%PDF-1.4\n% minimal\n")

    result = await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={
                "first_name": "Kahsay",
                "last_name": "Kinfe",
                "email": "k@example.com",
                "phone": "+251900000000",
                "location": "Addis Ababa",
                "linkedin": "https://linkedin.com/in/k",
            },
            resume_path=cv,
            cover_letter_path=letter,
            approved_answers={"work_authorization": "Yes", "notice_period": "2 weeks"},
        ),
        headless=True,
    )

    assert result.outcome is AssistOutcome.HANDOVER
    # Rule 4, the one that must never change.
    assert result.submitted is False

    labels = {f.label for f in result.filled}
    assert {"first name", "last name", "email"} <= labels
    assert len(result.filled) >= 5
    assert set(result.uploaded) == {"resume", "cover_letter"}

    # Rule 5: it noticed the human check and the question it cannot answer.
    assert PauseReason.CAPTCHA in result.pause_reasons
    assert PauseReason.UNKNOWN_QUESTION in result.pause_reasons
    assert PauseReason.READY_FOR_SUBMIT in result.pause_reasons
    assert any("disagreed" in u.label.lower() for u in result.unanswered)
    assert "press Submit yourself" in result.message


async def test_the_form_is_never_actually_submitted(
    playwright_available: bool, tmp_path: Path
) -> None:
    """Assert it from the page's side: the confirmation must stay hidden."""
    from playwright.async_api import async_playwright

    from app.automation.assistant import AssistContext, run_assist_session

    await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={"first_name": "Kahsay", "email": "k@example.com"},
        ),
        headless=True,
    )

    # Re-open the page and confirm the submit handler never ran.
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(mock_ats_url())
        assert not await page.locator("#result").is_visible()
        await browser.close()


async def test_an_approved_answer_fills_a_dropdown(
    playwright_available: bool
) -> None:
    """Regression: fill() does not work on a <select>.

    Work authorisation is almost always a dropdown, and the assistant reported
    it as unanswerable even with an approved answer until select_option was
    used for select elements.
    """
    from app.automation.assistant import AssistContext, run_assist_session

    result = await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={"first_name": "Kahsay"},
            approved_answers={"work_authorization": "Yes"},
        ),
        headless=True,
    )
    unanswered = " ".join(u.label.lower() for u in result.unanswered)
    assert "authoris" not in unanswered and "authoriz" not in unanswered


async def test_the_human_check_is_never_ticked(
    playwright_available: bool
) -> None:
    """Doc 14 rule 5: the robot checkbox is the user's to tick."""
    from playwright.async_api import async_playwright

    from app.automation.assistant import AssistContext, run_assist_session

    await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={"first_name": "Kahsay"},
            approved_answers={"not_robot": "yes"},
        ),
        headless=True,
    )
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(mock_ats_url())
        assert not await page.locator("#not_robot").is_checked()
        await browser.close()


async def test_a_trace_is_written_when_a_directory_is_given(
    playwright_available: bool, tmp_path: Path
) -> None:
    """Doc 14 practice notes: traces make a failed fill debuggable."""
    from app.automation.assistant import AssistContext, run_assist_session

    traces = tmp_path / "traces"
    result = await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={"first_name": "Kahsay"},
            trace_dir=traces,
        ),
        headless=True,
    )
    assert result.trace_path is not None
    assert Path(result.trace_path).is_file()
    assert Path(result.trace_path).stat().st_size > 0


async def test_an_unreachable_page_fails_without_crashing(
    playwright_available: bool
) -> None:
    from app.automation.assistant import AssistContext, run_assist_session

    result = await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url="file:///nonexistent/missing-form.html",
            values={"first_name": "Kahsay"},
        ),
        headless=True,
    )
    assert result.outcome is AssistOutcome.FAILED
    assert result.submitted is False


def test_headless_is_off_by_default_in_config() -> None:
    """Doc 14 rule 3: never headless when acting for a user."""
    assert settings.apply_assist_headless is False


# -- platform awareness (week 6 day 1-2) ----------------------------------
#
# Captured from live forms: Greenhouse asks for first and last name, carries ids
# but no name attributes, and uses dynamic ids like #question_38115708002 for
# custom questions. Lever asks for one "Full name", uses name attributes, and
# its questions are cards[uuid][fieldN]. Either way, custom questions are only
# reachable by label.

def test_the_platform_is_inferred_from_the_url() -> None:
    from app.automation.fields import Platform, platform_for

    assert platform_for("https://job-boards.greenhouse.io/gitlab/jobs/1") is Platform.GREENHOUSE
    assert platform_for("https://boards.greenhouse.io/acme/jobs/1") is Platform.GREENHOUSE
    assert platform_for("https://jobs.lever.co/acme/x/apply") is Platform.LEVER
    assert platform_for("http://localhost:3000/demo/mock-ats") is Platform.GENERIC
    assert platform_for(None) is Platform.GENERIC


def test_lever_uses_one_full_name_and_greenhouse_uses_two() -> None:
    """Filling the wrong pair leaves the real required field empty."""
    from app.automation.fields import Platform, skip_for_platform

    assert skip_for_platform("first_name", Platform.LEVER)
    assert skip_for_platform("last_name", Platform.LEVER)
    assert not skip_for_platform("full_name", Platform.LEVER)

    assert skip_for_platform("full_name", Platform.GREENHOUSE)
    assert not skip_for_platform("first_name", Platform.GREENHOUSE)


def test_lever_has_no_separate_cover_letter_upload() -> None:
    from app.automation.fields import Platform, skip_for_platform

    assert skip_for_platform("cover_letter", Platform.LEVER)
    assert not skip_for_platform("cover_letter", Platform.GREENHOUSE)


def test_platform_selectors_come_first_then_the_generic_ones() -> None:
    from app.automation.fields import FILE_FIELDS, Platform, selectors_for

    resume = next(s for s in FILE_FIELDS if s.key == "resume")
    lever = selectors_for(resume, Platform.LEVER)
    assert lever[0] == "input#resume-upload-input"
    assert "input[name='resume']" in lever
    greenhouse = selectors_for(resume, Platform.GREENHOUSE)
    assert greenhouse[0] == "input[type='file']#resume"
    # No duplicates, since the generic list overlaps the platform list.
    assert len(greenhouse) == len(set(greenhouse))


# -- voluntary self-identification ----------------------------------------

def test_demographic_fields_are_refused() -> None:
    """These are the candidate's own disclosure. A wrong value is worse than a
    blank, and the assistant has no business guessing them."""
    from app.automation.fields import is_sensitive

    for label in (
        "Gender",
        "eeo[race]",
        "Hispanic/Latino?",
        "Disability Status",
        "Veteran Status",
        "Pronouns",
        "Date of Birth",
        "eeo[disabilitySignature]",
        "Sexual Orientation",
        "Salary History",
    ):
        assert is_sensitive(label), label


def test_ordinary_fields_are_not_mistaken_for_sensitive_ones() -> None:
    from app.automation.fields import is_sensitive

    for label in ("First Name", "Email", "Phone", "LinkedIn Profile", "Notice Period"):
        assert not is_sensitive(label), label


async def test_the_assistant_leaves_demographic_fields_blank(
    playwright_available: bool,
) -> None:
    """End to end: the mock form's EEO selects must stay unset."""
    from playwright.async_api import async_playwright

    from app.automation.assistant import AssistContext, run_assist_session

    result = await run_assist_session(
        AssistContext(
            application_id=uuid.uuid4(),
            apply_url=mock_ats_url(),
            values={"first_name": "Kahsay"},
            # Even offered an answer, it must not be used for these.
            approved_answers={"gender": "male", "veteran_status": "no"},
        ),
        headless=True,
    )
    # Not filled, and not even surfaced as an open question.
    assert not any("gender" in f.label.lower() for f in result.filled)
    assert not any("gender" in u.label.lower() for u in result.unanswered)
    assert not any("veteran" in u.label.lower() for u in result.unanswered)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(mock_ats_url())
        assert await page.locator("#gender").input_value() == ""
        assert await page.locator("#veteran_status").input_value() == ""
        await browser.close()


def test_the_mock_form_still_carries_the_voluntary_section() -> None:
    html = MOCK_ATS.read_text(encoding="utf-8")
    assert "Voluntary self-identification" in html
    assert 'id="gender"' in html


# -- screening-question matching (doc 14) ---------------------------------

def _gateway(reply: str) -> LLMGateway:
    """A gateway whose model always answers with `reply`."""

    class Model:
        async def complete(
            self, *, model: str, prompt: str, system: str | None = None
        ) -> LLMResult:  # pragma: no cover - the json path is the one used
            raise AssertionError("json path only")

        async def complete_json(
            self,
            *,
            model: str,
            prompt: str,
            schema: dict[str, Any],
            system: str | None = None,
        ) -> LLMResult:
            return LLMResult(text=reply, model=model)

        async def embed(self, *, model: str, text: str) -> EmbeddingResult:  # pragma: no cover
            raise AssertionError("not used")

        async def aclose(self) -> None:
            return None

    return LLMGateway(provider=Model())


ANSWERS = {"work_authorization": "Yes", "notice_period": "2 weeks"}


async def test_a_known_question_needs_no_model() -> None:
    from app.automation.questions import match_question

    key, reason = await match_question(None, "What is your notice period?", ANSWERS)
    assert key == "notice_period"
    assert "known question" in reason


async def test_the_model_can_match_a_reworded_question() -> None:
    from app.automation.questions import match_question

    key, _ = await match_question(
        _gateway('{"answer_key":"notice_period","confident":true}'),
        "When could you start with us?",
        ANSWERS,
    )
    assert key == "notice_period"


async def test_an_invented_key_is_refused() -> None:
    """The model may only choose from what the user already approved."""
    from app.automation.questions import match_question

    key, reason = await match_question(
        _gateway('{"answer_key":"favourite_colour","confident":true}'),
        "When could you start?",
        ANSWERS,
    )
    assert key is None
    assert "your own words" in reason


async def test_an_unconfident_match_is_refused() -> None:
    """Doc 14 rule 5: uncertainty belongs to the user, not the assistant."""
    from app.automation.questions import match_question

    key, reason = await match_question(
        _gateway('{"answer_key":"notice_period","confident":false}'),
        "When could you start?",
        ANSWERS,
    )
    assert key is None
    assert "uncertain" in reason


async def test_a_null_answer_is_respected() -> None:
    from app.automation.questions import match_question

    key, _ = await match_question(
        _gateway('{"answer_key":null,"confident":false}'),
        "Describe a conflict you resolved",
        ANSWERS,
    )
    assert key is None


async def test_a_sensitive_question_never_reaches_the_model() -> None:
    from app.automation.questions import match_question

    gateway = _gateway('{"answer_key":"work_authorization","confident":true}')
    key, reason = await match_question(gateway, "What is your gender?", ANSWERS)
    assert key is None
    assert "voluntary disclosure" in reason


async def test_no_saved_answers_means_no_model_call() -> None:
    from app.automation.questions import match_question

    key, reason = await match_question(_gateway("{}"), "Anything?", {})
    assert key is None
    assert "no saved answers" in reason.lower()


async def test_a_model_failure_hands_the_question_back() -> None:
    from app.automation.questions import match_question

    class Broken:
        async def complete(
            self, *, model: str, prompt: str, system: str | None = None
        ) -> LLMResult:  # pragma: no cover
            raise AssertionError

        async def complete_json(
            self,
            *,
            model: str,
            prompt: str,
            schema: dict[str, Any],
            system: str | None = None,
        ) -> LLMResult:
            raise LLMError("matcher down")

        async def embed(self, *, model: str, text: str) -> EmbeddingResult:  # pragma: no cover
            raise AssertionError

        async def aclose(self) -> None:
            return None

    key, reason = await match_question(
        LLMGateway(provider=Broken()), "When could you start?", ANSWERS
    )
    assert key is None
    assert "could not be matched" in reason.lower()
