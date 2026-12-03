from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path
from threading import Barrier
from time import perf_counter
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app import relay, schemas
from app.db import engine, one, run, utc_now
from app.main import app
from app.settings import setting


def check(response, expected=200):
    assert response.status_code == expected, response.text
    return response.json()


def login(client, name, password):
    result = check(client.post("/auth/login", json={"username": name, "password": password}))
    client.headers["X-CSRF-Token"] = result["csrf"]
    return result["user"]


def new_user():
    client = TestClient(app)
    name = "test-" + uuid4().hex[:18]
    password = uuid4().hex
    check(client.post("/auth/register", json={
        "username": name, "email": f"{name}@example.test", "password": password, "nickname": "验收用户",
    }), 201)
    return client, login(client, name, password)


def account(name):
    client = TestClient(app)
    return client, login(client, name, setting("DEMO_PASSWORD"))


def recharge(user, finance, amount):
    order = check(user.post("/me/recharge-orders", json={"amount": amount}), 201)
    path = f"/admin/recharge-orders/{order['id']}/decision"
    data = {"decision": "approved", "reason": "模拟充值核验"}
    assert check(finance.post(path, json=data))["replayed"] is False
    assert check(finance.post(path, json=data))["replayed"] is True
    return order


def issue(client, limit="100"):
    model = next(m for m in check(client.get("/me/models")) if m["code"] == "relay-chat")
    return check(client.post("/me/keys", json={
        "name": "验收用 Key", "credit_limit": limit, "model_ids": [model["id"]], "valid_days": 1,
    }), 201)


def body(length=480, max_tokens=200):
    return {"model": "relay-chat", "messages": [{"role": "user", "content": "a" * length}], "max_tokens": max_tokens}


def call(secret, request_id, payload=None, client=None):
    client = client or TestClient(app)
    return client.post("/v1/chat/completions", headers={"Authorization": f"Bearer {secret}", "X-Request-ID": request_id},
                       json=payload or body())


def balance(client):
    return check(client.get("/me/wallet"))


def primary(mode):
    channel, _ = account("channel")
    model = check(channel.get("/admin/catalog"))["channels"][0]
    keys = ("code", "name", "provider", "endpoint", "priority", "quota_hint", "secret_ref", "status")
    update = {key: model[key] for key in keys}
    check(channel.put(f"/admin/channels/{model['id']}", json={**update, "scenario": mode}))
    return model


def test_mysql_health_and_roles():
    client = TestClient(app)
    health = check(client.get("/health"))
    assert health["database"] == "ai_relay_test"
    assert health["mysql"].startswith("8.4.")
    assert client.get("/").status_code == 200
    assert client.get("/docs").status_code == 200
    with engine.connect() as conn:
        tables = one(conn, """
            SELECT COUNT(*) AS total,SUM(ENGINE='InnoDB') AS innodb
            FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()
        """)
        assert tables["total"] >= 16 and tables["total"] == tables["innodb"]
    user, _ = new_user()
    assert user.get("/admin/users").status_code == 403
    assert user.get("/admin/ledger").status_code == 403
    assert user.post("/me/recharge-orders", json={"amount": "10"}, headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert user.post("/me/recharge-orders", json={"amount": "10"}, headers={"Origin": "https://example.test"}).status_code == 403
    channel, _ = account("channel")
    assert channel.get("/admin/reports?user_id=1").status_code == 403
    assert channel.get("/admin/usage?key_id=1").status_code == 403


def test_funding_metering_replay_isolation_and_refund():
    finance, _ = account("finance")
    user, _ = new_user()
    peer, _ = new_user()
    recharge(user, finance, "10")
    key = issue(user)
    secret = key["api_key"]
    listing = check(user.get("/me/keys"))
    assert "api_key" not in listing[0] and "key_digest" not in listing[0]
    req = uuid4().hex
    result = check(call(secret, req))
    assert result["usage"] == {"prompt_tokens": 120, "completion_tokens": 80, "total_tokens": 200}
    assert result["charge"] == "3.5000"
    assert balance(user)["balance"] == "6.5000"
    assert balance(user)["reserved"] == "0.0000"
    assert check(call(secret, req))["replayed"] is True
    assert call(secret, req, body(479)).status_code == 409
    assert call(issue(user)["api_key"], req).status_code == 409
    assert peer.get(f"/me/usage/{req}").status_code == 404
    assert peer.patch(f"/me/keys/{key['id']}", json={"status": "disabled"}).status_code == 404
    assert [row["kind"] for row in check(user.get("/me/ledger"))] == ["charge", "recharge"]
    refund = f"/admin/usage/{result['id']}/refund"
    assert check(finance.post(refund, json={"reason": "验收退款"}))["amount"] == "3.5000"
    assert check(finance.post(refund, json={"reason": "验收退款"}))["replayed"] is True
    assert balance(user)["balance"] == "10.0000"
    check(user.patch(f"/me/keys/{key['id']}", json={"status": "disabled"}))
    assert call(secret, uuid4().hex).status_code == 401


def test_twenty_concurrent_calls_cannot_overdraw():
    finance, _ = account("finance")
    user, _ = new_user()
    recharge(user, finance, "100")
    key = issue(user)["api_key"]
    barrier = Barrier(20)

    def submit(index):
        barrier.wait(timeout=15)
        return call(key, f"race-{index}", body(2560, 80))

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(submit, range(20)))
    assert sorted(r.status_code for r in results) == [200] * 10 + [402] * 10
    assert all(r.json()["charge"] == "10.0000" for r in results if r.status_code == 200)
    assert balance(user)["balance"] == balance(user)["reserved"] == "0.0000"
    assert len([row for row in check(user.get("/me/ledger")) if row["kind"] == "charge"]) == 10


