import enum
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = sa.JSON().with_variant(JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; PostgreSQL returns aware ones. Normalise to aware UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


# ---------- enums (name == value so DB labels match the specification) ----------
class Role(str, enum.Enum):
    CUSTOMER = "CUSTOMER"
    WORKER = "WORKER"
    ADMIN = "ADMIN"


class Category(str, enum.Enum):
    VEGETABLE = "VEGETABLE"
    FRUIT = "FRUIT"
    POTATO = "POTATO"
    CEREAL = "CEREAL"
    OTHER = "OTHER"


class Unit(str, enum.Enum):
    KG = "KG"
    BAG = "BAG"
    CRATE = "CRATE"
    TONNE = "TONNE"
    PIECE = "PIECE"


class LogType(str, enum.Enum):
    INTAKE = "INTAKE"
    DELIVERY_DEDUCTION = "DELIVERY_DEDUCTION"
    ADJUSTMENT = "ADJUSTMENT"


class OrderStatus(str, enum.Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    IN_DELIVERY = "IN_DELIVERY"
    DELIVERED = "DELIVERED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class OrderSource(str, enum.Enum):
    ONLINE = "ONLINE"
    TENDER = "TENDER"


class TenderStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    OPEN = "OPEN"
    CLOSED = "CLOSED"
    AWARDED = "AWARDED"
    CANCELLED = "CANCELLED"


class ApplicationStatus(str, enum.Enum):
    SUBMITTED = "SUBMITTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


def _enum(e: type[enum.Enum], name: str) -> sa.Enum:
    return sa.Enum(e, name=name, native_enum=True, values_callable=lambda x: [m.value for m in x])


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(sa.Uuid, primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(TS, server_default=sa.func.now(), default=utcnow, nullable=False)


def _updated() -> Mapped[datetime]:
    return mapped_column(TS, server_default=sa.func.now(), default=utcnow, onupdate=utcnow, nullable=False)


# ---------- tables ----------
class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = _uuid_pk()
    full_name: Mapped[str] = mapped_column(sa.String(120))
    email: Mapped[str] = mapped_column(sa.String(255), unique=True)
    phone: Mapped[str] = mapped_column(sa.String(20))
    password_hash: Mapped[str] = mapped_column(sa.String(255))
    role: Mapped[Role] = mapped_column(_enum(Role, "user_role"))
    organization_name: Mapped[str | None] = mapped_column(sa.String(150))
    address: Mapped[str | None] = mapped_column(sa.Text)
    is_active: Mapped[bool] = mapped_column(default=True, server_default=sa.true())
    last_login_at: Mapped[datetime | None] = mapped_column(TS)
    consent_at: Mapped[datetime | None] = mapped_column(TS)  # Data Protection Act 2019 consent record
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    __table_args__ = (CheckConstraint("email = lower(email)", name="ck_users_email_lower"),)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    token_hash: Mapped[str] = mapped_column(sa.String(128), unique=True)
    expires_at: Mapped[datetime] = mapped_column(TS)
    revoked_at: Mapped[datetime | None] = mapped_column(TS)
    created_at: Mapped[datetime] = _created()


class Product(Base):
    __tablename__ = "products"
    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(sa.String(120), unique=True)
    category: Mapped[Category] = mapped_column(_enum(Category, "product_category"))
    description: Mapped[str | None] = mapped_column(sa.Text)
    unit: Mapped[Unit] = mapped_column(_enum(Unit, "product_unit"))
    unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2))
    stock_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3), default=Decimal("0"), server_default="0")
    reserved_quantity: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3), default=Decimal("0"), server_default="0")
    reorder_level: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3), default=Decimal("0"), server_default="0")
    image_url: Mapped[str | None] = mapped_column(sa.String(500))
    is_active: Mapped[bool] = mapped_column(default=True, server_default=sa.true())
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    __table_args__ = (
        CheckConstraint("unit_price >= 0", name="ck_products_price"),
        CheckConstraint("stock_quantity >= 0", name="ck_products_stock_nonneg"),
        CheckConstraint("reserved_quantity >= 0", name="ck_products_reserved_nonneg"),
        CheckConstraint("reserved_quantity <= stock_quantity", name="ck_products_reserved_lte_stock"),
        CheckConstraint("reorder_level >= 0", name="ck_products_reorder_nonneg"),
    )

    @property
    def available_quantity(self) -> Decimal:
        return self.stock_quantity - self.reserved_quantity

    @property
    def availability(self) -> str:
        avail = self.available_quantity
        if avail <= 0:
            return "OUT_OF_STOCK"
        if avail <= self.reorder_level:
            return "LOW_STOCK"
        return "IN_STOCK"


