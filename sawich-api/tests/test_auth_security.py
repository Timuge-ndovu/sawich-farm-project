from sqlalchemy import text

from tests.conftest import PASSWORD, login, make_user
from app.models import Role

API = "/api/v1"
REG = {"full_name": "Jane Wanjiku", "email": "Jane@Example.com", "phone": "+254712345678",
       "password": "Strong1pass", "consent": True}


def test_register_login_me_and_email_is_lowercased(client):
    r = client.post(f"{API}/auth/register", json=REG)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["email"] == "jane@example.com" and r.json()["user"]["role"] == "CUSTOMER"
    assert "password" not in r.text
    me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"})
    assert me.json()["full_name"] == "Jane Wanjiku"
    assert client.post(f"{API}/auth/login", json={"email": "JANE@example.com", "password": "Strong1pass"}).status_code == 200


def test_register_rules(client):
    assert client.post(f"{API}/auth/register", json={**REG, "consent": False}).json()["error"]["code"] == "CONSENT_REQUIRED"
    assert client.post(f"{API}/auth/register", json={**REG, "password": "short1"}).status_code == 422
    assert client.post(f"{API}/auth/register", json={**REG, "password": "onlyletters"}).json()["error"]["code"] == "WEAK_PASSWORD"
    assert client.post(f"{API}/auth/register", json={**REG, "password": "password123"}).json()["error"]["code"] == "WEAK_PASSWORD"
    assert client.post(f"{API}/auth/register", json=REG).status_code == 201
    assert client.post(f"{API}/auth/register", json={**REG, "email": "jane@example.com"}).status_code == 409
    bad = client.post(f"{API}/auth/register", json={**REG, "email": "nope"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "VALIDATION_ERROR"


def test_public_registration_cannot_choose_a_role(client, Session):
    r = client.post(f"{API}/auth/register", json={**REG, "role": "ADMIN"})
    assert r.json()["user"]["role"] == "CUSTOMER"


def test_login_errors_are_generic(client, Session):
    make_user(Session, Role.CUSTOMER, "real@t.co")
    a = client.post(f"{API}/auth/login", json={"email": "real@t.co", "password": "wrong-password1"})
    b = client.post(f"{API}/auth/login", json={"email": "ghost@t.co", "password": "wrong-password1"})
    assert a.status_code == b.status_code == 401 and a.json() == b.json()


def test_lockout_after_repeated_failures_then_per_account_not_per_ip(client, Session):
    make_user(Session, Role.CUSTOMER, "victim@t.co")
    make_user(Session, Role.CUSTOMER, "other@t.co")
    for _ in range(5):
        client.post(f"{API}/auth/login", json={"email": "victim@t.co", "password": "bad-password1"})
    locked = client.post(f"{API}/auth/login", json={"email": "victim@t.co", "password": PASSWORD})
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "ACCOUNT_LOCKED"
    # a different account on the same IP (shared mobile NAT) is unaffected
    assert client.post(f"{API}/auth/login", json={"email": "other@t.co", "password": PASSWORD}).status_code == 200


def test_refresh_rotation_and_reuse_detection(client, Session):
    make_user(Session, Role.CUSTOMER, "u@t.co")
    tokens = client.post(f"{API}/auth/login", json={"email": "u@t.co", "password": PASSWORD}).json()
    new = client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert new.status_code == 200 and new.json()["refresh_token"] != tokens["refresh_token"]
    # replaying the old token is treated as theft: the whole family is revoked
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": new.json()["refresh_token"]}).status_code == 401


def test_logout_revokes_refresh_token(client, Session):
    make_user(Session, Role.CUSTOMER, "u@t.co")
    t = client.post(f"{API}/auth/login", json={"email": "u@t.co", "password": PASSWORD}).json()
    h = {"Authorization": f"Bearer {t['access_token']}"}
    assert client.post(f"{API}/auth/logout", json={"refresh_token": t["refresh_token"]}, headers=h).status_code == 204
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_deactivated_user_loses_access_immediately(client, world):
    h = world["h"]["w1"]
    assert client.get(f"{API}/auth/me", headers=h).status_code == 200
    r = client.patch(f"{API}/admin/users/{world['ids']['w1']}", json={"is_active": False}, headers=world["h"]["admin"])
    assert r.status_code == 200
    assert client.get(f"{API}/auth/me", headers=h).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "w1@t.co", "password": PASSWORD}).status_code == 401