def test_concurrent_replay_has_one_dispatch_and_charge():
    finance, _ = account("finance")
    user, identity = new_user()
    recharge(user, finance, "10")
    key = issue(user)["api_key"]
    barrier = Barrier(12)

    def submit(_):
        barrier.wait(timeout=15)
        return call(key, "parallel-same-id")

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(submit, range(12)))
    assert all(r.status_code in (200, 202) for r in results)
    assert sum(r.json()["replayed"] is False for r in results) == 1
    with engine.connect() as conn:
        info = one(conn, """
            SELECT COUNT(*) AS total FROM demo_dispatches d JOIN api_requests a ON a.id=d.request_pk
            WHERE a.user_id=:id AND a.request_id='parallel-same-id'
        """, id=identity["id"])
        assert info["total"] == 1
    assert balance(user)["balance"] == "6.5000"


def test_redeem_race_and_adjustment():
    finance, _ = account("finance")
    first, first_id = new_user()
    second, second_id = new_user()
    voucher = check(finance.post("/admin/redeem-codes", json={"amount": "5"}), 201)
    barrier = Barrier(2)

    def try_redeem(client):
        barrier.wait(timeout=15)
        return client.post("/me/redemptions", json={"code": voucher["code"]})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_redeem, [first, second]))
    assert sorted(result.status_code for result in results) == [200, 409]
    winner, identity = (first, first_id) if results[0].status_code == 200 else (second, second_id)
    assert check(winner.post("/me/redemptions", json={"code": voucher["code"]}))["replayed"] is True
    change = f"/admin/users/{identity['id']}/adjustments"
    data = {"event_id": uuid4().hex, "delta": "-1.0000", "reason": "验收调账"}
    assert check(finance.post(change, json=data))["replayed"] is False
    assert check(finance.post(change, json=data))["replayed"] is True
    assert balance(winner)["balance"] == "4.0000"


def test_timeout_review_failure_and_backup_channel():
    finance, _ = account("finance")
    channel, _ = account("channel")
    user, _ = new_user()
    recharge(user, finance, "10")
    key = issue(user)["api_key"]
    selected = primary("timeout")
    try:
        request = check(call(key, "timeout-test"), 202)
        assert request["status"] == "review"
        assert balance(user)["reserved"] == "6.5000"
        path = f"/admin/usage/{request['id']}/resolve"
        assert finance.post(path, json={"action": "charge", "amount": "6.5001", "reason": "超预占"}).status_code == 422
        check(finance.post(path, json={"action": "release", "reason": "模拟上游未确认"}))
        assert balance(user)["reserved"] == "0.0000"
        assert balance(user)["balance"] == "10.0000"
        primary("failure")
        assert check(call(key, "failed-test"), 502)["error"]["code"] == "upstream_failed"
        assert balance(user)["reserved"] == "0.0000"
        fields = ("code", "name", "provider", "endpoint", "priority", "quota_hint", "secret_ref")
        update = {name: selected[name] for name in fields}
        check(channel.put(f"/admin/channels/{selected['id']}", json={**update, "status": "faulted", "scenario": "success"}))
        fallback = check(call(key, "fallback-test"))
        assert fallback["channel_id"] != selected["id"]
    finally:
        fields = ("code", "name", "provider", "endpoint", "priority", "quota_hint", "secret_ref")
        check(channel.put(f"/admin/channels/{selected['id']}", json={
            **{name: selected[name] for name in fields}, "status": "enabled", "scenario": "success",
        }))


