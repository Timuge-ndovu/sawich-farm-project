import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import Pagination, admin_only, page_of, paginate
from app.core.errors import AppError, conflict, not_found
from app.core.security import hash_password, validate_password_strength
from app.models import Notification, Order, OrderStatus, Role, StockLog, LogType, User, utcnow
from app.schemas import (
    AdminUserCreate, AdminUserUpdate, OrderOut, Page, StockLogOut, UserOut,
)
from app.services import auth_service, order_service
from app.services.common import audit
from app.services.inventory_service import low_stock_products
from app.schemas import ProductAdmin

router = APIRouter(prefix="/admin", tags=["Admin"])


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(data: AdminUserCreate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    if db.execute(select(User.id).where(User.email == data.email)).first():
        raise conflict("EMAIL_TAKEN", "An account with this email already exists")
    validate_password_strength(data.password)
    user = User(full_name=data.full_name.strip(), email=data.email, phone=data.phone, role=data.role,
                password_hash=hash_password(data.password), consent_at=utcnow())
    db.add(user)
    db.flush()
    audit(db, admin.id, "USER_CREATED", "user", user.id, None, {"role": data.role.value})
    db.commit()
    return user


@router.get("/users", response_model=Page[UserOut])
def list_users(role: Role | None = None, q: str | None = None, active: bool | None = None,
               pg: Pagination = Depends(), admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(User).order_by(User.created_at.desc())
    if role:
        query = query.where(User.role == role)
    if active is not None:
        query = query.where(User.is_active.is_(active))
    if q:
        like = f"%{q.lower()}%"
        query = query.where(func.lower(User.full_name).like(like) | User.email.like(like))
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, UserOut)


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, data: AdminUserUpdate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise not_found("User")
    old = {"role": user.role.value, "is_active": user.is_active}
    if user.id == admin.id and (data.is_active is False or (data.role and data.role != Role.ADMIN)):
        raise AppError(409, "SELF_LOCKOUT", "You cannot deactivate or demote your own account")
    if data.full_name is not None:
        user.full_name = data.full_name
    if data.phone is not None:
        user.phone = data.phone
    if data.role is not None:
        user.role = data.role
    if data.is_active is not None:
        user.is_active = data.is_active
        if data.is_active is False:
            auth_service.revoke_all(db, user.id)
    if data.new_password:
        validate_password_strength(data.new_password)
        user.password_hash = hash_password(data.new_password)
        auth_service.revoke_all(db, user.id)
    user.updated_at = utcnow()
    audit(db, admin.id, "USER_UPDATED", "user", user.id, old, {"role": user.role.value, "is_active": user.is_active})
    db.commit()
    return user


@router.get("/orders", response_model=Page[OrderOut])
def all_orders(status: OrderStatus | None = None, pg: Pagination = Depends(), admin: User = Depends(admin_only),
               db: Session = Depends(get_db)):
    items, total = paginate(db, order_service.orders_query(status=status), pg)
    return page_of(items, total, pg, OrderOut)


@router.get("/dashboard")
def dashboard(admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    pending_q = order_service.orders_query(status=OrderStatus.PENDING_APPROVAL).limit(10)
    pending = db.execute(pending_q).unique().scalars().all()
    pending_count = db.execute(select(func.count(Order.id)).where(Order.status == OrderStatus.PENDING_APPROVAL)).scalar_one()
    in_delivery = db.execute(order_service.orders_query(status=OrderStatus.IN_DELIVERY).limit(10)).unique().scalars().all()
    in_delivery_count = db.execute(select(func.count(Order.id)).where(Order.status == OrderStatus.IN_DELIVERY)).scalar_one()
    intake = db.execute(select(StockLog).where(StockLog.log_type == LogType.INTAKE)
                        .order_by(StockLog.created_at.desc(), StockLog.id.desc()).limit(10)).unique().scalars().all()
    unread = db.execute(select(func.count(Notification.id)).where(Notification.user_id == admin.id,
                                                                  Notification.is_read.is_(False))).scalar_one()
    return {
        "pending_orders": {"count": pending_count, "items": [OrderOut.model_validate(o).model_dump(mode="json") for o in pending]},
        "orders_in_delivery": {"count": in_delivery_count, "items": [OrderOut.model_validate(o).model_dump(mode="json") for o in in_delivery]},
        "low_stock": [ProductAdmin.model_validate(p).model_dump(mode="json") for p in low_stock_products(db)],
        "latest_intake": [StockLogOut.model_validate(l).model_dump(mode="json") for l in intake],
        "unread_notifications": unread,
        "generated_at": utcnow().isoformat(),
    }