class StockLog(Base):
    """Append-only ledger. A PostgreSQL trigger (see migration 001) blocks UPDATE and DELETE."""

    __tablename__ = "stock_logs"
    id: Mapped[int] = mapped_column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    log_type: Mapped[LogType] = mapped_column(_enum(LogType, "stock_log_type"))
    quantity_change: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    previous_stock: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    new_stock: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id", ondelete="RESTRICT"))
    note: Mapped[str | None] = mapped_column(sa.String(255))
    recorded_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _created()

    product: Mapped[Product] = relationship(lazy="joined")
    recorder: Mapped[User] = relationship(lazy="joined", foreign_keys=[recorded_by])
    order: Mapped["Order | None"] = relationship(lazy="joined", foreign_keys=[order_id])

    __table_args__ = (
        CheckConstraint("new_stock = previous_stock + quantity_change", name="ck_stock_logs_balance"),
        CheckConstraint("log_type <> 'ADJUSTMENT' OR note IS NOT NULL", name="ck_stock_logs_adjust_note"),
        Index("ix_stock_logs_product_created", "product_id", sa.text("created_at DESC")),
    )

    @property
    def product_name(self) -> str:
        return self.product.name

    @property
    def recorded_by_name(self) -> str:
        return self.recorder.full_name

    @property
    def order_number(self) -> str | None:
        return self.order.order_number if self.order else None


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[uuid.UUID] = _uuid_pk()
    order_number: Mapped[str] = mapped_column(sa.String(20), unique=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, "order_status"), index=True)
    source: Mapped[OrderSource] = mapped_column(_enum(OrderSource, "order_source"), default=OrderSource.ONLINE, server_default="ONLINE")
    tender_application_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tender_applications.id", ondelete="RESTRICT"), unique=True)
    delivery_address: Mapped[str] = mapped_column(sa.Text)
    contact_phone: Mapped[str] = mapped_column(sa.String(20))
    notes: Mapped[str | None] = mapped_column(sa.Text)
    total_amount: Mapped[Decimal] = mapped_column(sa.Numeric(14, 2))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_at: Mapped[datetime | None] = mapped_column(TS)
    rejection_reason: Mapped[str | None] = mapped_column(sa.Text)
    assigned_worker_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    assigned_at: Mapped[datetime | None] = mapped_column(TS)
    delivered_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    delivered_at: Mapped[datetime | None] = mapped_column(TS)
    version: Mapped[int] = mapped_column(default=1, server_default="1")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan", lazy="selectin", order_by="OrderItem.id")
    history: Mapped[list["OrderStatusHistory"]] = relationship(lazy="selectin", order_by="OrderStatusHistory.id")
    customer: Mapped[User] = relationship(foreign_keys=[customer_id], lazy="joined")
    assigned_worker: Mapped[User | None] = relationship(foreign_keys=[assigned_worker_id], lazy="joined")

    __table_args__ = (
        Index("ix_orders_status_created", "status", "created_at"),
        Index("ix_orders_worker_status", "assigned_worker_id", "status"),
    )

    @property
    def customer_name(self) -> str:
        return self.customer.full_name

    @property
    def assigned_worker_name(self) -> str | None:
        return self.assigned_worker.full_name if self.assigned_worker else None


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    quantity: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2))
    line_total: Mapped[Decimal] = mapped_column(sa.Numeric(14, 2))
    stock_before_delivery: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 3))
    stock_after_delivery: Mapped[Decimal | None] = mapped_column(sa.Numeric(14, 3))

    order: Mapped[Order] = relationship(back_populates="items")
    product: Mapped[Product] = relationship(lazy="joined")

    __table_args__ = (
        UniqueConstraint("order_id", "product_id", name="uq_order_items_order_product"),
        CheckConstraint("quantity > 0", name="ck_order_items_qty"),
    )

    @property
    def product_name(self) -> str:
        return self.product.name

    @property
    def unit(self) -> str:
        return self.product.unit.value


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    id: Mapped[int] = mapped_column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    from_status: Mapped[OrderStatus | None] = mapped_column(_enum(OrderStatus, "order_status"))
    to_status: Mapped[OrderStatus] = mapped_column(_enum(OrderStatus, "order_status"))
    changed_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reason: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = _created()


