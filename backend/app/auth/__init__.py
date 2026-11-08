"""Sign-in: users, password checks, sessions and lockout after repeated failures.

Passwords are stored only as argon2 hashes. Session cookies hold a random
token; the database keeps only its SHA-256 hash, so a copy of the database
cannot be used to sign in. Accounts are created from the command line
(python -m app.auth.users); there is no sign-up page.
"""

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.db.models import User, UserSession

COOKIE_NAME = "zora_session"
MIN_PASSWORD_LENGTH = 10
_hasher = PasswordHasher()
# Checked against when the username is unknown, so both cases take the same time.
_DUMMY_HASH = _hasher.hash("not-a-real-password")


@dataclass(frozen=True)
class SignedIn:
    id: str
    username: str
    display_name: str


class AuthError(Exception):
    pass


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"the password must have at least {MIN_PASSWORD_LENGTH} characters")
    return _hasher.hash(password)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_user(engine: Engine, username: str, display_name: str, password: str) -> None:
    username = username.strip().lower()
    if not username or not display_name.strip():
        raise AuthError("username and name are required")
    with Session(engine) as session, session.begin():
        if session.scalar(select(User).where(User.username == username)):
            raise AuthError(f"user {username} already exists")
        session.add(User(username=username, display_name=display_name.strip(), password_hash=hash_password(password)))


def authenticate(engine: Engine, username: str, password: str) -> SignedIn | None:
    """The user if the password is right and the account is active; otherwise None."""
    with Session(engine) as session, session.begin():
        user = session.scalar(select(User).where(User.username == username.strip().lower()))
        try:
            _hasher.verify(user.password_hash if user else _DUMMY_HASH, password)
        except (VerificationError, InvalidHashError):
            return None
        if user is None or not user.active:
            return None
        if _hasher.check_needs_rehash(user.password_hash):
            user.password_hash = _hasher.hash(password)
        user.last_login_at = _now()
        return SignedIn(str(user.id), user.username, user.display_name)


def start_session(engine: Engine, user: SignedIn, hours: int) -> str:
    """Returns the cookie token. Also clears expired sessions."""
    token = secrets.token_urlsafe(32)
    with Session(engine) as session, session.begin():
        session.execute(delete(UserSession).where(UserSession.expires_at < _now()))
        session.add(UserSession(user_id=user.id, token_hash=_token_hash(token), expires_at=_now() + timedelta(hours=hours)))
    return token


def session_user(engine: Engine, token: str | None) -> SignedIn | None:
    if not token:
        return None
    with Session(engine) as session:
        row = session.execute(
            select(User)
            .join(UserSession, UserSession.user_id == User.id)
            .where(UserSession.token_hash == _token_hash(token), UserSession.expires_at > _now(), User.active)
        ).scalar_one_or_none()
        return SignedIn(str(row.id), row.username, row.display_name) if row else None


def end_session(engine: Engine, token: str | None) -> None:
    if token:
        with Session(engine) as session, session.begin():
            session.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))


class LoginLimiter:
    """Locks a username (and, separately, a client address) after repeated failures."""

    def __init__(self, max_failures: int, lockout_seconds: float, clock=time.monotonic) -> None:
        self.max_failures = max_failures
        self.lockout_seconds = lockout_seconds
        self.clock = clock
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = self.clock() - self.lockout_seconds
        recent = [t for t in self._failures.get(key, []) if t > cutoff]
        self._failures[key] = recent
        return recent

    def locked(self, *keys: str) -> bool:
        with self._lock:
            return any(len(self._recent(k)) >= self.max_failures for k in keys)

    def failed(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._recent(key).append(self.clock())

    def succeeded(self, *keys: str) -> None:
        with self._lock:
            for key in keys:
                self._failures.pop(key, None)
