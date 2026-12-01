"""Idempotent job keys (week 2 day 1).

The scheduler and a "run now" click can land in the same window. ARQ
deduplicates by job id, so the key has to be identical for both within one
scheduling interval and different across intervals.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import settings
from app.discovery.tasks import discovery_job_key


def test_two_triggers_in_the_same_window_share_a_key() -> None:
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert discovery_job_key(None, now=now) == discovery_job_key(
        None, now=now + timedelta(minutes=30)
    )


def test_the_key_changes_in_the_next_window() -> None:
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    later = now + timedelta(hours=settings.discovery_interval_hours + 1)
    assert discovery_job_key(None, now=now) != discovery_job_key(None, now=later)


def test_different_source_selections_do_not_collide() -> None:
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert discovery_job_key(["himalayas"], now=now) != discovery_job_key(None, now=now)
    assert discovery_job_key(["himalayas"], now=now) != discovery_job_key(
        ["greenhouse"], now=now
    )


def test_source_order_does_not_change_the_key() -> None:
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    assert discovery_job_key(["a", "b"], now=now) == discovery_job_key(["b", "a"], now=now)


def test_a_zero_interval_cannot_divide_by_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "discovery_interval_hours", 0)
    assert discovery_job_key(None, now=datetime(2026, 12, 1, tzinfo=UTC))


def test_the_worker_registers_the_discovery_task() -> None:
    from worker import WorkerSettings

    names = {getattr(f, "__name__", str(f)) for f in WorkerSettings.functions}
    assert "run_discovery_task" in names
    # A source being briefly unreachable should be retried, not lost.
    assert WorkerSettings.max_tries >= 2
    # Discovery walks several boards, so it must not be killed mid-run.
    assert WorkerSettings.job_timeout >= 300
