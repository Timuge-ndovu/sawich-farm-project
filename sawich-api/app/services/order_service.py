import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, conflict, forbidden, not_found
from app.models import (
    LogType, Order, OrderItem, OrderSource, OrderStatus, OrderStatusHistory, Product, Role, StockLog, User, utcnow,
)
from app.services.common import audit, lock_products, next_number, notify, notify_admins
from app.services.inventory_service import _fmt

S = OrderStatus
ALLOWED_TRANSITIONS = {
    (S.PENDING_APPROVAL, S.APPROVED), (S.PENDING_APPROVAL, S.REJECTED), (S.PENDING_APPROVAL, S.CANCELLED),
    (S.APPROVED, S.IN_DELIVERY), (S.APPROVED, S.DELIVERED), (S.APPROVED, S.CANCELLED),
    (S.IN_DELIVERY, S.DELIVERED), (S.IN_DELIVERY, S.CANCELLED),
}
OPEN_WORKER_STATUSES = (S.APPROVED, S.IN_DELIVERY)


# ---------------------------------------------------------------- helpers
def transition(db: Session, order: Order, to: OrderStatus, actor: User, reason: str | None = None,
               expected_version: int | None = None) -> None:
    if expected_version is not None and expected_version != order.version:
        raise conflict("STALE_VERSION", "This order was changed by someone else. Reload and try again.",
                       {"current_version": order.version})
    if (order.status, to) not in ALLOWED_TRANSITIONS:
        raise conflict("INVALID_TRANSITION", f"An order cannot move from {order.status.value} to {to.value}",
                       {"from": order.status.value, "to": to.value})
    db.add(OrderStatusHistory(order_id=order.id, from_status=order.status, to_status=to, changed_by=actor.id, reason=reason))
    order.status = to
    order.version += 1
    order.updated_at = utcnow()


def lock_order(db: Session, order_id: uuid.UUID) -> Order:
    order = db.execute(select(Order).where(Order.id == order_id).with_for_update(of=Order)).scalar_one_or_none()
    if order is None:
        raise not_found("Order")
    db.refresh(order)
    return order


def get_order_for_user(db: Session, user: User, order_id: uuid.UUID) -> Order:
    order = db.get(Order, order_id)
    if order is None:
        raise not_found("Order")
    if user.role == Role.ADMIN:
        return order
    if user.role == Role.CUSTOMER and order.customer_id == user.id:
        return order
    if user.role == Role.WORKER and order.assigned_worker_id == user.id:
        return order
    raise not_found("Order")  # do not reveal that it exists


def _shortfalls(items: list[tuple[uuid.UUID, Decimal]], products: dict[uuid.UUID, Product]) -> list[dict]:
    lines = []
    for pid, qty in items:
        p = products[pid]
        if p.available_quantity < qty:
            lines.append({"product_id": str(pid), "product": p.name, "requested": str(qty),
                          "available": str(p.available_quantity), "shortfall": str(qty - p.available_quantity)})
    return lines


def reserve_stock(db: Session, items: list[tuple[uuid.UUID, Decimal]]) -> dict[uuid.UUID, Product]:
    """Lock product rows (ordered), verify stock - reserved >= qty for every line, then reserve."""
    products = lock_products(db, [pid for pid, _ in items])
    for pid, _ in items:
        if pid not in products:
            raise not_found("Product")
    lines = _shortfalls(items, products)
    if lines:
        first = lines[0]
        raise conflict("INSUFFICIENT_STOCK",
                       f"Not enough stock for {first['product']}: only {_fmt(Decimal(first['available']))} available",
                       {"lines": lines})
    for pid, qty in items:
        products[pid].reserved_quantity += qty
        products[pid].updated_at = utcnow()
    return products


def release_reservation(db: Session, order: Order) -> None:
    products = lock_products(db, [i.product_id for i in order.items])
    for item in order.items:
        p = products[item.product_id]
        p.reserved_quantity = max(Decimal("0"), p.reserved_quantity - item.quantity)
        p.updated_at = utcnow()


def pick_worker(db: Session, worker_id: uuid.UUID | None) -> User:
    if worker_id:
        worker = db.get(User, worker_id)
        if worker is None or worker.role != Role.WORKER or not worker.is_active:
            raise AppError(422, "INVALID_WORKER", "The selected worker does not exist or is not active")
        return worker
    open_count = (select(func.count(Order.id)).where(Order.assigned_worker_id == User.id,
                                                      Order.status.in_(OPEN_WORKER_STATUSES)).scalar_subquery())
    worker = db.execute(select(User).where(User.role == Role.WORKER, User.is_active.is_(True))
                        .order_by(open_count, User.full_name).limit(1)).scalar_one_or_none()
    if worker is None:
        raise conflict("NO_WORKER_AVAILABLE", "There is no active worker to assign. Create a worker account first.")
    return worker


