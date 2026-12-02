from decimal import Decimal

from sqlalchemy import text

from tests.conftest import intake, place

API = "/api/v1"


def stock(Session, name="Tomatoes"):
    with Session() as db:
        row = db.execute(text("select stock_quantity, reserved_quantity from products where name=:n"), {"n": name}).one()
        return Decimal(row[0]), Decimal(row[1])


# ------------------------------------------------------------ Workflow A: intake
def test_intake_updates_stock_logs_and_notifies_admin(client, world, Session):
    r = intake(client, world, "tom", 250)
    assert r.status_code == 201, r.text
    body = r.json()
    assert Decimal(body["previous_stock"]) == 0 and Decimal(body["new_stock"]) == 250
    assert body["log_type"] == "INTAKE" and body["recorded_by_name"] == "Worker One"
    r2 = intake(client, world, "tom", "400.5")
    assert Decimal(r2.json()["previous_stock"]) == 250 and Decimal(r2.json()["new_stock"]) == Decimal("650.5")
    assert stock(Session)[0] == Decimal("650.5")
    notes = client.get(f"{API}/notifications", headers=world["h"]["admin"]).json()
    assert notes["unread_count"] == 2
    assert "Tomatoes: +250 kg added. Previous: 0 kg. New total: 250 kg." in notes["items"][1]["message"]


def test_intake_validation_and_permissions(client, world):
    assert intake(client, world, "tom", 0).status_code == 422
    assert intake(client, world, "tom", -5).status_code == 422
    r = client.post(f"{API}/inventory/intake", json={"product_id": str(world["ids"]["tom"]), "quantity": "5"}, headers=world["h"]["cust"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"
    r = client.post(f"{API}/inventory/intake", json={"product_id": str(world["ids"]["tom"]), "quantity": "5"})
    assert r.status_code == 401


def test_intake_idempotency_key_prevents_double_add(client, world, Session):
    a = intake(client, world, "tom", 100, key="abc-1")
    b = intake(client, world, "tom", 100, key="abc-1")
    assert a.status_code == b.status_code == 201 and a.json()["id"] == b.json()["id"]
    assert stock(Session)[0] == 100


def test_worker_sees_only_own_logs(client, world):
    intake(client, world, "tom", 10)
    client.post(f"{API}/inventory/intake", json={"product_id": str(world["ids"]["tom"]), "quantity": "7"}, headers=world["h"]["w2"])
    mine = client.get(f"{API}/inventory/logs", headers=world["h"]["w1"]).json()
    assert mine["total"] == 1
    assert client.get(f"{API}/inventory/logs", headers=world["h"]["admin"]).json()["total"] == 2


def test_adjustment_requires_reason_and_never_goes_negative(client, world, Session):
    intake(client, world, "tom", 100)
    h = world["h"]["admin"]
    pid = str(world["ids"]["tom"])
    assert client.post(f"{API}/inventory/adjustments", json={"product_id": pid, "quantity_change": "-5"}, headers=h).status_code == 422
    assert client.post(f"{API}/inventory/adjustments", json={"product_id": pid, "quantity_change": "-500", "reason": "spoilage"}, headers=h).status_code == 409
    ok = client.post(f"{API}/inventory/adjustments", json={"product_id": pid, "quantity_change": "-20", "reason": "spoilage"}, headers=h)
    assert ok.status_code == 201 and Decimal(ok.json()["new_stock"]) == 80


# ------------------------------------------------------------ Workflow B + C: order lifecycle
def test_full_order_lifecycle_reserves_then_deducts(client, world, Session):
    intake(client, world, "tom", 500)
    r = place(client, world, [("tom", 120)])
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "PENDING_APPROVAL" and order["order_number"].startswith("SF-")
    assert Decimal(order["total_amount"]) == Decimal("12000.00")
    oid = order["id"]
    assert stock(Session) == (500, 0)  # placing an order reserves nothing

    ok = client.post(f"{API}/orders/{oid}/approve", json={"worker_id": str(world["ids"]["w1"])}, headers=world["h"]["admin"])
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "APPROVED" and ok.json()["assigned_worker_name"] == "Worker One"
    assert stock(Session) == (500, 120)  # reserved, not yet deducted

    assert client.post(f"{API}/orders/{oid}/start-delivery", headers=world["h"]["w1"]).json()["status"] == "IN_DELIVERY"
    d = client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["w1"])
    assert d.status_code == 200, d.text
    assert d.json()["status"] == "DELIVERED"
    item = d.json()["items"][0]
    assert Decimal(item["stock_before_delivery"]) == 500 and Decimal(item["stock_after_delivery"]) == 380
    assert stock(Session) == (380, 0)

    # second delivery call must not deduct again
    again = client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["w1"])
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_TRANSITION"
    assert stock(Session) == (380, 0)

    msgs = [n["message"] for n in client.get(f"{API}/notifications", headers=world["h"]["admin"]).json()["items"]]
    assert any("Tomatoes: -120 kg. Remaining stock: 380 kg." in m for m in msgs)
    cust_msgs = [n["type"] for n in client.get(f"{API}/notifications", headers=world["h"]["cust"]).json()["items"]]
    assert {"ORDER_APPROVED", "ORDER_IN_DELIVERY", "ORDER_DELIVERED"} <= set(cust_msgs)
    history = client.get(f"{API}/orders/{oid}", headers=world["h"]["cust"]).json()["history"]
    assert [h["to_status"] for h in history] == ["PENDING_APPROVAL", "APPROVED", "IN_DELIVERY", "DELIVERED"]


