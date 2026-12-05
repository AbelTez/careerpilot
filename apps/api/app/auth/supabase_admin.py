"""The bits of Supabase's admin API that registration needs.

Supabase stays the user store -- it owns passwords and issues the sessions the
rest of the app verifies -- but it no longer sends mail. Creating a user
through the admin API with email_confirm false does not trigger a
confirmation email, which is the whole point: the code comes from our own SMTP
instead, with our own template and our own send rate.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

import httpx

from app.core.config import settings

logger = logging.getLogger("careerpilot.auth.supabase_admin")

TIMEOUT_SECONDS = 15.0


class AdminError(RuntimeError):
    """An admin call failed. The message is safe to log, not to show a user."""


class EmailAlreadyRegistered(AdminError):
    """The address already has a confirmed account."""


def _headers() -> dict[str, str]:
    key = settings.supabase_service_role_key
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def is_configured() -> bool:
    return bool(settings.supabase_url and settings.supabase_service_role_key)


async def _request(
    method: str, path: str, *, json: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not is_configured():
        raise AdminError("SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY is not set")
    url = f"{settings.supabase_url.rstrip('/')}/auth/v1{path}"
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
        response = await client.request(method, url, headers=_headers(), json=json, params=params)
    if response.status_code >= 400:
        raise AdminError(f"{response.status_code} {response.text[:300]}")
    if not response.content:
        return {}
    body: Any = response.json()
    return body if isinstance(body, dict) else {"data": body}


async def find_user_by_email(email: str) -> dict[str, Any] | None:
    """Look one account up by address, or None.

    The admin list endpoint's filter is a substring match, so the address is
    compared again here rather than trusting the first row back.
    """
    body = await _request("GET", "/admin/users", params={"page": 1, "per_page": 50,
                                                         "filter": email})
    wanted = email.strip().lower()
    users: list[dict[str, Any]] = body.get("users", [])
    for user in users:
        if str(user.get("email", "")).lower() == wanted:
            return user
    return None


async def create_unconfirmed_user(email: str, password: str) -> dict[str, Any]:
    """Create an account that cannot sign in until its email is verified.

    email_confirm stays false so Supabase sends nothing and
    signInWithPassword is refused until we flip it.
    """
    try:
        return await _request(
            "POST", "/admin/users",
            json={"email": email, "password": password, "email_confirm": False},
        )
    except AdminError as exc:
        if "already been registered" in str(exc) or "already exists" in str(exc):
            raise EmailAlreadyRegistered(email) from exc
        raise


async def set_password(user_id: UUID, password: str) -> None:
    """Replace the password on an existing unconfirmed account.

    Someone who abandoned registration and started again should not be told
    their address is taken by an account they never finished creating.
    """
    await _request("PUT", f"/admin/users/{user_id}", json={"password": password})


async def confirm_email(user_id: UUID) -> None:
    """Mark the address verified, which is what lets the account sign in."""
    await _request("PUT", f"/admin/users/{user_id}", json={"email_confirm": True})


async def delete_user(user_id: UUID) -> None:
    """Used when registration fails after the account was created."""
    await _request("DELETE", f"/admin/users/{user_id}")
