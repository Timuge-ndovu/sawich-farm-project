import logging
import uuid
from datetime import timedelta

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError, conflict
from app.core.ratelimit import limiter, lockout
from app.core.security import (
    create_access_token, create_reset_token, decode_token, hash_password, hash_token, new_refresh_token,
    password_fingerprint, validate_password_strength, verify_password,
)
from app.models import RefreshToken, Role, User, as_utc, utcnow
from app.schemas import TokenOut, UserOut
from app.services.common import audit

logger = logging.getLogger("sawich.auth")
GENERIC_LOGIN_ERROR = AppError(401, "INVALID_CREDENTIALS", "Incorrect email or password")


def _ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def issue_tokens(db: Session, user: User) -> TokenOut:
    raw, hashed = new_refresh_token()
    db.add(RefreshToken(user_id=user.id, token_hash=hashed, expires_at=utcnow() + timedelta(days=settings.refresh_token_days)))
    return TokenOut(access_token=create_access_token(str(user.id), user.role.value), refresh_token=raw,
                    expires_in=settings.access_token_minutes * 60, user=UserOut.model_validate(user))


def register(db: Session, data, request: Request) -> TokenOut:
    ip = _ip(request)
    limiter.check(f"register:ip:{ip}", 60, 3600)       # loose: shared mobile NAT
    limiter.check(f"register:acct:{data.email}", 5, 3600)
    if not data.consent:
        raise AppError(422, "CONSENT_REQUIRED", "You must agree to how your personal data is used to register")
    validate_password_strength(data.password)
    if db.execute(select(User.id).where(User.email == data.email)).first():
        raise conflict("EMAIL_TAKEN", "An account with this email already exists")
    user = User(full_name=data.full_name.strip(), email=data.email, phone=data.phone, role=Role.CUSTOMER,
                password_hash=hash_password(data.password), organization_name=data.organization_name,
                address=data.address, consent_at=utcnow())
    db.add(user)
    db.flush()
    audit(db, user.id, "USER_REGISTERED", "user", user.id)
    tokens = issue_tokens(db, user)
    db.commit()
    return tokens


def login(db: Session, email: str, password: str, request: Request) -> TokenOut:
    ip = _ip(request)
    email = email.lower()
    limiter.check(f"login:ip:{ip}", 300, 600)          # loose per-IP cap
    limiter.check(f"login:acct:{email}", 10, 600)      # tight per-account cap
    if lockout.is_locked(email):
        raise AppError(429, "ACCOUNT_LOCKED", "Too many failed attempts. Please try again in a few minutes.")
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        lockout.failure(email)
        audit(db, user.id if user else None, "LOGIN_FAILED", "user", email)
        db.commit()
        raise GENERIC_LOGIN_ERROR  # same message for unknown account, bad password and inactive account
    lockout.success(email)
    user.last_login_at = utcnow()
    audit(db, user.id, "LOGIN", "user", user.id)
    tokens = issue_tokens(db, user)
    db.commit()
    return tokens


def refresh(db: Session, raw_token: str) -> TokenOut:
    record = db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token))
                        .with_for_update()).scalar_one_or_none()
    if record is None:
        raise AppError(401, "INVALID_TOKEN", "Your session has expired. Please log in again.")
    if record.revoked_at is not None:
        # a rotated token was used again: assume theft and revoke the whole family
        db.execute(update(RefreshToken).where(RefreshToken.user_id == record.user_id, RefreshToken.revoked_at.is_(None))
                   .values(revoked_at=utcnow()))
        db.commit()
        raise AppError(401, "INVALID_TOKEN", "Your session has expired. Please log in again.")
    if as_utc(record.expires_at) <= utcnow():
        raise AppError(401, "INVALID_TOKEN", "Your session has expired. Please log in again.")
    user = db.get(User, record.user_id)
    if user is None or not user.is_active:
        raise AppError(401, "INVALID_TOKEN", "Your account is not active")
    record.revoked_at = utcnow()
    tokens = issue_tokens(db, user)
    db.commit()
    return tokens


def logout(db: Session, raw_token: str) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.token_hash == hash_token(raw_token),
                                          RefreshToken.revoked_at.is_(None)).values(revoked_at=utcnow()))
    db.commit()


def revoke_all(db: Session, user_id: uuid.UUID) -> None:
    db.execute(update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
               .values(revoked_at=utcnow()))


def forgot_password(db: Session, email: str, request: Request) -> None:
    limiter.check(f"forgot:acct:{email.lower()}", 3, 3600)
    user = db.execute(select(User).where(User.email == email.lower(), User.is_active.is_(True))).scalar_one_or_none()
    if user:
        token = create_reset_token(str(user.id), user.password_hash)
        # TODO: send by email/SMS. Logged in development only; never log tokens in production.
        if settings.environment != "production":
            logger.info("Password reset token for %s: %s", user.email, token)
        audit(db, user.id, "PASSWORD_RESET_REQUESTED", "user", user.id)
        db.commit()
    # always the same outcome, so the endpoint cannot be used to discover accounts


def reset_password(db: Session, token: str, new_password: str) -> None:
    payload = decode_token(token, "reset")
    user = db.get(User, uuid.UUID(payload["sub"]))
    if user is None or not user.is_active or payload.get("fp") != password_fingerprint(user.password_hash):
        raise AppError(401, "INVALID_TOKEN", "This reset link is invalid or has already been used")
    validate_password_strength(new_password)
    user.password_hash = hash_password(new_password)
    revoke_all(db, user.id)
    audit(db, user.id, "PASSWORD_RESET", "user", user.id)
    db.commit()