def test_deliver_idempotency_key_replays_same_response(client, world, Session):
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 30)]).json()["id"]
    client.post(f"{API}/orders/{oid}/approve", json={}, headers=world["h"]["admin"])
    h = {**world["h"]["admin"], "Idempotency-Key": "k-1"}
    first = client.post(f"{API}/orders/{oid}/deliver", headers=h)
    second = client.post(f"{API}/orders/{oid}/deliver", headers=h)
    assert first.status_code == second.status_code == 200 and first.json() == second.json()
    assert stock(Session) == (70, 0)


def test_approval_blocked_when_stock_insufficient(client, world, Session):
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 150)]).json()["id"]
    r = client.post(f"{API}/orders/{oid}/approve", json={}, headers=world["h"]["admin"])
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "INSUFFICIENT_STOCK" and err["details"]["lines"][0]["shortfall"] == "50.000"
    assert stock(Session) == (100, 0)
    assert client.get(f"{API}/orders/{oid}", headers=world["h"]["cust"]).json()["status"] == "PENDING_APPROVAL"


def test_reservation_stops_overpromising_the_last_stock(client, world, Session):
    intake(client, world, "tom", 100)
    a = place(client, world, [("tom", 80)]).json()["id"]
    b = place(client, world, [("tom", 80)], who="cust2").json()["id"]
    assert client.post(f"{API}/orders/{a}/approve", json={}, headers=world["h"]["admin"]).status_code == 200
    r = client.post(f"{API}/orders/{b}/approve", json={}, headers=world["h"]["admin"])
    assert r.status_code == 409 and r.json()["error"]["details"]["lines"][0]["available"] == "20.000"


def test_reject_cancel_and_release_reservation(client, world, Session):
    intake(client, world, "tom", 100)
    a = place(client, world, [("tom", 40)]).json()["id"]
    rej = client.post(f"{API}/orders/{a}/reject", json={"reason": "Out of delivery range"}, headers=world["h"]["admin"])
    assert rej.json()["status"] == "REJECTED" and rej.json()["rejection_reason"] == "Out of delivery range"
    assert client.post(f"{API}/orders/{a}/reject", json={}, headers=world["h"]["admin"]).status_code == 422

    b = place(client, world, [("tom", 40)]).json()["id"]
    client.post(f"{API}/orders/{b}/approve", json={}, headers=world["h"]["admin"])
    assert stock(Session) == (100, 40)
    # customers can only cancel while pending
    assert client.post(f"{API}/orders/{b}/cancel", headers=world["h"]["cust"]).status_code == 409
    adm = client.post(f"{API}/orders/{b}/cancel", json={"reason": "customer called"}, headers=world["h"]["admin"])
    assert adm.status_code == 200 and adm.json()["status"] == "CANCELLED"
    assert stock(Session) == (100, 0)

    c = place(client, world, [("tom", 5)]).json()["id"]
    assert client.post(f"{API}/orders/{c}/cancel", headers=world["h"]["cust"]).json()["status"] == "CANCELLED"


