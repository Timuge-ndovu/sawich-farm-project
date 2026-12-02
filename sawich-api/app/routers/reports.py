import csv
import io
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import admin_only
from app.models import (
    LogType, Order, OrderStatus, Product, Role, StockLog, Tender, TenderApplication, User,
)

router = APIRouter(prefix="/reports", tags=["Reports"])


def _respond(name: str, rows: list[dict], fmt: str):
    if fmt == "csv":
        buf = io.StringIO()
        columns = list(rows[0].keys()) if rows else ["no_data"]
        writer = csv.DictWriter(buf, fieldnames=columns)
        writer.writeheader()
        for r in rows:  # neutralise spreadsheet formula injection
            writer.writerow({k: ("'" + v if isinstance(v, str) and v[:1] in "=+-@" and v else v) for k, v in r.items()})
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    return {"items": rows, "count": len(rows)}


def _date_filters(col, date_from: datetime | None, date_to: datetime | None) -> list:
    out = []
    if date_from:
        out.append(col >= date_from)
    if date_to:
        out.append(col <= date_to)
    return out


@router.get("/stock")
def stock_report(format: Literal["json", "csv"] = "json", date_from: datetime | None = None, date_to: datetime | None = None,
                 admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    filters = _date_filters(StockLog.created_at, date_from, date_to)
    moves = {}
    q = select(StockLog.product_id, StockLog.log_type, func.sum(StockLog.quantity_change)).group_by(StockLog.product_id, StockLog.log_type)
    for f in filters:
        q = q.where(f)
    for pid, lt, total in db.execute(q).all():
        moves[(pid, lt)] = total
    rows = []
    for p in db.execute(select(Product).order_by(Product.name)).scalars():
        rows.append({
            "product": p.name, "category": p.category.value, "unit": p.unit.value,
            "stock_quantity": str(p.stock_quantity), "reserved_quantity": str(p.reserved_quantity),
            "available_quantity": str(p.available_quantity), "reorder_level": str(p.reorder_level),
            "low_stock": p.available_quantity <= p.reorder_level,
            "period_intake": str(moves.get((p.id, LogType.INTAKE), 0)),
            "period_delivered": str(-moves.get((p.id, LogType.DELIVERY_DEDUCTION), 0)),
            "period_adjustments": str(moves.get((p.id, LogType.ADJUSTMENT), 0)),
        })
    return _respond("stock-report", rows, format)


@router.get("/orders")
def orders_report(format: Literal["json", "csv"] = "json", status: OrderStatus | None = None,
                  date_from: datetime | None = None, date_to: datetime | None = None,
                  admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = select(Order).order_by(Order.created_at.desc())
    if status:
        q = q.where(Order.status == status)
    for f in _date_filters(Order.created_at, date_from, date_to):
        q = q.where(f)
    rows = [{
        "order_number": o.order_number, "source": o.source.value, "status": o.status.value, "customer": o.customer_name,
        "total_amount": str(o.total_amount), "items": "; ".join(f"{i.product_name} x {i.quantity:f}" for i in o.items),
        "assigned_worker": o.assigned_worker_name or "", "created_at": o.created_at.isoformat(),
        "delivered_at": o.delivered_at.isoformat() if o.delivered_at else "",
    } for o in db.execute(q).unique().scalars()]
    return _respond("orders-report", rows, format)


@router.get("/tenders")
def tenders_report(format: Literal["json", "csv"] = "json", date_from: datetime | None = None, date_to: datetime | None = None,
                   admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = select(Tender).order_by(Tender.created_at.desc())
    for f in _date_filters(Tender.created_at, date_from, date_to):
        q = q.where(f)
    counts = dict(db.execute(select(TenderApplication.tender_id, func.count()).group_by(TenderApplication.tender_id)).all())
    rows = [{
        "reference": t.reference_no, "title": t.title, "product": t.product_name, "quantity_required": str(t.quantity_required),
        "status": t.status.value, "opening_date": t.opening_date.isoformat(), "closing_date": t.closing_date.isoformat(),
        "applications": counts.get(t.id, 0),
    } for t in db.execute(q).unique().scalars()]
    return _respond("tenders-report", rows, format)


@router.get("/workers")
def workers_report(format: Literal["json", "csv"] = "json", date_from: datetime | None = None, date_to: datetime | None = None,
                   admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    intake_q = select(StockLog.recorded_by, func.count(), func.sum(StockLog.quantity_change)).where(StockLog.log_type == LogType.INTAKE).group_by(StockLog.recorded_by)
    for f in _date_filters(StockLog.created_at, date_from, date_to):
        intake_q = intake_q.where(f)
    intake = {uid: (n, total) for uid, n, total in db.execute(intake_q).all()}
    deliv_q = select(Order.delivered_by, func.count()).where(Order.status == OrderStatus.DELIVERED).group_by(Order.delivered_by)
    for f in _date_filters(Order.delivered_at, date_from, date_to):
        deliv_q = deliv_q.where(f)
    delivered = dict(db.execute(deliv_q).all())
    open_ = dict(db.execute(select(Order.assigned_worker_id, func.count()).where(
        Order.status.in_([OrderStatus.APPROVED, OrderStatus.IN_DELIVERY])).group_by(Order.assigned_worker_id)).all())
    rows = []
    for w in db.execute(select(User).where(User.role == Role.WORKER).order_by(User.full_name)).scalars():
        n, total = intake.get(w.id, (0, 0))
        rows.append({"worker": w.full_name, "active": w.is_active, "intake_entries": n, "intake_total_quantity": str(total or 0),
                     "orders_delivered": delivered.get(w.id, 0), "open_assigned_orders": open_.get(w.id, 0)})
    return _respond("workers-report", rows, format)
