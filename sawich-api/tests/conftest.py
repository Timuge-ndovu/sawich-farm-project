"""Integration tests run against a REAL PostgreSQL.

Set TEST_DATABASE_URL to use your own server (it will be wiped). Without it the tests start an
embedded PostgreSQL via the `pgserver` package. SQLite is deliberately not supported: the
locking and constraint behaviour under test only exists in PostgreSQL.
"""
import os
import tempfile
import uuid
from decimal import Decimal

import pytest

os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["PRODUCT_CACHE_SECONDS"] = "0"
os.environ["ENVIRONMENT"] = "test"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.core.database import get_db, make_engine  # noqa: E402
from app.core.ratelimit import limiter, lockout  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base, Category, Product, Role, Unit, User  # noqa: E402

@pytest.fixture(scope="session")
def db_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        yield url.replace("postgresql://", "postgresql+psycopg://", 1) if url.startswith("postgresql://") else url
        return
    import pgserver

    server = pgserver.get_server(tempfile.mkdtemp(prefix="sawich-pg-"))
    uri = server.get_uri()  # postgresql://postgres:@/postgres?host=/tmp/...
    yield uri.replace("postgresql://", "postgresql+psycopg://", 1)
    server.cleanup()


@pytest.fixture(scope="session")
def engine(db_url):
    eng = make_engine(db_url)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    # build the schema with the real Alembic migration, so migrations are tested too
    from alembic import command
    from alembic.config import Config

    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    with eng.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def Session(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clean(engine, Session):
    """Empty every table (TRUNCATE is not blocked by the row-level append-only trigger)."""
    limiter.reset()
    lockout.reset()
    with engine.begin() as conn:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))

    def override():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield
    app.dependency_overrides.clear()


@pytest.fixture
def client():
    return TestClient(app)


# ---------------------------------------------------------------- helpers
PASSWORD = "Passw0rd!x"


def make_user(Session, role: Role, email: str, name: str = "Test User", phone: str = "+254700000001") -> uuid.UUID:
    with Session() as db:
        u = User(full_name=name, email=email, phone=phone, role=role, password_hash=hash_password(PASSWORD))
        db.add(u)
        db.commit()
        return u.id


def login(client, email: str) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def world(client, Session):
    """An admin, two workers, a customer and two products (stock 0), each with auth headers."""
    ids = {
        "admin": make_user(Session, Role.ADMIN, "admin@t.co", "Admin One"),
        "w1": make_user(Session, Role.WORKER, "w1@t.co", "Worker One"),
        "w2": make_user(Session, Role.WORKER, "w2@t.co", "Worker Two"),
        "cust": make_user(Session, Role.CUSTOMER, "c1@t.co", "Customer One"),
        "cust2": make_user(Session, Role.CUSTOMER, "c2@t.co", "Customer Two"),
    }
    with Session() as db:
        tom = Product(name="Tomatoes", category=Category.VEGETABLE, unit=Unit.KG, unit_price=Decimal("100.00"), reorder_level=Decimal("50"))
        kale = Product(name="Kale", category=Category.VEGETABLE, unit=Unit.KG, unit_price=Decimal("40.00"), reorder_level=Decimal("10"))
        db.add_all([tom, kale])
        db.commit()
        ids["tom"], ids["kale"] = tom.id, kale.id
    h = {k: login(client, e) for k, e in [("admin", "admin@t.co"), ("w1", "w1@t.co"), ("w2", "w2@t.co"),
                                          ("cust", "c1@t.co"), ("cust2", "c2@t.co")]}
    return {"ids": ids, "h": h}


def intake(client, w, product, qty, key=None):
    headers = dict(w["h"]["w1"])
    if key:
        headers["Idempotency-Key"] = key
    return client.post("/api/v1/inventory/intake", json={"product_id": str(w["ids"][product]), "quantity": str(qty)}, headers=headers)


def place(client, w, items, who="cust"):
    body = {"items": [{"product_id": str(w["ids"][p]), "quantity": str(q)} for p, q in items],
            "delivery_address": "Plot 5, Naivasha Road", "contact_phone": "+254700123456"}
    return client.post("/api/v1/orders", json=body, headers=w["h"][who])