def test_recovery_after_dispatch_and_before_dispatch():
    finance, _ = account("finance")
    user, _ = new_user()
    recharge(user, finance, "20")
    secret = issue(user)["api_key"]
    payload = schemas.Completion.model_validate(body())
    dispatched, _, incoming = relay.reserve(secret, "crash-after-send", payload, "127.0.0.1")
    relay.dispatch_mock(dispatched["id"], incoming, payload.max_tokens)
    relay.reserve(secret, "crash-before-send", payload, None)
    assert balance(user)["reserved"] == "13.0000"
    assert relay.recover_pending(0) >= 2
    assert check(user.get("/me/usage/crash-after-send"))["status"] == "settled"
    assert check(user.get("/me/usage/crash-before-send"))["error_code"] == "not_dispatched"
    assert balance(user)["reserved"] == "0.0000"
    assert balance(user)["balance"] == "16.5000"


def test_status_and_audit():
    system, _ = account("admin")
    ordinary, data = new_user()
    key = issue(ordinary)["api_key"]
    path = f"/admin/users/{data['id']}"
    check(system.patch(path, json={"status": "restricted", "reason": "验收受限"}))
    assert call(key, "restricted-test").status_code == 403
    check(system.patch(path, json={"status": "banned", "reason": "验收封禁"}))
    assert ordinary.get("/me").status_code == 401
    check(system.patch(path, json={"status": "active", "reason": "验收解封"}))
    assert ordinary.get("/me").status_code == 200
    assert any(row["reason"] == "验收解封" for row in check(system.get("/admin/audit?limit=10")))


def test_ten_thousand_call_report():
    finance, _ = account("finance")
    user, identity = new_user()
    key = issue(user)
    now = utc_now()
    start = (now + timedelta(hours=8)).date() - timedelta(days=29)
    end = (now + timedelta(hours=8)).date()
    with engine.begin() as conn:
        source = one(conn, """
            SELECT p.id,p.model_id,cm.channel_id FROM group_model_prices p
            JOIN channel_models cm ON cm.model_id=p.model_id
            WHERE p.group_id=:gid ORDER BY p.id,cm.channel_id LIMIT 1
        """, gid=identity["group_id"])
        records = [
            dict(user=identity["id"], key=key["id"], request=f"perf-{i}", digest=bytes(32),
                 model=source["model_id"], channel=source["channel_id"], price=source["id"],
                 created=now - timedelta(days=i % 30))
            for i in range(10000)
        ]
        conn.execute(text("""
            INSERT INTO api_requests(user_id,key_id,request_id,request_digest,model_id,channel_id,price_id,
                 input_price,output_price,multiplier,input_tokens,output_tokens,reserve_amount,status,
                 upstream_status,scenario,created_at,resolved_at)
            VALUES (:user,:key,:request,:digest,:model,:channel,:price,0,0,1,120,80,0,
                 'settled','success','success',:created,:created)
        """), records)
    begin = perf_counter()
    record = check(user.get("/me/usage/perf-9000"))
    detail_seconds = perf_counter() - begin
    assert record["input_tokens"] == 120
    begin = perf_counter()
    result = check(finance.get("/admin/reports", params={"user_id": identity["id"], "start": start, "end": end}))
    report_seconds = perf_counter() - begin
    assert result["totals"]["calls"] == 10000
    assert Decimal(result["totals"]["input_tokens"]) == 1200000
    assert Decimal(result["totals"]["output_tokens"]) == 800000
    assert detail_seconds <= 1
    assert report_seconds <= 3
    destination = Path(".runtime/acceptance-performance.json")
    destination.write_text(json.dumps({
        "rows": 10000, "days": 30, "detail_seconds": round(detail_seconds, 4), "report_seconds": round(report_seconds, 4),
        "measured_utc": datetime.now().astimezone().isoformat(),
    }, indent=2) + "\n", encoding="utf-8", newline="\n")
