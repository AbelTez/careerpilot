"""Registration owns its own codes and its own mail, so both are tested here.

Supabase's admin API and the SMTP server are both replaced: these tests are
about the rules -- expiry, attempt budget, resend cooldown, re-registration of
an abandoned address -- not about reaching anyone's inbox.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import service, supabase_admin
from app.auth.models import EmailVerification
from app.core.config import settings
from app.notifications import email as mailer

EMAIL = "selam@example.com"
PASSWORD = "hunter2-hunter2"


class FakeAdmin:
    """Stands in for Supabase's admin API, remembering what it was told."""

    def __init__(self, existing: dict[str, Any] | None = None) -> None:
        self.existing = existing
        self.created: list[str] = []
        self.confirmed: list[uuid.UUID] = []
        self.passwords: list[uuid.UUID] = []
        self.deleted: list[uuid.UUID] = []

    async def find_user_by_email(self, email: str) -> dict[str, Any] | None:
        return self.existing

    async def create_unconfirmed_user(self, email: str, password: str) -> dict[str, Any]:
        self.created.append(email)
        user = {"id": str(uuid.uuid4()), "email": email, "email_confirmed_at": None}
        self.existing = user
        return user

    async def set_password(self, user_id: uuid.UUID, password: str) -> None:
        self.passwords.append(user_id)

    async def confirm_email(self, user_id: uuid.UUID) -> None:
        self.confirmed.append(user_id)

    async def delete_user(self, user_id: uuid.UUID) -> None:
        self.deleted.append(user_id)


class Outbox:
    """Collects what would have been emailed, and can be told to fail."""

    def __init__(self, *, fail: bool = False) -> None:
        self.messages: list[dict[str, str]] = []
        self.fail = fail

    async def send(self, *, to: str, subject: str, text: str, html: str | None = None) -> None:
        if self.fail:
            raise mailer.EmailError("smtp refused the message")
        self.messages.append({"to": to, "subject": subject, "text": text})

    @property
    def codes(self) -> list[str]:
        """The codes as the recipient would read them."""
        found = []
        for message in self.messages:
            for token in message["text"].split():
                if token.isdigit() and len(token) == settings.otp_length:
                    found.append(token)
        return found


@pytest.fixture
def admin(monkeypatch: pytest.MonkeyPatch) -> FakeAdmin:
    fake = FakeAdmin()
    # Patch the module itself, not service.supabase_admin: the service looks
    # these up on the module at call time, so one patch covers both.
    for name in (
        "find_user_by_email", "create_unconfirmed_user", "set_password",
        "confirm_email", "delete_user",
    ):
        monkeypatch.setattr(supabase_admin, name, getattr(fake, name))
    return fake


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Outbox:
    box = Outbox()
    monkeypatch.setattr(mailer, "send", box.send)
    monkeypatch.setattr(settings, "otp_pepper", "test-pepper")
    return box


def test_a_generated_code_is_digits_of_the_configured_length() -> None:
    code = service.generate_code()
    assert len(code) == settings.otp_length
    assert code.isdigit()


def test_two_codes_in_a_row_differ() -> None:
    # Not proof of randomness, but a constant would fail it.
    assert len({service.generate_code() for _ in range(20)}) > 1


def test_the_code_is_not_recoverable_from_what_is_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "otp_pepper", "test-pepper")
    stored = service.hash_code("123456")
    assert "123456" not in stored
    assert service.code_matches("123456", stored)
    assert not service.code_matches("123457", stored)


async def test_registering_creates_the_account_and_emails_a_code(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email=EMAIL, password=PASSWORD)

    assert admin.created == [EMAIL]
    assert len(outbox.messages) == 1
    assert outbox.messages[0]["to"] == EMAIL
    assert outbox.codes, "the email should contain a readable code"

    row = await db.scalar(select(EmailVerification).where(EmailVerification.email == EMAIL))
    assert row is not None
    assert row.code_hash != outbox.codes[0], "the plain code must not be stored"


async def test_the_emailed_code_confirms_the_account(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email=EMAIL, password=PASSWORD)
    code = outbox.codes[0]

    user_id = await service.verify_code(db, email=EMAIL, code=code)

    assert admin.confirmed == [user_id]
    row = await db.scalar(select(EmailVerification).where(EmailVerification.email == EMAIL))
    assert row is not None and row.consumed_at is not None


async def test_a_code_cannot_be_used_twice(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email=EMAIL, password=PASSWORD)
    code = outbox.codes[0]
    await service.verify_code(db, email=EMAIL, code=code)

    with pytest.raises(service.NoPendingVerification):
        await service.verify_code(db, email=EMAIL, code=code)