def approve_and_assign(db: Session, order: Order, admin: User, worker_id: uuid.UUID | None,
                       expected_version: int | None = None) -> Order:
    """Shared by online approval and tender award (same stock check, reservation and assignment)."""
    reserve_stock(db, [(i.product_id, i.quantity) for i in order.items])
    worker = pick_worker(db, worker_id)
    now = utcnow()
    order.approved_by = admin.id
    order.approved_at = now
    order.assigned_worker = worker  # keep the relationship in sync for serialisation
    order.assigned_worker_id = worker.id
    order.assigned_at = now
    if order.status == S.PENDING_APPROVAL:
        transition(db, order, S.APPROVED, admin, expected_version=expected_version)
    notify(db, worker.id, "DELIVERY_ASSIGNED", f"New delivery task: order {order.order_number}.",
           {"order_id": str(order.id), "order_number": order.order_number})
    notify(db, order.customer_id, "ORDER_APPROVED", f"Your order {order.order_number} has been approved.",
           {"order_id": str(order.id), "order_number": order.order_number})
    audit(db, admin.id, "ORDER_APPROVED", "order", order.id, {"status": "PENDING_APPROVAL"},
          {"status": "APPROVED", "worker_id": str(worker.id)})
    return order


# ---------------------------------------------------------------- customer
def place_order(db: Session, customer: User, items_in: list, delivery_address: str, contact_phone: str,
                notes: str | None) -> Order:
    merged: dict[uuid.UUID, Decimal] = {}
    for it in items_in:
        merged[it.product_id] = merged.get(it.product_id, Decimal("0")) + it.quantity
    products = {p.id: p for p in db.execute(select(Product).where(Product.id.in_(list(merged)))).scalars()}
    for pid in merged:
        p = products.get(pid)
        if p is None or not p.is_active:
            raise AppError(422, "PRODUCT_UNAVAILABLE", "One of the products is not available for ordering",
                           {"product_id": str(pid)})
    number = next_number(db, f"order-{utcnow().year}")
    order = Order(order_number=f"SF-{utcnow().year}-{number:06d}", customer_id=customer.id, status=S.PENDING_APPROVAL,
                  source=OrderSource.ONLINE, delivery_address=delivery_address, contact_phone=contact_phone,
                  notes=notes, total_amount=Decimal("0"))
    total = Decimal("0")
    for pid, qty in merged.items():
        p = products[pid]
        line = (qty * p.unit_price).quantize(Decimal("0.01"))
        total += line
        order.items.append(OrderItem(product_id=pid, quantity=qty, unit_price=p.unit_price, line_total=line))
    order.total_amount = total
    db.add(order)
    db.flush()
    db.add(OrderStatusHistory(order_id=order.id, from_status=None, to_status=S.PENDING_APPROVAL, changed_by=customer.id))
    notify_admins(db, "ORDER_PLACED", f"New order {order.order_number} from {customer.full_name} awaits approval.",
                  {"order_id": str(order.id), "order_number": order.order_number})
    db.flush()
    db.refresh(order)
    return order


def cancel_order(db: Session, user: User, order_id: uuid.UUID, reason: str | None) -> Order:
    order = lock_order(db, order_id)
    if user.role == Role.CUSTOMER:
        if order.customer_id != user.id:
            raise not_found("Order")
        if order.status != S.PENDING_APPROVAL:
            raise conflict("INVALID_TRANSITION", "You can only cancel an order that is still pending approval")
    elif user.role != Role.ADMIN:
        raise forbidden()
    had_reservation = order.status in OPEN_WORKER_STATUSES
    previous = order.status
    transition(db, order, S.CANCELLED, user, reason)
    if had_reservation:
        release_reservation(db, order)
        if order.assigned_worker_id:
            notify(db, order.assigned_worker_id, "ORDER_CANCELLED", f"Order {order.order_number} was cancelled.",
                   {"order_id": str(order.id)})
    if user.role == Role.ADMIN:
        notify(db, order.customer_id, "ORDER_CANCELLED", f"Your order {order.order_number} was cancelled." +
               (f" Reason: {reason}" if reason else ""), {"order_id": str(order.id)})
        audit(db, user.id, "ORDER_CANCELLED", "order", order.id, {"status": previous.value}, {"status": "CANCELLED", "reason": reason})
    return order


# ---------------------------------------------------------------- admin
def approve_order(db: Session, admin: User, order_id: uuid.UUID, worker_id: uuid.UUID | None,
                  version: int | None) -> Order:
    order = lock_order(db, order_id)
    if order.status != S.PENDING_APPROVAL:
        raise conflict("INVALID_TRANSITION", f"Only a pending order can be approved (current status: {order.status.value})")
    approve_and_assign(db, order, admin, worker_id, version)
    db.flush()
    return order


def reject_order(db: Session, admin: User, order_id: uuid.UUID, reason: str) -> Order:
    order = lock_order(db, order_id)
    transition(db, order, S.REJECTED, admin, reason)
    order.rejection_reason = reason
    notify(db, order.customer_id, "ORDER_REJECTED", f"Your order {order.order_number} was rejected. Reason: {reason}",
           {"order_id": str(order.id), "reason": reason})
    audit(db, admin.id, "ORDER_REJECTED", "order", order.id, {"status": "PENDING_APPROVAL"}, {"status": "REJECTED", "reason": reason})
    db.flush()
    return order


