import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict, not_found
from app.models import (
    ApplicationStatus, Order, OrderItem, OrderSource, OrderStatus, OrderStatusHistory, Product, Tender,
    TenderApplication, TenderStatus, User, as_utc, utcnow,
)
from app.services.common import audit, next_number, notify
from app.services.order_service import approve_and_assign


def _validate_dates(opening: datetime, closing: datetime) -> None:
    if as_utc(closing) <= as_utc(opening):
        raise AppError(422, "INVALID_DATES", "The closing date must be after the opening date")


def create_tender(db: Session, admin: User, data, publish: bool) -> Tender:
    _validate_dates(data.opening_date, data.closing_date)
    product = db.get(Product, data.product_id)
    if product is None or not product.is_active:
        raise AppError(422, "PRODUCT_UNAVAILABLE", "The selected product does not exist or is not active")
    number = next_number(db, f"tender-{utcnow().year}")
    tender = Tender(reference_no=f"TND-{utcnow().year}-{number:04d}", created_by=admin.id,
                    status=TenderStatus.OPEN if publish else TenderStatus.DRAFT,
                    **data.model_dump(exclude={"publish"}))
    db.add(tender)
    db.flush()
    db.refresh(tender)
    audit(db, admin.id, "TENDER_CREATED", "tender", tender.id, None, {"status": tender.status.value})
    return tender


def update_tender(db: Session, admin: User, tender_id: uuid.UUID, data, publish: bool) -> Tender:
    tender = _lock_tender(db, tender_id)
    if tender.status not in (TenderStatus.DRAFT, TenderStatus.OPEN):
        raise conflict("TENDER_LOCKED", f"A {tender.status.value.lower()} tender can no longer be edited")
    _validate_dates(data.opening_date, data.closing_date)
    for field, value in data.model_dump(exclude={"publish"}).items():
        setattr(tender, field, value)
    if publish and tender.status == TenderStatus.DRAFT:
        tender.status = TenderStatus.OPEN
    tender.updated_at = utcnow()
    db.flush()
    db.refresh(tender)
    return tender


def _lock_tender(db: Session, tender_id: uuid.UUID) -> Tender:
    tender = db.execute(select(Tender).where(Tender.id == tender_id).with_for_update(of=Tender)).scalar_one_or_none()
    if tender is None:
        raise not_found("Tender")
    db.refresh(tender)
    return tender


def close_tender(db: Session, admin: User, tender_id: uuid.UUID) -> Tender:
    tender = _lock_tender(db, tender_id)
    if tender.status != TenderStatus.OPEN:
        raise conflict("INVALID_TRANSITION", "Only an open tender can be closed")
    tender.status = TenderStatus.CLOSED
    tender.updated_at = utcnow()
    audit(db, admin.id, "TENDER_CLOSED", "tender", tender.id)
    db.flush()
    return tender


def close_expired(db: Session) -> int:
    """Scheduled job: OPEN tenders whose closing date has passed become CLOSED."""
    res = db.execute(update(Tender).where(Tender.status == TenderStatus.OPEN, Tender.closing_date <= utcnow())
                     .values(status=TenderStatus.CLOSED, updated_at=utcnow()))
    return res.rowcount or 0


def apply(db: Session, customer: User, tender_id: uuid.UUID, data) -> TenderApplication:
    tender = db.get(Tender, tender_id)
    if tender is None:
        raise not_found("Tender")
    now = utcnow()
    if tender.status != TenderStatus.OPEN or as_utc(tender.closing_date) <= now or as_utc(tender.opening_date) > now:
        raise conflict("TENDER_NOT_OPEN", "This tender is not open for applications")
    application = TenderApplication(tender_id=tender.id, customer_id=customer.id, **data.model_dump())
    db.add(application)
    try:
        db.flush()
    except IntegrityError:
        raise conflict("ALREADY_APPLIED", "You have already applied to this tender")
    db.refresh(application)
    return application


