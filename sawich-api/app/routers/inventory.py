import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import Pagination, admin_only, page_of, paginate, staff
from app.models import LogType, Product, User
from app.schemas import AdjustmentIn, IntakeIn, Page, ProductAdmin, StockLogOut
from app.services import inventory_service as inv
from app.services.common import run_tx

router = APIRouter(prefix="/inventory", tags=["Inventory"])


def _log(log) -> dict:
    return StockLogOut.model_validate(log).model_dump(mode="json")


@router.post("/intake", response_model=StockLogOut, status_code=status.HTTP_201_CREATED)
def intake(data: IntakeIn, user: User = Depends(staff), db: Session = Depends(get_db),
           idempotency_key: str | None = Header(default=None, max_length=100)):
    return run_tx(db, lambda: inv.record_intake(db, user, data.product_id, data.quantity, data.note), _log,
                  user_id=user.id, scope="intake", key=idempotency_key)


@router.post("/adjustments", response_model=StockLogOut, status_code=status.HTTP_201_CREATED)
def adjustment(data: AdjustmentIn, admin: User = Depends(admin_only), db: Session = Depends(get_db),
               idempotency_key: str | None = Header(default=None, max_length=100)):
    return run_tx(db, lambda: inv.adjust_stock(db, admin, data.product_id, data.quantity_change, data.reason), _log,
                  user_id=admin.id, scope="adjustment", key=idempotency_key)


@router.get("/logs", response_model=Page[StockLogOut])
def logs(product_id: uuid.UUID | None = None, log_type: LogType | None = None, user_id: uuid.UUID | None = None,
         date_from: datetime | None = None, date_to: datetime | None = None, pg: Pagination = Depends(),
         user: User = Depends(staff), db: Session = Depends(get_db)):
    items, total = paginate(db, inv.query_logs(user, product_id, log_type, user_id, date_from, date_to), pg)
    return page_of(items, total, pg, StockLogOut)


@router.get("/summary")
def summary(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    products = db.execute(select(Product).order_by(Product.name)).scalars().all()
    rows = []
    for p in products:
        row = ProductAdmin.model_validate(p).model_dump(mode="json")
        row["low_stock"] = p.is_active and p.available_quantity <= p.reorder_level
        rows.append(row)
    return {"items": rows, "low_stock_count": sum(1 for r in rows if r["low_stock"])}
