import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import settings
from app.core.errors import AppError

_ph = PasswordHasher()  # Argon2id by default
ALGORITHM = "HS256"

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "qwerty123", "qwertyuiop",
    "iloveyou", "admin123", "welcome1", "letmein123", "abc12345", "kenya2024", "kenya123",
}

_DUMMY_HASH = _ph.hash("not-a-real-password")


def validate_password_strength(password: str) -> None:
    if password.lower() in COMMON_PASSWORDS:
        raise AppError(422, "WEAK_PASSWORD", "That password is too common. Please choose another.")
    problems = []
    if len(password) < 8:
        problems.append("at least 8 characters")
    if not re.search(r"[A-Za-z]", password):
        problems.append("a letter")
    if not re.search(r"\d", password):
        problems.append("a number")
    if problems:
        raise AppError(422, "WEAK_PASSWORD", "Password must contain " + ", ".join(problems))


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Verifies against a dummy hash when the user does not exist, to keep timing similar."""
    try:
        ok = _ph.verify(password_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return bool(ok) and password_hash is not None


def create_access_token(user_id: str, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "type": "access",
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str) -> dict:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise AppError(401, "INVALID_TOKEN", "Your session is invalid or has expired")
    if payload.get("type") != expected_type:
        raise AppError(401, "INVALID_TOKEN", "Your session is invalid or has expired")
    return payload


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def password_fingerprint(password_hash: str) -> str:
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def create_reset_token(user_id: str, password_hash: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "type": "reset",
        "fp": password_fingerprint(password_hash),  # token dies once the password changes
        "exp": now + timedelta(minutes=settings.reset_token_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)
