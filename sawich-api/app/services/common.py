"""Helpers shared by the service layer. Services never commit; run_tx owns the transaction."""
import logging
import uuid
from collections.abc import Callable, Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.context import request_ip
from app.core.errors import AppError
from app.models import AuditLog, Counter, IdempotencyKey, Notification, Product, Role, User, utcnow

logger = logging.getLogger("sawich.service")

DEADLOCK_SQLSTATES = {"40P01", "40001"}  # deadlock_detected, serialization_failure
MAX_ATTEMPTS = 3


def notify(db: Session, user_id: uuid.UUID, type_: str, message: str, payload: dict | None = None) -> None:
    db.add(Notification(user_id=user_id, type=type_, message=message[:500], payload=payload))


def notify_admins(db: Session, type_: str, message: str, payload: dict | None = None) -> None:
    admin_ids = db.execute(select(User.id).where(User.role == Role.ADMIN, User.is_active.is_(True))).scalars().all()
    for admin_id in admin_ids:
        notify(db, admin_id, type_, message, payload)


def audit(db: Session, actor_id: uuid.UUID | None, action: str, entity_type: str, entity_id: Any,
          old: dict | None = None, new: dict | None = None) -> None:
    db.add(AuditLog(actor_id=actor_id, action=action, entity_type=entity_type, entity_id=str(entity_id),
                    old_value=old, new_value=new, ip_address=request_ip.get()))


def lock_products(db: Session, product_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Product]:
    """SELECT ... FOR UPDATE in ascending id order, so concurrent multi-product requests cannot deadlock."""
    ids = sorted(set(product_ids), key=lambda x: x.int)
    rows = db.execute(
        select(Product).where(Product.id.in_(ids)).order_by(Product.id).with_for_update()
    ).scalars().all()
    # make sure we see the freshly locked values, not stale identity-map copies
    for r in rows:
        db.refresh(r)
    return {r.id: r for r in rows}


def next_number(db: Session, name: str) -> int:
    q = select(Counter).where(Counter.name == name).with_for_update()
    row = db.execute(q).scalar_one_or_none()
    if row is None:
        try:
            with db.begin_nested():
                db.add(Counter(name=name, value=0))
                db.flush()
        except IntegrityError:
            pass  # another request created it first
        row = db.execute(q).scalar_one()
    row.value += 1
    db.flush()
    return row.value


def _is_deadlock(exc: OperationalError) -> bool:
    return getattr(exc.orig, "sqlstate", None) in DEADLOCK_SQLSTATES


def run_tx(db: Session, fn: Callable[[], Any], serialize: Callable[[Any], Any], *,
           user_id: uuid.UUID | None = None, scope: str | None = None, key: str | None = None):
    """Run fn inside one transaction and commit.

    * Deadlocks are retried (up to 3 attempts).
    * With an Idempotency-Key the first response is stored in the same transaction and
      replayed for repeats, so a double tap or network retry never applies a change twice.
    """
    use_key = bool(key and user_id and scope)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            if use_key:
                existing = db.execute(select(IdempotencyKey).where(
                    IdempotencyKey.user_id == user_id, IdempotencyKey.scope == scope, IdempotencyKey.key == key
                )).scalar_one_or_none()
                if existing:
                    return existing.response
            result = fn()
            payload = serialize(result)
            if use_key:
                db.add(IdempotencyKey(user_id=user_id, scope=scope, key=key, response=payload))
            db.commit()
            return payload
        except AppError:
            db.rollback()
            raise
        except OperationalError as exc:
            db.rollback()
            if _is_deadlock(exc) and attempt < MAX_ATTEMPTS:
                logger.warning("deadlock detected, retrying (attempt %s)", attempt)
                continue
            raise
        except IntegrityError:
            db.rollback()
            if use_key:  # lost a race on the same idempotency key: the other request already did the work
                existing = db.execute(select(IdempotencyKey).where(
                    IdempotencyKey.user_id == user_id, IdempotencyKey.scope == scope, IdempotencyKey.key == key
                )).scalar_one_or_none()
                if existing:
                    return existing.response
            raise
        except Exception:
            db.rollback()
            raise


def touch(obj) -> None:
    obj.updated_at = utcnow()
