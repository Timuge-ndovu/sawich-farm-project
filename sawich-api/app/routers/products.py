import time
import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.deps import Pagination, admin_only, page_of, paginate
from app.core.errors import conflict, not_found
from app.models import Category, Product, User, utcnow
from app.schemas import Page, ProductAdmin, ProductCreate, ProductPublic, ProductUpdate, StatusIn
from app.services.common import audit

router = APIRouter(tags=["Products"])

_cache: dict[tuple, tuple[float, dict]] = {}


def clear_product_cache() -> None:
    _cache.clear()


@router.get("/products", response_model=Page[ProductPublic])
def list_products(category: Category | None = None, q: str | None = Query(None, max_length=100),
                  pg: Pagination = Depends(), db: Session = Depends(get_db)):
    key = (category, q, pg.page, pg.page_size)
    hit = _cache.get(key)
    if hit and settings.product_cache_seconds and time.monotonic() - hit[0] < settings.product_cache_seconds:
        return hit[1]
    query = select(Product).where(Product.is_active.is_(True)).order_by(Product.name)
    if category:
        query = query.where(Product.category == category)
    if q:
        query = query.where(func.lower(Product.name).like(f"%{q.lower()}%"))
    items, total = paginate(db, query, pg)
    result = page_of(items, total, pg, ProductPublic)
    if settings.product_cache_seconds:
        _cache[key] = (time.monotonic(), result)
    return result


@router.get("/products/{product_id}", response_model=ProductPublic)
def get_product(product_id: uuid.UUID, db: Session = Depends(get_db)):
    p = db.get(Product, product_id)
    if p is None or not p.is_active:
        raise not_found("Product")
    return p


@router.get("/admin/products", response_model=Page[ProductAdmin])
def admin_products(include_inactive: bool = True, q: str | None = None, pg: Pagination = Depends(),
                   admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    query = select(Product).order_by(Product.name)
    if not include_inactive:
        query = query.where(Product.is_active.is_(True))
    if q:
        query = query.where(func.lower(Product.name).like(f"%{q.lower()}%"))
    items, total = paginate(db, query, pg)
    return page_of(items, total, pg, ProductAdmin)


@router.post("/products", response_model=ProductAdmin, status_code=201)
def create_product(data: ProductCreate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    product = Product(**data.model_dump())  # stock starts at 0; add stock through intake so the ledger stays complete
    db.add(product)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("PRODUCT_EXISTS", "A product with this name already exists")
    audit(db, admin.id, "PRODUCT_CREATED", "product", product.id, None, {"name": product.name})
    db.commit()
    clear_product_cache()
    return product


@router.put("/products/{product_id}", response_model=ProductAdmin)
def update_product(product_id: uuid.UUID, data: ProductUpdate, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None:
        raise not_found("Product")
    old = {"unit_price": str(product.unit_price), "name": product.name}
    for k, v in data.model_dump().items():
        setattr(product, k, v)
    product.updated_at = utcnow()
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise conflict("PRODUCT_EXISTS", "A product with this name already exists")
    audit(db, admin.id, "PRODUCT_UPDATED", "product", product.id, old, {"unit_price": str(product.unit_price), "name": product.name})
    db.commit()
    clear_product_cache()
    return product


@router.patch("/products/{product_id}/status", response_model=ProductAdmin)
def set_product_status(product_id: uuid.UUID, data: StatusIn, admin: User = Depends(admin_only), db: Session = Depends(get_db)):
    product = db.get(Product, product_id)
    if product is None:
        raise not_found("Product")
    product.is_active = data.is_active
    product.updated_at = utcnow()
    audit(db, admin.id, "PRODUCT_STATUS", "product", product.id, None, {"is_active": data.is_active})
    db.commit()
    clear_product_cache()
    return product
