"""Role-based access control, JWT authentication, rate limiting, and tamper anomaly checks."""

from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from starlette.requests import Request

from backend.app.config import settings
from backend.app.storage.timeseries import TimeSeriesStore, iso_utc

ROLE_LEVELS: dict[str, int] = {
    "viewer": 1,
    "volunteer": 2,
    "maintainer": 3,
    "admin": 4,
}


@dataclass(frozen=True)
class AuthContext:
    actor: str
    role: str


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def issue_access_token(actor: str, role: str, secret: str | None = None, ttl_minutes: int = 480) -> str:
    if role not in ROLE_LEVELS:
        raise ValueError(f"Unknown role: {role}")
    now = datetime.now(timezone.utc)
    payload = {
        "sub": actor,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, secret or settings.jwt_secret, algorithm="HS256")


def verify_access_token(token: str, secret: str | None = None) -> AuthContext:
    try:
        decoded = jwt.decode(token, secret or settings.jwt_secret, algorithms=["HS256"])
        actor = str(decoded.get("sub", ""))
        role = str(decoded.get("role", ""))
        if not actor or role not in ROLE_LEVELS:
            raise AuthError(401, "Invalid token claims")
        return AuthContext(actor=actor, role=role)
    except jwt.PyJWTError as exc:
        raise AuthError(401, f"Invalid or expired token: {exc}") from exc


def require_role(request: Request, min_role: str) -> AuthContext:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise AuthError(401, "Missing Bearer token")
    token = auth_header.removeprefix("Bearer ").strip()
    ctx = verify_access_token(token)
    if ROLE_LEVELS[ctx.role] < ROLE_LEVELS[min_role]:
        raise AuthError(403, f"Requires role '{min_role}' or higher")
    return ctx


def verify_login_credentials(username: str, password: str) -> str | None:
    """Verify configured credentials and return role if valid.

    Production deployments set NEERMATTAM_ADMIN_PASS / NEERMATTAM_MAINTAINER_PASS /
    NEERMATTAM_VOLUNTEER_PASS via environment variables.
    """
    users: dict[str, tuple[str, str]] = {
        "admin": (os.getenv("NEERMATTAM_ADMIN_PASS", "neermattam-admin-dev"), "admin"),
        "maintainer": (os.getenv("NEERMATTAM_MAINTAINER_PASS", "neermattam-maint-dev"), "maintainer"),
        "volunteer": (os.getenv("NEERMATTAM_VOLUNTEER_PASS", "neermattam-vol-dev"), "volunteer"),
        "viewer": (os.getenv("NEERMATTAM_VIEWER_PASS", "neermattam-viewer-dev"), "viewer"),
    }
    entry = users.get(username)
    if not entry:
        return None
    expected_pw, role = entry
    if hmac.compare_digest(password, expected_pw):
        return role
    return None


class SlidingWindowRateLimiter:
    """In-memory per-client sliding window rate limiter."""

    def __init__(self, max_requests: int = 120, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, client_key: str, now_ts: float | None = None) -> bool:
        now = now_ts if now_ts is not None else time.monotonic()
        q = self._hits[client_key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            return False
        q.append(now)
        return True


def check_cross_site_tamper_anomaly(
    store: TimeSeriesStore,
    site: dict[str, Any],
    reading: dict[str, Any],
) -> bool:
    """Flag reading for human review if it jumps to high/overflow with zero rain while all ward peers are calm."""
    if reading.get("level_state") not in ("high", "overflow"):
        return False
    if int(reading.get("rain_tips") or 0) > 0:
        return False

    peers = [s for s in store.list_sites() if s["ward"] == site["ward"] and s["site_id"] != site["site_id"]]
    if len(peers) < 2:
        return False

    peer_states = []
    for p in peers:
        latest = store.get_latest_reading(p["site_id"])
        if latest:
            peer_states.append((latest["level_state"], int(latest.get("rain_tips") or 0)))

    if len(peer_states) >= 2 and all(st == "normal" and rain == 0 for st, rain in peer_states):
        return True
    return False
