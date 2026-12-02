"""Mandatory concurrency tests (spec 6.5): parallel intake, parallel approvals of the last stock,
double delivery, opposite lock ordering, racing idempotency keys, DB-level guard rails."""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.errors import AppError
from app.models import Category, Order, Product, Role, Unit, User
from app.schemas import IntakeIn, OrderItemIn, StockLogOut
from app.services import inventory_service as inv
from app.services import order_service as svc
from app.services.common import run_tx
from tests.conftest import make_user

THREADS = 12


def _fan_out(Session, fn, n=THREADS):
    """Run fn(session, i) in n threads released together; returns list of (ok, value_or_exc)."""
    barrier = threading.Barrier(n)
    results = []

    def worker(i):
        with Session() as db:
            barrier.wait()
            try:
                return True, fn(db, i)
            except Exception as exc:  # noqa: BLE001
                return False, exc

    with ThreadPoolExecutor(n) as pool:
        for fut in [pool.submit(worker, i) for i in range(n)]:
            results.append(fut.result())
    return results


@pytest.fixture
def cast(Session):
    admin = make_user(Session, Role.ADMIN, "a@t.co")
    worker = make_user(Session, Role.WORKER, "w@t.co")
    customer = make_user(Session, Role.CUSTOMER, "c@t.co")
    with Session() as db:
        tom = Product(name="Tomatoes", category=Category.VEGETABLE, unit=Unit.KG, unit_price=Decimal("100"))
        kale = Product(name="Kale", category=Category.VEGETABLE, unit=Unit.KG, unit_price=Decimal("40"))
        db.add_all([tom, kale])
        db.commit()
        return {"admin": admin, "worker": worker, "customer": customer, "tom": tom.id, "kale": kale.id}


def _stock(Session, pid):
    with Session() as db:
        r = db.execute(text("select stock_quantity, reserved_quantity from products where id=:i"), {"i": pid}).one()
        return Decimal(r[0]), Decimal(r[1])


def _ser(x):
    return StockLogOut.model_validate(x).model_dump(mode="json")


def test_parallel_intake_loses_no_additions(Session, cast):
    def do(db, i):
        worker = db.get(User, cast["worker"])
        return run_tx(db, lambda: inv.record_intake(db, worker, cast["tom"], Decimal("10"), f"t{i}"), _ser)

    res = _fan_out(Session, do)
    assert all(ok for ok, _ in res), [r for ok, r in res if not ok]
    assert _stock(Session, cast["tom"])[0] == THREADS * 10
    with Session() as db:
        logs = db.execute(text("select previous_stock, new_stock from stock_logs where product_id=:p order by id"), {"p": cast["tom"]}).all()
        assert len(logs) == THREADS
        # every entry chains onto the previous one: no two workers read the same stale balance
        assert [Decimal(l[1]) for l in logs] == [Decimal(10 * (i + 1)) for i in range(THREADS)]
        assert [Decimal(l[0]) for l in logs] == [Decimal(10 * i) for i in range(THREADS)]
        assert inv.reconcile_ledger(db) == []


def _make_orders(Session, cast, n, items):
    ids = []
    with Session() as db:
        customer = db.get(User, cast["customer"])
        for _ in range(n):
            o = svc.place_order(db, customer, [OrderItemIn(product_id=p, quantity=q) for p, q in items], "Addr 12345", "+254700000009", None)
            ids.append(o.id)
        db.commit()
    return ids


def test_parallel_approvals_of_last_stock_only_one_wins(Session, cast):
    with Session() as db:
        inv.record_intake(db, db.get(User, cast["admin"]), cast["tom"], Decimal("100"), None)
        db.commit()
    order_ids = _make_orders(Session, cast, 6, [(cast["tom"], Decimal("60"))])

    def do(db, i):
        admin = db.get(User, cast["admin"])
        return run_tx(db, lambda: svc.approve_order(db, admin, order_ids[i % 6], cast["worker"], None), lambda o: str(o.id))

    res = _fan_out(Session, do, n=6)
    wins = [v for ok, v in res if ok]
    losses = [v for ok, v in res if not ok]
    assert len(wins) == 1, res
    assert all(isinstance(e, AppError) and e.code == "INSUFFICIENT_STOCK" for e in losses)
    assert _stock(Session, cast["tom"]) == (100, 60)