class Tender(Base):
    __tablename__ = "tenders"
    id: Mapped[uuid.UUID] = _uuid_pk()
    reference_no: Mapped[str] = mapped_column(sa.String(30), unique=True)
    title: Mapped[str] = mapped_column(sa.String(200))
    description: Mapped[str | None] = mapped_column(sa.Text)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id", ondelete="RESTRICT"))
    quantity_required: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    delivery_location: Mapped[str] = mapped_column(sa.String(255))
    opening_date: Mapped[datetime] = mapped_column(TS)
    closing_date: Mapped[datetime] = mapped_column(TS)
    status: Mapped[TenderStatus] = mapped_column(_enum(TenderStatus, "tender_status"), default=TenderStatus.DRAFT, server_default="DRAFT")
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    product: Mapped[Product] = relationship(lazy="joined")

    __table_args__ = (
        CheckConstraint("quantity_required > 0", name="ck_tenders_qty"),
        CheckConstraint("closing_date > opening_date", name="ck_tenders_dates"),
        Index("ix_tenders_status_closing", "status", "closing_date"),
    )

    @property
    def product_name(self) -> str:
        return self.product.name

    @property
    def unit(self) -> str:
        return self.product.unit.value


class TenderApplication(Base):
    __tablename__ = "tender_applications"
    id: Mapped[uuid.UUID] = _uuid_pk()
    tender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenders.id", ondelete="RESTRICT"), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    quoted_unit_price: Mapped[Decimal] = mapped_column(sa.Numeric(12, 2))
    quantity_offered: Mapped[Decimal] = mapped_column(sa.Numeric(14, 3))
    proposal_notes: Mapped[str | None] = mapped_column(sa.Text)
    status: Mapped[ApplicationStatus] = mapped_column(_enum(ApplicationStatus, "application_status"), default=ApplicationStatus.SUBMITTED, server_default="SUBMITTED")
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime | None] = mapped_column(TS)
    rejection_reason: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = _created()

    tender: Mapped[Tender] = relationship(lazy="joined")
    customer: Mapped[User] = relationship(foreign_keys=[customer_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint("tender_id", "customer_id", name="uq_application_tender_customer"),
        CheckConstraint("quantity_offered > 0", name="ck_applications_qty"),
        CheckConstraint("quoted_unit_price >= 0", name="ck_applications_price"),
    )

    @property
    def tender_title(self) -> str:
        return self.tender.title

    @property
    def tender_reference(self) -> str:
        return self.tender.reference_no

    @property
    def customer_name(self) -> str:
        return self.customer.full_name


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(sa.String(40))
    message: Mapped[str] = mapped_column(sa.String(500))
    payload: Mapped[dict | None] = mapped_column(JSONType)
    is_read: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    created_at: Mapped[datetime] = _created()

    __table_args__ = (Index("ix_notifications_user_read", "user_id", "is_read"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(sa.String(60))
    entity_type: Mapped[str] = mapped_column(sa.String(40))
    entity_id: Mapped[str] = mapped_column(sa.String(40))
    old_value: Mapped[dict | None] = mapped_column(JSONType)
    new_value: Mapped[dict | None] = mapped_column(JSONType)
    ip_address: Mapped[str | None] = mapped_column(sa.String(45))
    created_at: Mapped[datetime] = _created()


class Counter(Base):
    """Gap-free-ish number sequences (orders per year, tenders per year) that work on any database."""

    __tablename__ = "counters"
    name: Mapped[str] = mapped_column(sa.String(40), primary_key=True)
    value: Mapped[int] = mapped_column(default=0)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    scope: Mapped[str] = mapped_column(sa.String(60))
    key: Mapped[str] = mapped_column(sa.String(100))
    response: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = _created()

    __table_args__ = (UniqueConstraint("user_id", "scope", "key", name="uq_idempotency_user_scope_key"),)
