"""The rules that decide whether an assist session may start (doc 14).

These are checked before a browser is launched, and they are the reason the
assistant is safe to demo: it cannot act on an application the user has not
approved, cannot open a host we have not allow-listed, and cannot run against
documents that changed after approval.
"""

from __future__ import annotations

from urllib.parse import urlparse

from app.applications.models import Application
from app.applications.state import ApplicationStatus
from app.core.config import settings


def allowed_hosts() -> set[str]:
    return {
        h.strip().lower()
        for h in settings.apply_assist_allowed_hosts.split(",")
        if h.strip()
    }


def host_of(url: str | None) -> str | None:
    if not url:
        return None
    try:
        host = urlparse(url).hostname
    except ValueError:
        return None
    return host.lower() if host else None


def is_host_allowed(url: str | None) -> bool:
    """Doc 14 rule 2. An exact host match, or a subdomain of an allowed host.

    Suffix matching is anchored on a dot so "notgreenhouse.io" cannot pass as a
    subdomain of "greenhouse.io".
    """
    host = host_of(url)
    if not host:
        return False
    for allowed in allowed_hosts():
        if host == allowed or host.endswith(f".{allowed}"):
            return True
    return False


def check_can_start(
    application: Application, *, apply_url: str | None, current_hash: str
) -> tuple[bool, str | None]:
    """Whether a session may start, and the reason if not."""
    if application.status != ApplicationStatus.APPROVED:
        return False, (
            f"The application is {application.status}. The assistant only runs on "
            "an approved application."
        )
    if not application.approved_hash:
        return False, "This application has no recorded approval."
    if application.approved_hash != current_hash:
        # Doc 14 rule 1 and doc 02 rule 2: the documents moved after approval.
        return False, (
            "The documents changed after approval. Approve the current version "
            "before running the assistant."
        )
    if not apply_url:
        return False, "This application has no apply URL."
    if not is_host_allowed(apply_url):
        host = host_of(apply_url) or "unknown"
        return False, (
            f"{host} is not in APPLY_ASSIST_ALLOWED_HOSTS, so the assistant will "
            "not open it."
        )
    return True, None