def test_auto_assign_picks_least_loaded_worker(client, world):
    intake(client, world, "tom", 500)
    first = place(client, world, [("tom", 10)]).json()["id"]
    client.post(f"{API}/orders/{first}/approve", json={"worker_id": str(world["ids"]["w1"])}, headers=world["h"]["admin"])
    second = place(client, world, [("tom", 10)]).json()["id"]
    r = client.post(f"{API}/orders/{second}/approve", json={}, headers=world["h"]["admin"])
    assert r.json()["assigned_worker_name"] == "Worker Two"


def test_ownership_rules(client, world):
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 10)]).json()["id"]
    assert client.get(f"{API}/orders/{oid}", headers=world["h"]["cust2"]).status_code == 404
    assert client.get(f"{API}/orders/{oid}", headers=world["h"]["w1"]).status_code == 404  # not assigned
    client.post(f"{API}/orders/{oid}/approve", json={"worker_id": str(world["ids"]["w1"])}, headers=world["h"]["admin"])
    assert client.get(f"{API}/orders/{oid}", headers=world["h"]["w1"]).status_code == 200
    assert client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["w2"]).status_code == 403
    assert client.post(f"{API}/orders/{oid}/approve", json={}, headers=world["h"]["cust"]).status_code == 403
    assert client.get(f"{API}/admin/orders", headers=world["h"]["cust"]).status_code == 403
    assert client.get(f"{API}/orders/mine", headers=world["h"]["cust2"]).json()["total"] == 0
    assert client.get(f"{API}/worker/orders", headers=world["h"]["w1"]).json()["total"] == 1
    assert client.get(f"{API}/worker/orders", headers=world["h"]["w2"]).json()["total"] == 0


def test_invalid_transitions_rejected(client, world):
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 10)]).json()["id"]
    # cannot deliver or start delivery before approval
    assert client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["admin"]).status_code == 409
    assert client.post(f"{API}/orders/{oid}/start-delivery", headers=world["h"]["admin"]).status_code == 409


def test_price_snapshot_survives_price_change(client, world):
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 10)]).json()["id"]
    p = client.get(f"{API}/products/{world['ids']['tom']}").json()
    client.put(f"{API}/products/{world['ids']['tom']}", headers=world["h"]["admin"],
               json={"name": p["name"], "category": "VEGETABLE", "unit": "KG", "unit_price": "999.00", "reorder_level": "50"})
    o = client.get(f"{API}/orders/{oid}", headers=world["h"]["cust"]).json()
    assert Decimal(o["items"][0]["unit_price"]) == 100 and Decimal(o["total_amount"]) == 1000


def test_low_stock_flag_after_delivery(client, world):
    intake(client, world, "tom", 100)  # reorder level 50
    oid = place(client, world, [("tom", 60)]).json()["id"]
    client.post(f"{API}/orders/{oid}/approve", json={}, headers=world["h"]["admin"])
    client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["admin"])
    types = [n["type"] for n in client.get(f"{API}/notifications", headers=world["h"]["admin"]).json()["items"]]
    assert "LOW_STOCK" in types
    dash = client.get(f"{API}/admin/dashboard", headers=world["h"]["admin"]).json()
    assert [p["name"] for p in dash["low_stock"]] == ["Tomatoes", "Kale"] or "Tomatoes" in [p["name"] for p in dash["low_stock"]]


# ------------------------------------------------------------ Workflow D: tenders
def _tender_body(world, qty=100, publish=True, closes_in_days=7):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    return {"title": "Weekly tomato supply", "product_id": str(world["ids"]["tom"]), "quantity_required": str(qty),
            "delivery_location": "Nakuru Level 5 Hospital", "opening_date": (now - timedelta(hours=1)).isoformat(),
            "closing_date": (now + timedelta(days=closes_in_days)).isoformat(), "publish": publish}