def approve_application(db: Session, admin: User, application_id: uuid.UUID, worker_id: uuid.UUID | None):
    app_ = db.execute(select(TenderApplication).where(TenderApplication.id == application_id)
                      .with_for_update(of=TenderApplication)).scalar_one_or_none()
    if app_ is None:
        raise not_found("Tender application")
    tender = _lock_tender(db, app_.tender_id)
    db.refresh(app_)
    if app_.status != ApplicationStatus.SUBMITTED:
        raise conflict("INVALID_TRANSITION", f"Only a submitted application can be approved (current: {app_.status.value})")
    if tender.status not in (TenderStatus.OPEN, TenderStatus.CLOSED):
        raise conflict("TENDER_NOT_AWARDABLE", f"A {tender.status.value.lower()} tender cannot be awarded")

    customer = db.get(User, app_.customer_id)
    number = next_number(db, f"order-{utcnow().year}")
    line_total = (app_.quantity_offered * app_.quoted_unit_price).quantize(Decimal("0.01"))
    order = Order(order_number=f"SF-{utcnow().year}-{number:06d}", customer_id=customer.id,
                  status=OrderStatus.PENDING_APPROVAL, source=OrderSource.TENDER, tender_application_id=app_.id,
                  delivery_address=tender.delivery_location, contact_phone=customer.phone,
                  notes=f"Awarded from tender {tender.reference_no}: {tender.title}", total_amount=line_total)
    order.items.append(OrderItem(product_id=tender.product_id, quantity=app_.quantity_offered,
                                 unit_price=app_.quoted_unit_price, line_total=line_total))
    db.add(order)
    db.flush()
    db.add(OrderStatusHistory(order_id=order.id, from_status=None, to_status=OrderStatus.PENDING_APPROVAL,
                              changed_by=admin.id, reason=f"Created from tender {tender.reference_no}"))
    # same stock check, reservation and worker assignment as online orders; blocks with INSUFFICIENT_STOCK
    approve_and_assign(db, order, admin, worker_id)

    now = utcnow()
    app_.status = ApplicationStatus.APPROVED
    app_.reviewed_by, app_.reviewed_at = admin.id, now
    tender.status = TenderStatus.AWARDED
    tender.updated_at = now
    others = db.execute(select(TenderApplication).where(TenderApplication.tender_id == tender.id,
                                                        TenderApplication.id != app_.id,
                                                        TenderApplication.status == ApplicationStatus.SUBMITTED)).scalars().all()
    for other in others:
        other.status = ApplicationStatus.REJECTED
        other.reviewed_by, other.reviewed_at = admin.id, now
        other.rejection_reason = "Another application was awarded this tender"
        notify(db, other.customer_id, "TENDER_REJECTED",
               f"Your application for tender {tender.reference_no} was not successful.", {"tender_id": str(tender.id)})
    notify(db, customer.id, "TENDER_APPROVED", f"Your application for tender {tender.reference_no} was approved. Order {order.order_number} was created.",
           {"tender_id": str(tender.id), "order_id": str(order.id)})
    audit(db, admin.id, "TENDER_AWARDED", "tender", tender.id, {"status": "OPEN"}, {"status": "AWARDED", "application_id": str(app_.id), "order_id": str(order.id)})
    db.flush()
    db.refresh(order)
    db.refresh(app_)
    return app_, order


def reject_application(db: Session, admin: User, application_id: uuid.UUID, reason: str) -> TenderApplication:
    app_ = db.execute(select(TenderApplication).where(TenderApplication.id == application_id)
                      .with_for_update(of=TenderApplication)).scalar_one_or_none()
    if app_ is None:
        raise not_found("Tender application")
    if app_.status != ApplicationStatus.SUBMITTED:
        raise conflict("INVALID_TRANSITION", f"Only a submitted application can be rejected (current: {app_.status.value})")
    app_.status = ApplicationStatus.REJECTED
    app_.rejection_reason = reason
    app_.reviewed_by, app_.reviewed_at = admin.id, utcnow()
    notify(db, app_.customer_id, "TENDER_REJECTED", f"Your application for tender {app_.tender.reference_no} was rejected. Reason: {reason}",
           {"tender_id": str(app_.tender_id), "reason": reason})
    audit(db, admin.id, "TENDER_APPLICATION_REJECTED", "tender_application", app_.id, None, {"reason": reason})
    db.flush()
    return app_
