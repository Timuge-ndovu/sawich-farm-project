import uuid

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    Pagination, admin_only, current_user, customer_only, page_of, paginate, require_roles, worker_only,
)
from app.models import OrderStatus, Role, User
from app.schemas import (
    ApproveIn, AssignIn, OptionalReasonIn, OrderCreate, OrderOut, Page, ReasonIn,
)
from app.services import order_service as svc
from app.services.common import run_tx

router = APIRouter(tags=["Orders"])


def _ser(order) -> dict:
    return OrderOut.model_validate(order).model_dump(mode="json")


@router.post("/orders", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(data: OrderCreate, user: User = Depends(customer_only), db: Session = Depends(get_db),
                idempotency_key: str | None = Header(default=None, max_length=100)):
    return run_tx(db, lambda: svc.place_order(db, user, data.items, data.delivery_address, data.contact_phone, data.notes),
                  _ser, user_id=user.id, scope="place-order", key=idempotency_key)


@router.get("/orders/mine", response_model=Page[OrderOut])
def my_orders(status: OrderStatus | None = None, pg: Pagination = Depends(), user: User = Depends(customer_only),
              db: Session = Depends(get_db)):
    items, total = paginate(db, svc.orders_query(customer_id=user.id, status=status), pg)
    return page_of(items, total, pg, OrderOut)


@router.get("/worker/orders", response_model=Page[OrderOut])
def worker_orders(status: OrderStatus | None = None, pg: Pagination = Depends(), user: User = Depends(worker_only),
                  db: Session = Depends(get_db)):
    items, total = paginate(db, svc.orders_query(worker_id=user.id, status=status), pg)
    return page_of(items, total, pg, OrderOut)


@router.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.get_order_for_user(db, user, order_id)


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
def cancel(order_id: uuid.UUID, data: OptionalReasonIn | None = None,
           user: User = Depends(require_roles(Role.CUSTOMER, Role.ADMIN)), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.cancel_order(db, user, order_id, data.reason if data else None), _ser)


@router.post("/orders/{order_id}/approve", response_model=OrderOut)
def approve(order_id: uuid.UUID, data: ApproveIn | None = None, admin: User = Depends(admin_only),
            db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None, max_length=100)):
    data = data or ApproveIn()
    return run_tx(db, lambda: svc.approve_order(db, admin, order_id, data.worker_id, data.version), _ser,
                  user_id=admin.id, scope=f"approve:{order_id}", key=idempotency_key)


@router.post("/orders/{order_id}/reject", response_model=OrderOut)
def reject(order_id: uuid.UUID, data: ReasonIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.reject_order(db, admin, order_id, data.reason), _ser)


@router.post("/orders/{order_id}/assign", response_model=OrderOut)
def assign(order_id: uuid.UUID, data: AssignIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.assign_worker(db, admin, order_id, data.worker_id), _ser)


@router.post("/orders/{order_id}/start-delivery", response_model=OrderOut)
def start_delivery(order_id: uuid.UUID, user: User = Depends(require_roles(Role.WORKER, Role.ADMIN)),
                   db: Session = Depends(get_db)):
    return run_tx(db, lambda: svc.start_delivery(db, user, order_id), _ser)


@router.post("/orders/{order_id}/deliver", response_model=OrderOut)
def deliver(order_id: uuid.UUID, user: User = Depends(require_roles(Role.WORKER, Role.ADMIN)),
            db: Session = Depends(get_db), idempotency_key: str | None = Header(default=None, max_length=100)):
    return run_tx(db, lambda: svc.deliver_order(db, user, order_id), _ser,
                  user_id=user.id, scope=f"deliver:{order_id}", key=idempotency_key)