def test_tender_lifecycle_award_creates_approved_order(client, world, Session):
    intake(client, world, "tom", 300)
    t = client.post(f"{API}/tenders", json=_tender_body(world), headers=world["h"]["admin"])
    assert t.status_code == 201 and t.json()["status"] == "OPEN" and t.json()["reference_no"].startswith("TND-")
    tid = t.json()["id"]
    assert client.get(f"{API}/tenders").json()["total"] == 1

    quote = {"quoted_unit_price": "85.00", "quantity_offered": "100", "proposal_notes": "Fresh daily"}
    a1 = client.post(f"{API}/tenders/{tid}/applications", json=quote, headers=world["h"]["cust"])
    a2 = client.post(f"{API}/tenders/{tid}/applications", json={**quote, "quoted_unit_price": "90"}, headers=world["h"]["cust2"])
    assert a1.status_code == a2.status_code == 201
    dup = client.post(f"{API}/tenders/{tid}/applications", json=quote, headers=world["h"]["cust"])
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "ALREADY_APPLIED"

    listed = client.get(f"{API}/tenders/{tid}/applications", headers=world["h"]["admin"]).json()
    assert listed["total"] == 2
    assert client.get(f"{API}/tenders/{tid}/applications", headers=world["h"]["cust"]).status_code == 403

    res = client.post(f"{API}/tender-applications/{a1.json()['id']}/approve", json={}, headers=world["h"]["admin"])
    assert res.status_code == 200, res.text
    order = res.json()["order"]
    assert order["status"] == "APPROVED" and order["source"] == "TENDER" and Decimal(order["total_amount"]) == 8500
    assert order["assigned_worker_id"] is not None
    assert stock(Session) == (300, 100)
    assert client.get(f"{API}/tenders/{tid}").json()["status"] == "AWARDED"
    mine2 = client.get(f"{API}/tenders/applications/mine", headers=world["h"]["cust2"]).json()["items"][0]
    assert mine2["status"] == "REJECTED"

    # the tender order follows the normal delivery flow
    oid = order["id"]
    assert client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["admin"]).status_code == 200
    assert stock(Session) == (200, 0)


def test_tender_award_blocked_by_stock_shortfall(client, world, Session):
    intake(client, world, "tom", 50)
    tid = client.post(f"{API}/tenders", json=_tender_body(world), headers=world["h"]["admin"]).json()["id"]
    app_id = client.post(f"{API}/tenders/{tid}/applications", json={"quoted_unit_price": "80", "quantity_offered": "100"},
                         headers=world["h"]["cust"]).json()["id"]
    r = client.post(f"{API}/tender-applications/{app_id}/approve", json={}, headers=world["h"]["admin"])
    assert r.status_code == 409 and r.json()["error"]["details"]["lines"][0]["shortfall"] == "50.000"
    # nothing was created or changed
    assert stock(Session) == (50, 0)
    assert client.get(f"{API}/tenders/{tid}").json()["status"] == "OPEN"
    assert client.get(f"{API}/admin/orders", headers=world["h"]["admin"]).json()["total"] == 0


def test_closed_tender_rejects_new_applications_and_draft_is_hidden(client, world):
    draft = client.post(f"{API}/tenders", json=_tender_body(world, publish=False), headers=world["h"]["admin"]).json()
    assert draft["status"] == "DRAFT"
    assert client.get(f"{API}/tenders/{draft['id']}").status_code == 404
    assert client.get(f"{API}/tenders").json()["total"] == 0
    t = client.post(f"{API}/tenders", json=_tender_body(world), headers=world["h"]["admin"]).json()
    assert client.post(f"{API}/tenders/{t['id']}/close", headers=world["h"]["admin"]).json()["status"] == "CLOSED"
    r = client.post(f"{API}/tenders/{t['id']}/applications", json={"quoted_unit_price": "80", "quantity_offered": "10"}, headers=world["h"]["cust"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "TENDER_NOT_OPEN"


def test_scheduler_job_closes_expired_tenders(client, world, Session):
    from datetime import datetime, timedelta, timezone

    from app.services import tender_service
    t = client.post(f"{API}/tenders", json=_tender_body(world), headers=world["h"]["admin"]).json()
    with Session() as db:
        db.execute(text("update tenders set closing_date = :d, opening_date = :o"),
                   {"d": datetime.now(timezone.utc) - timedelta(minutes=1), "o": datetime.now(timezone.utc) - timedelta(days=2)})
        db.commit()
        assert tender_service.close_expired(db) == 1
        db.commit()
    assert client.get(f"{API}/admin/tenders?status=CLOSED", headers=world["h"]["admin"]).json()["total"] == 1