def test_double_delivery_deducts_once(Session, cast):
    with Session() as db:
        inv.record_intake(db, db.get(User, cast["admin"]), cast["tom"], Decimal("100"), None)
        db.commit()
    (oid,) = _make_orders(Session, cast, 1, [(cast["tom"], Decimal("30"))])
    with Session() as db:
        run_tx(db, lambda: svc.approve_order(db, db.get(User, cast["admin"]), oid, cast["worker"], None), lambda o: 1)

    def do(db, i):
        w = db.get(User, cast["worker"])
        return run_tx(db, lambda: svc.deliver_order(db, w, oid), lambda o: str(o.id))

    res = _fan_out(Session, do, n=8)
    assert sum(1 for ok, _ in res if ok) == 1
    assert all(isinstance(e, AppError) and e.status == 409 for ok, e in res if not ok)
    assert _stock(Session, cast["tom"]) == (70, 0)
    with Session() as db:
        assert db.execute(text("select count(*) from stock_logs where log_type='DELIVERY_DEDUCTION'")).scalar_one() == 1
        assert inv.reconcile_ledger(db) == []


def test_opposite_product_order_does_not_deadlock(Session, cast):
    with Session() as db:
        admin = db.get(User, cast["admin"])
        inv.record_intake(db, admin, cast["tom"], Decimal("1000"), None)
        inv.record_intake(db, admin, cast["kale"], Decimal("1000"), None)
        db.commit()
    a = _make_orders(Session, cast, 6, [(cast["tom"], Decimal("5")), (cast["kale"], Decimal("5"))])
    b = _make_orders(Session, cast, 6, [(cast["kale"], Decimal("5")), (cast["tom"], Decimal("5"))])
    ids = a + b

    def do(db, i):
        admin = db.get(User, cast["admin"])
        return run_tx(db, lambda: svc.approve_order(db, admin, ids[i], cast["worker"], None), lambda o: str(o.id))

    res = _fan_out(Session, do, n=12)
    assert all(ok for ok, _ in res), [r for ok, r in res if not ok]
    assert _stock(Session, cast["tom"]) == (1000, 60) and _stock(Session, cast["kale"]) == (1000, 60)


def test_racing_idempotency_key_adds_stock_once(Session, cast):
    def do(db, i):
        w = db.get(User, cast["worker"])
        return run_tx(db, lambda: inv.record_intake(db, w, cast["tom"], Decimal("25"), None), _ser,
                      user_id=w.id, scope="intake", key="same-key")

    res = _fan_out(Session, do, n=8)
    assert all(ok for ok, _ in res), [r for ok, r in res if not ok]
    assert len({v["id"] for _, v in res}) == 1  # everyone got the same response
    assert _stock(Session, cast["tom"])[0] == 25


# ---------------------------------------------------------------- database guard rails
def test_check_constraints_block_impossible_stock(Session, cast):
    with Session() as db:
        for sql in ("update products set stock_quantity = -1 where id=:i",
                    "update products set reserved_quantity = 5 where id=:i",       # reserved > stock (0)
                    "update products set reserved_quantity = -1 where id=:i"):
            with pytest.raises(IntegrityError):
                db.execute(text(sql), {"i": cast["tom"]})
            db.rollback()


def test_stock_log_is_append_only_and_balanced(Session, cast):
    with Session() as db:
        inv.record_intake(db, db.get(User, cast["admin"]), cast["tom"], Decimal("10"), None)
        db.commit()
        for sql in ("update stock_logs set new_stock = 999", "delete from stock_logs"):
            with pytest.raises(DBAPIError, match="append-only"):
                db.execute(text(sql))
            db.rollback()
        with pytest.raises(IntegrityError):  # new_stock must equal previous + change
            db.execute(text("insert into stock_logs (product_id, log_type, quantity_change, previous_stock, new_stock, recorded_by) "
                            "values (:p, 'INTAKE', 5, 0, 99, :u)"), {"p": cast["tom"], "u": cast["admin"]})
        db.rollback()


def test_ledger_reconciliation_detects_tampering(Session, cast):
    with Session() as db:
        inv.record_intake(db, db.get(User, cast["admin"]), cast["tom"], Decimal("10"), None)
        db.commit()
        db.execute(text("update products set stock_quantity = 12 where id=:i"), {"i": cast["tom"]})
        db.commit()
        found = inv.reconcile_ledger(db)
        db.commit()
        assert found and found[0]["stock_quantity"] == "12.000" and found[0]["ledger_total"].startswith("10")
        assert db.execute(text("select count(*) from notifications where type='LEDGER_MISMATCH'")).scalar_one() == 1
