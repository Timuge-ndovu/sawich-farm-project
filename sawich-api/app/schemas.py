import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models import (
    ApplicationStatus, Category, LogType, OrderSource, OrderStatus, Role, TenderStatus, Unit,
)

Qty = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]
Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Phone = Annotated[str, Field(min_length=7, max_length=20, pattern=r"^\+?[0-9 ()-]{7,20}$")]
T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------------- auth / users ----------------
class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: Phone
    password: str = Field(min_length=8, max_length=128)
    organization_name: str | None = Field(default=None, max_length=150)
    address: str | None = None
    consent: bool = Field(description="Agreement to the stated purpose of data collection (Data Protection Act, 2019)")

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class ProfileUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: Phone | None = None
    organization_name: str | None = Field(default=None, max_length=150)
    address: str | None = None
    current_password: str | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


class UserOut(ORM):
    id: uuid.UUID
    full_name: str
    email: str
    phone: str
    role: Role
    organization_name: str | None
    address: str | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class AdminUserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: Phone
    password: str = Field(min_length=8, max_length=128)
    role: Role

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class AdminUserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    phone: Phone | None = None
    role: Role | None = None
    is_active: bool | None = None
    new_password: str | None = Field(default=None, min_length=8, max_length=128)


# ---------------- products / inventory ----------------
class ProductBase(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    category: Category
    description: str | None = None
    unit: Unit
    unit_price: Money
    reorder_level: Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)] = Decimal("0")
    image_url: str | None = Field(default=None, max_length=500)


class ProductCreate(ProductBase):
    pass


class ProductUpdate(ProductBase):
    pass


class StatusIn(BaseModel):
    is_active: bool


class ProductPublic(ORM):
    id: uuid.UUID
    name: str
    category: Category
    description: str | None
    unit: Unit
    unit_price: Decimal
    image_url: str | None
    availability: str


class ProductAdmin(ProductPublic):
    stock_quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    reorder_level: Decimal
    is_active: bool
    updated_at: datetime


class IntakeIn(BaseModel):
    product_id: uuid.UUID
    quantity: Qty
    note: str | None = Field(default=None, max_length=255)


class AdjustmentIn(BaseModel):
    product_id: uuid.UUID
    quantity_change: Annotated[Decimal, Field(max_digits=14, decimal_places=3)]
    reason: str = Field(min_length=3, max_length=255)

    @field_validator("quantity_change")
    @classmethod
    def _nonzero(cls, v: Decimal) -> Decimal:
        if v == 0:
            raise ValueError("quantity_change cannot be zero")
        return v


class StockLogOut(ORM):
    id: int
    product_id: uuid.UUID
    product_name: str
    log_type: LogType
    quantity_change: Decimal
    previous_stock: Decimal
    new_stock: Decimal
    order_id: uuid.UUID | None
    order_number: str | None
    note: str | None
    recorded_by: uuid.UUID
    recorded_by_name: str
    created_at: datetime


# ---------------- orders ----------------
class OrderItemIn(BaseModel):
    product_id: uuid.UUID
    quantity: Qty


class OrderCreate(BaseModel):
    items: list[OrderItemIn] = Field(min_length=1, max_length=100)
    delivery_address: str = Field(min_length=5)
    contact_phone: Phone
    notes: str | None = None


class ApproveIn(BaseModel):
    worker_id: uuid.UUID | None = None
    version: int | None = None


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class OptionalReasonIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class AssignIn(BaseModel):
    worker_id: uuid.UUID


class OrderItemOut(ORM):
    id: uuid.UUID
    product_id: uuid.UUID
    product_name: str
    unit: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    stock_before_delivery: Decimal | None
    stock_after_delivery: Decimal | None


class HistoryOut(ORM):
    id: int
    from_status: OrderStatus | None
    to_status: OrderStatus
    changed_by: uuid.UUID
    reason: str | None
    created_at: datetime


class OrderOut(ORM):
    id: uuid.UUID
    order_number: str
    customer_id: uuid.UUID
    customer_name: str
    status: OrderStatus
    source: OrderSource
    tender_application_id: uuid.UUID | None
    delivery_address: str
    contact_phone: str
    notes: str | None
    total_amount: Decimal
    approved_at: datetime | None
    rejection_reason: str | None
    assigned_worker_id: uuid.UUID | None
    assigned_worker_name: str | None
    assigned_at: datetime | None
    delivered_at: datetime | None
    version: int
    created_at: datetime
    items: list[OrderItemOut]
    history: list[HistoryOut]


# ---------------- tenders ----------------
class TenderBase(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = None
    product_id: uuid.UUID
    quantity_required: Qty
    delivery_location: str = Field(min_length=2, max_length=255)
    opening_date: datetime
    closing_date: datetime


class TenderCreate(TenderBase):
    publish: bool = False


class TenderUpdate(TenderBase):
    publish: bool = False


class TenderOut(ORM):
    id: uuid.UUID
    reference_no: str
    title: str
    description: str | None
    product_id: uuid.UUID
    product_name: str
    unit: str
    quantity_required: Decimal
    delivery_location: str
    opening_date: datetime
    closing_date: datetime
    status: TenderStatus
    created_at: datetime


class ApplicationIn(BaseModel):
    quoted_unit_price: Money
    quantity_offered: Qty
    proposal_notes: str | None = None


class ApplicationOut(ORM):
    id: uuid.UUID
    tender_id: uuid.UUID
    tender_title: str
    tender_reference: str
    customer_id: uuid.UUID
    customer_name: str
    quoted_unit_price: Decimal
    quantity_offered: Decimal
    proposal_notes: str | None
    status: ApplicationStatus
    rejection_reason: str | None
    reviewed_at: datetime | None
    created_at: datetime


class ApplicationApproveIn(BaseModel):
    worker_id: uuid.UUID | None = None


class ApplicationApproveOut(BaseModel):
    application: ApplicationOut
    order: OrderOut


# ---------------- notifications ----------------
class NotificationOut(ORM):
    id: int
    type: str
    message: str
    payload: dict | None
    is_read: bool
    created_at: datetime
