import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict, not_found
from app.models import LogType, Product, Role, StockLog, User, utcnow
from app.services.common import audit, lock_products, notify_admins


def _fmt(q: Decimal) -> str:
    text = f"{q:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def record_intake(db: Session, user: User, product_id: uuid.UUID, quantity: Decimal, note: str | None) -> StockLog:
    if user.role not in (Role.WORKER, Role.ADMIN):
        raise AppError(403, "FORBIDDEN", "Only workers and admins can record intake")
    locked = lock_products(db, [product_id])
    product = locked.get(product_id)
    if product is None:
        raise not_found("Product")
    if not product.is_active:
        raise conflict("PRODUCT_INACTIVE", "This product is not active")

    previous = product.stock_quantity
    new = previous + quantity
    product.stock_quantity = new
    product.updated_at = utcnow()
    log = StockLog(product_id=product.id, log_type=LogType.INTAKE, quantity_change=quantity,
                   previous_stock=previous, new_stock=new, recorded_by=user.id, note=note)
    db.add(log)
    db.flush()
    unit = product.unit.value.lower()
    notify_admins(
        db, "STOCK_INTAKE",
        f"{product.name}: +{_fmt(quantity)} {unit} added. Previous: {_fmt(previous)} {unit}. "
        f"New total: {_fmt(new)} {unit}. Recorded by {user.full_name}.",
        {"product": product.name, "added": str(quantity), "previous_stock": str(previous), "new_stock": str(new),
         "log_id": log.id},
    )
    db.refresh(log)
    return log


def adjust_stock(db: Session, user: User, product_id: uuid.UUID, change: Decimal, reason: str) -> StockLog:
    locked = lock_products(db, [product_id])
    product = locked.get(product_id)
    if product is None:
        raise not_found("Product")
    previous = product.stock_quantity
    new = previous + change
    if new < 0:
        raise conflict("INSUFFICIENT_STOCK", "An adjustment cannot take stock below zero",
                       {"stock": str(previous), "change": str(change)})
    if new < product.reserved_quantity:
        raise conflict("RESERVED_STOCK", "An adjustment cannot take stock below the quantity reserved for approved orders",
                       {"stock": str(previous), "reserved": str(product.reserved_quantity)})
    product.stock_quantity = new
    product.updated_at = utcnow()
    log = StockLog(product_id=product.id, log_type=LogType.ADJUSTMENT, quantity_change=change,
                   previous_stock=previous, new_stock=new, recorded_by=user.id, note=reason)
    db.add(log)
    db.flush()
    audit(db, user.id, "STOCK_ADJUSTMENT", "product", product.id,
          {"stock_quantity": str(previous)}, {"stock_quantity": str(new), "reason": reason})
    notify_admins(db, "STOCK_ADJUSTMENT", f"{product.name}: stock adjusted by {change:+f} ({reason}). New total: {new:f}.",
                  {"product": product.name, "change": str(change), "new_stock": str(new)})
    db.refresh(log)
    return log


def query_logs(user: User, product_id=None, log_type=None, user_id=None, date_from: datetime | None = None,
               date_to: datetime | None = None):
    q = select(StockLog)
    if user.role == Role.WORKER:  # workers only ever see their own entries
        q = q.where(StockLog.recorded_by == user.id)
    elif user_id:
        q = q.where(StockLog.recorded_by == user_id)
    if product_id:
        q = q.where(StockLog.product_id == product_id)
    if log_type:
        q = q.where(StockLog.log_type == log_type)
    if date_from:
        q = q.where(StockLog.created_at >= date_from)
    if date_to:
        q = q.where(StockLog.created_at <= date_to)
    return q.order_by(StockLog.created_at.desc(), StockLog.id.desc())


def low_stock_products(db: Session) -> list[Product]:
    avail = Product.stock_quantity - Product.reserved_quantity
    return list(db.execute(select(Product).where(Product.is_active.is_(True), avail <= Product.reorder_level)
                           .order_by(Product.name)).scalars())


def reconcile_ledger(db: Session) -> list[dict]:
    """Invariant: current stock = sum(quantity_change) for every product. Returns mismatches."""
    sums = dict(db.execute(select(StockLog.product_id, func.coalesce(func.sum(StockLog.quantity_change), 0))
                           .group_by(StockLog.product_id)).all())
    mismatches = []
    for p in db.execute(select(Product)).scalars():
        ledger = Decimal(str(sums.get(p.id, 0)))
        if ledger != p.stock_quantity:
            mismatches.append({"product_id": str(p.id), "product": p.name, "stock_quantity": str(p.stock_quantity),
                               "ledger_total": str(ledger)})
    if mismatches:
        notify_admins(db, "LEDGER_MISMATCH", f"Stock reconciliation found {len(mismatches)} mismatched product(s).",
                      {"mismatches": mismatches})
    return mismatches