async def test_a_wrong_code_is_rejected_and_counted(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email=EMAIL, password=PASSWORD)

    with pytest.raises(service.CodeRejected):
        await service.verify_code(db, email=EMAIL, code="000000")

    row = await db.scalar(select(EmailVerification).where(EmailVerification.email == EMAIL))
    assert row is not None and row.attempts == 1
    assert admin.confirmed == []


async def test_guessing_runs_out_of_attempts(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "otp_max_attempts", 3)
    await service.start_registration(db, email=EMAIL, password=PASSWORD)
    real_code = outbox.codes[0]

    for _ in range(3):
        with pytest.raises(service.CodeRejected):
            await service.verify_code(db, email=EMAIL, code="000000")

    # The budget is spent, so even the right code is refused now.
    with pytest.raises(service.NoPendingVerification):
        await service.verify_code(db, email=EMAIL, code=real_code)
    assert admin.confirmed == []


async def test_an_expired_code_is_refused(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email=EMAIL, password=PASSWORD)
    code = outbox.codes[0]

    row = await db.scalar(select(EmailVerification).where(EmailVerification.email == EMAIL))
    assert row is not None
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()

    with pytest.raises(service.CodeRejected):
        await service.verify_code(db, email=EMAIL, code=code)
    assert admin.confirmed == []


async def test_a_confirmed_address_cannot_be_registered_again(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    admin.existing = {
        "id": str(uuid.uuid4()),
        "email": EMAIL,
        "email_confirmed_at": datetime.now(UTC).isoformat(),
    }
    with pytest.raises(service.EmailTaken):
        await service.start_registration(db, email=EMAIL, password=PASSWORD)
    assert outbox.messages == []


async def test_an_abandoned_registration_can_be_started_again(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    """An unconfirmed account must not make the address look taken."""
    existing_id = uuid.uuid4()
    admin.existing = {"id": str(existing_id), "email": EMAIL, "email_confirmed_at": None}

    await service.start_registration(db, email=EMAIL, password="a-different-one")

    assert admin.passwords == [existing_id], "the new password should win"
    assert admin.created == []
    assert len(outbox.messages) == 1


async def test_issuing_a_new_code_invalidates_the_previous_one(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "otp_resend_seconds", 0)
    await service.start_registration(db, email=EMAIL, password=PASSWORD)
    first = outbox.codes[0]

    await service.resend_code(db, email=EMAIL)
    second = outbox.codes[1]
    assert first != second

    with pytest.raises(service.CodeRejected):
        await service.verify_code(db, email=EMAIL, code=first)
    await service.verify_code(db, email=EMAIL, code=second)


async def test_resending_too_soon_is_refused(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "otp_resend_seconds", 300)
    await service.start_registration(db, email=EMAIL, password=PASSWORD)

    with pytest.raises(service.ResendTooSoon) as caught:
        await service.resend_code(db, email=EMAIL)
    assert caught.value.seconds_remaining > 0
    assert len(outbox.messages) == 1


async def test_a_failed_send_leaves_no_half_made_account(
    db: AsyncSession, admin: FakeAdmin, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An account nobody can confirm would make the address look taken."""
    box = Outbox(fail=True)
    monkeypatch.setattr(mailer, "send", box.send)

    with pytest.raises(mailer.EmailError):
        await service.start_registration(db, email=EMAIL, password=PASSWORD)

    assert admin.created == [EMAIL]
    assert admin.deleted, "the unusable account should have been removed"
    assert await db.scalar(
        select(EmailVerification).where(EmailVerification.email == EMAIL)
    ) is None


async def test_the_address_is_normalised(
    db: AsyncSession, admin: FakeAdmin, outbox: Outbox
) -> None:
    await service.start_registration(db, email="  Selam@Example.COM ", password=PASSWORD)
    assert admin.created == [EMAIL]
    # Verification has to find it however the person capitalises it.
    await service.verify_code(db, email="SELAM@example.com", code=outbox.codes[0])
    assert admin.confirmed


async def test_the_truncate_list_covers_every_table(db: AsyncSession) -> None:
    """A table missing from TABLES leaks rows into the next test.

    That is how this file first failed: the three tests that read back a
    verification row passed alone and failed together, because rows from
    earlier tests were still there. Asserting the list is complete makes the
    next new table fail here instead of somewhere unrelated.
    """
    from app.core.db import Base
    from tests.conftest import TABLES

    mapped = {table.name for table in Base.metadata.sorted_tables}
    missing = mapped - set(TABLES) - {"alembic_version"}
    assert not missing, f"add these to TABLES in conftest.py: {sorted(missing)}"
