"""Seed the first admin, a starter worker and sample products.

    python -m app.seed

Safe to run repeatedly. Opening stock is added through the inventory service so the
stock ledger (sum of quantity_change = stock) stays correct from day one.
"""
from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models import Category, Product, Role, Unit, User, utcnow
from app.services import inventory_service

SAMPLE_PRODUCTS = [
    ("Tomatoes", Category.VEGETABLE, Unit.KG, "90.00", "100", "400"),
    ("Kale (Sukuma Wiki)", Category.VEGETABLE, Unit.KG, "40.00", "80", "250"),
    ("Irish Potatoes", Category.POTATO, Unit.BAG, "2200.00", "20", "60"),
    ("Maize", Category.CEREAL, Unit.BAG, "3800.00", "30", "100"),
    ("Bananas", Category.FRUIT, Unit.KG, "65.00", "50", "150"),
]


def ensure_user(db, email: str, name: str, phone: str, password: str, role: Role) -> User:
    user = db.execute(select(User).where(User.email == email.lower())).scalar_one_or_none()
    if user is None:
        user = User(full_name=name, email=email.lower(), phone=phone, role=role,
                    password_hash=hash_password(password), consent_at=utcnow())
        db.add(user)
        db.flush()
        print(f"created {role.value}: {email}")
    return user


def main() -> None:
    with SessionLocal() as db:
        admin = ensure_user(db, settings.seed_admin_email, "Farm Administrator", "+254700000000",
                            settings.seed_admin_password, Role.ADMIN)
        if settings.environment != "production":
            ensure_user(db, "worker@sawichfarm.co.ke", "Sample Worker", "+254711111111", "Worker12345", Role.WORKER)
            ensure_user(db, "customer@example.com", "Sample Customer", "+254722222222", "Customer12345", Role.CUSTOMER)
        if db.execute(select(Product.id).limit(1)).first() is None:
            for name, cat, unit, price, reorder, opening in SAMPLE_PRODUCTS:
                p = Product(name=name, category=cat, unit=unit, unit_price=Decimal(price), reorder_level=Decimal(reorder))
                db.add(p)
                db.flush()
                inventory_service.record_intake(db, admin, p.id, Decimal(opening), "Opening stock")
            print(f"created {len(SAMPLE_PRODUCTS)} sample products")
        db.commit()


if __name__ == "__main__":
    main()