def test_admin_cannot_lock_themselves_out(client, world):
    r = client.patch(f"{API}/admin/users/{world['ids']['admin']}", json={"is_active": False}, headers=world["h"]["admin"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "SELF_LOCKOUT"


def test_only_admin_creates_workers(client, world):
    body = {"full_name": "New Worker", "email": "nw@t.co", "phone": "+254700000077", "password": "Worker12345", "role": "WORKER"}
    assert client.post(f"{API}/admin/users", json=body, headers=world["h"]["cust"]).status_code == 403
    assert client.post(f"{API}/admin/users", json=body, headers=world["h"]["w1"]).status_code == 403
    ok = client.post(f"{API}/admin/users", json=body, headers=world["h"]["admin"])
    assert ok.status_code == 201 and ok.json()["role"] == "WORKER"


def test_password_reset_flow_is_single_use(client, Session, caplog):
    import logging
    make_user(Session, Role.CUSTOMER, "reset@t.co")
    with caplog.at_level(logging.INFO, logger="sawich.auth"):
        assert client.post(f"{API}/auth/password/forgot", json={"email": "reset@t.co"}).status_code == 202
    assert client.post(f"{API}/auth/password/forgot", json={"email": "ghost@t.co"}).status_code == 202  # same answer
    token = next(r.message.rsplit(": ", 1)[1] for r in caplog.records if "reset token" in r.message)
    assert client.post(f"{API}/auth/password/reset", json={"token": token, "new_password": "BrandNew123"}).status_code == 204
    assert client.post(f"{API}/auth/password/reset", json={"token": token, "new_password": "Another1234"}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "reset@t.co", "password": "BrandNew123"}).status_code == 200


def test_tampered_or_wrong_type_tokens_rejected(client, world):
    assert client.get(f"{API}/auth/me", headers={"Authorization": "Bearer not.a.token"}).status_code == 401
    t = client.post(f"{API}/auth/login", json={"email": "c1@t.co", "password": PASSWORD}).json()
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {t['refresh_token']}"}).status_code == 401


def test_audit_log_records_sensitive_actions(client, world, Session):
    from tests.test_workflows import intake, place
    intake(client, world, "tom", 100)
    oid = place(client, world, [("tom", 10)]).json()["id"]
    client.post(f"{API}/orders/{oid}/approve", json={}, headers=world["h"]["admin"])
    client.post(f"{API}/orders/{oid}/deliver", headers=world["h"]["admin"])
    with Session() as db:
        actions = {r[0] for r in db.execute(text("select action from audit_logs"))}
    assert {"LOGIN", "ORDER_APPROVED", "ADMIN_OVERRIDE_DELIVER"} <= actions


def test_product_public_api_hides_exact_stock_and_inactive_items(client, world):
    from tests.test_workflows import intake
    intake(client, world, "tom", 40)  # reorder level 50 -> LOW_STOCK
    items = client.get(f"{API}/products").json()["items"]
    by = {p["name"]: p for p in items}
    assert by["Tomatoes"]["availability"] == "LOW_STOCK" and by["Kale"]["availability"] == "OUT_OF_STOCK"
    assert "stock_quantity" not in by["Tomatoes"]
    client.patch(f"{API}/products/{world['ids']['kale']}/status", json={"is_active": False}, headers=world["h"]["admin"])
    assert [p["name"] for p in client.get(f"{API}/products").json()["items"]] == ["Tomatoes"]
    assert client.get(f"{API}/products?q=tom").json()["total"] == 1
    assert client.get(f"{API}/admin/products", headers=world["h"]["cust"]).status_code == 403


def test_reports_json_and_csv(client, world):
    from tests.test_workflows import intake, place
    intake(client, world, "tom", 100)
    place(client, world, [("tom", 10)])
    h = world["h"]["admin"]
    assert client.get(f"{API}/reports/stock", headers=world["h"]["cust"]).status_code == 403
    j = client.get(f"{API}/reports/stock", headers=h).json()
    assert {r["product"] for r in j["items"]} == {"Tomatoes", "Kale"}
    csv_resp = client.get(f"{API}/reports/orders?format=csv", headers=h)
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert csv_resp.text.splitlines()[0].startswith("order_number,source,status")
    assert "Tomatoes x 10" in csv_resp.text
    for name in ("tenders", "workers"):
        assert client.get(f"{API}/reports/{name}?format=csv", headers=h).status_code == 200
