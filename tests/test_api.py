"""End-to-end tests through the actual HTTP layer (FastAPI TestClient over
the real Postgres test database)."""

from app.config import settings


def register(client, email, password="password123", full_name="Test User"):
    res = client.post(
        "/auth/register",
        json={"email": email, "password": password, "full_name": full_name},
    )
    assert res.status_code == 201, res.text
    return res.json()


def login(client, email, password="password123"):
    res = client.post("/auth/login", data={"username": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def test_register_grants_signup_bonus(client):
    account = register(client, "signup@test.com")
    assert account["balance_cents"] == settings.SIGNUP_BONUS_CENTS


def test_duplicate_registration_rejected(client):
    register(client, "dup@test.com")
    res = client.post(
        "/auth/register",
        json={"email": "dup@test.com", "password": "password123", "full_name": "Dup"},
    )
    assert res.status_code == 400


def test_login_wrong_password_rejected(client):
    register(client, "wrongpw@test.com")
    res = client.post("/auth/login", data={"username": "wrongpw@test.com", "password": "nope"})
    assert res.status_code == 401


def test_full_transfer_flow_via_http(client):
    a = register(client, "http-a@test.com")
    b = register(client, "http-b@test.com")
    token_a = login(client, "http-a@test.com")

    res = client.post(
        "/wallet/transfer",
        headers=auth_headers(token_a),
        json={"to_account_id": b["id"], "amount_cents": 1_000, "idempotency_key": "http-key-1"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["amount_cents"] == 1_000
    assert body["status"] == "completed"

    me = client.get("/wallet/me", headers=auth_headers(token_a)).json()
    assert me["balance_cents"] == a["balance_cents"] - 1_000

    history = client.get("/wallet/me/transactions", headers=auth_headers(token_a)).json()
    assert any(h["amount_cents"] == -1_000 for h in history)


def test_overdraft_via_http_returns_402(client):
    register(client, "poor-a@test.com")
    b = register(client, "poor-b@test.com")
    token_a = login(client, "poor-a@test.com")

    res = client.post(
        "/wallet/transfer",
        headers=auth_headers(token_a),
        json={
            "to_account_id": b["id"],
            "amount_cents": 999_999_999,
            "idempotency_key": "http-overdraft",
        },
    )
    assert res.status_code == 402


def test_idempotent_replay_via_http_returns_same_transfer(client):
    a = register(client, "idem-a@test.com")
    b = register(client, "idem-b@test.com")
    token_a = login(client, "idem-a@test.com")

    payload = {"to_account_id": b["id"], "amount_cents": 500, "idempotency_key": "http-idem-key"}
    first = client.post("/wallet/transfer", headers=auth_headers(token_a), json=payload)
    second = client.post("/wallet/transfer", headers=auth_headers(token_a), json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]

    me = client.get("/wallet/me", headers=auth_headers(token_a)).json()
    assert me["balance_cents"] == a["balance_cents"] - 500


def test_admin_deposit_requires_valid_key(client):
    a = register(client, "topup@test.com")
    res = client.post(
        "/admin/deposit",
        headers={"x-admin-key": "wrong-key"},
        json={"account_id": a["id"], "amount_cents": 1_000, "idempotency_key": "bad-admin-key"},
    )
    assert res.status_code == 403


def test_admin_deposit_tops_up_balance(client):
    a = register(client, "topup2@test.com")
    res = client.post(
        "/admin/deposit",
        headers={"x-admin-key": settings.ADMIN_API_KEY},
        json={"account_id": a["id"], "amount_cents": 5_000, "idempotency_key": "good-admin-key"},
    )
    assert res.status_code == 200, res.text

    token = login(client, "topup2@test.com")
    me = client.get("/wallet/me", headers=auth_headers(token)).json()
    assert me["balance_cents"] == a["balance_cents"] + 5_000


def test_unauthenticated_wallet_access_rejected(client):
    res = client.get("/wallet/me")
    assert res.status_code == 401