def assign_worker(db: Session, admin: User, order_id: uuid.UUID, worker_id: uuid.UUID) -> Order:
    order = lock_order(db, order_id)
    if order.status not in OPEN_WORKER_STATUSES:
        raise conflict("INVALID_TRANSITION", "A worker can only be (re)assigned while the order is approved or in delivery")
    worker = pick_worker(db, worker_id)
    old = order.assigned_worker_id
    order.assigned_worker = worker
    order.assigned_worker_id = worker.id
    order.assigned_at = utcnow()
    order.version += 1
    notify(db, worker.id, "DELIVERY_ASSIGNED", f"New delivery task: order {order.order_number}.", {"order_id": str(order.id)})
    if old and old != worker.id:
        notify(db, old, "DELIVERY_UNASSIGNED", f"Order {order.order_number} was reassigned to another worker.", {"order_id": str(order.id)})
    audit(db, admin.id, "ORDER_REASSIGNED", "order", order.id, {"worker_id": str(old)}, {"worker_id": str(worker.id)})
    db.flush()
    return order


# ---------------------------------------------------------------- worker
def _check_delivery_actor(order: Order, user: User) -> bool:
    """Returns True when this is an admin override of someone else's order."""
    if user.role == Role.ADMIN:
        return order.assigned_worker_id != user.id
    if user.role == Role.WORKER and order.assigned_worker_id == user.id:
        return False
    raise forbidden("This order is not assigned to you")


def start_delivery(db: Session, user: User, order_id: uuid.UUID) -> Order:
    order = lock_order(db, order_id)
    override = _check_delivery_actor(order, user)
    transition(db, order, S.IN_DELIVERY, user)
    notify(db, order.customer_id, "ORDER_IN_DELIVERY", f"Your order {order.order_number} is on its way.", {"order_id": str(order.id)})
    if override:
        audit(db, user.id, "ADMIN_OVERRIDE_START_DELIVERY", "order", order.id)
    db.flush()
    return order


def deliver_order(db: Session, user: User, order_id: uuid.UUID) -> Order:
    order = lock_order(db, order_id)
    override = _check_delivery_actor(order, user)
    if order.status not in OPEN_WORKER_STATUSES:  # a repeated call lands here: stock is never deducted twice
        raise conflict("INVALID_TRANSITION", f"Order {order.order_number} cannot be delivered from status {order.status.value}")

    products = lock_products(db, [i.product_id for i in order.items])
    remaining: list[str] = []
    low: list[Product] = []
    for item in sorted(order.items, key=lambda i: i.product_id.int):
        p = products[item.product_id]
        previous = p.stock_quantity
        new = previous - item.quantity
        if new < 0:
            raise conflict("STOCK_INCONSISTENCY", f"Stock for {p.name} is lower than the order quantity. Contact the administrator.",
                           {"product": p.name, "stock": str(previous), "quantity": str(item.quantity)})
        p.stock_quantity = new
        p.reserved_quantity = max(Decimal("0"), p.reserved_quantity - item.quantity)
        p.updated_at = utcnow()
        db.add(StockLog(product_id=p.id, log_type=LogType.DELIVERY_DEDUCTION, quantity_change=-item.quantity,
                        previous_stock=previous, new_stock=new, order_id=order.id, recorded_by=user.id))
        item.stock_before_delivery = previous
        item.stock_after_delivery = new
        unit = p.unit.value.lower()
        remaining.append(f"{p.name}: -{_fmt(item.quantity)} {unit}. Remaining stock: {_fmt(new)} {unit}.")
        if new <= p.reorder_level:
            low.append(p)

    transition(db, order, S.DELIVERED, user)
    order.delivered_by = user.id
    order.delivered_at = utcnow()
    notify(db, order.customer_id, "ORDER_DELIVERED", f"Your order {order.order_number} has been delivered.", {"order_id": str(order.id)})
    notify_admins(db, "ORDER_DELIVERED", f"Order {order.order_number} delivered. " + " ".join(remaining),
                  {"order_id": str(order.id), "order_number": order.order_number})
    for p in low:
        notify_admins(db, "LOW_STOCK", f"{p.name} is at or below its reorder level ({_fmt(p.stock_quantity)} {p.unit.value.lower()} left).",
                      {"product_id": str(p.id)})
    if override:
        audit(db, user.id, "ADMIN_OVERRIDE_DELIVER", "order", order.id)
    else:
        audit(db, user.id, "ORDER_DELIVERED", "order", order.id)
    db.flush()
    return order


# ---------------------------------------------------------------- queries
def orders_query(customer_id=None, worker_id=None, status: OrderStatus | None = None,
                 date_from: datetime | None = None, date_to: datetime | None = None):
    q = select(Order)
    if customer_id:
        q = q.where(Order.customer_id == customer_id)
    if worker_id:
        q = q.where(Order.assigned_worker_id == worker_id)
    if status:
        q = q.where(Order.status == status)
    if date_from:
        q = q.where(Order.created_at >= date_from)
    if date_to:
        q = q.where(Order.created_at <= date_to)
    return q.order_by(Order.created_at.desc())
