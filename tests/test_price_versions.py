from uuid import uuid4

from test_integration import account, body, call, check, issue, new_user, recharge
from app.db import engine, one, run


def test_price_versions_and_key_expiration():
    finance, _ = account("finance")
    channel, _ = account("channel")
    user, identity = new_user()
    recharge(user, finance, "30")
    original = issue(user)
    code = "alt-" + uuid4().hex[:12]
    created = check(channel.post("/admin/models", json={"code": code, "name": "验收备用模型"}), 201)
    model_id = created["id"]
    channel_id = check(channel.get("/admin/catalog"))["channels"][0]["id"]
    check(channel.put(f"/admin/channels/{channel_id}/models/{model_id}", json={"upstream_model": "mock-alt"}))
    pricing = {"group_id": identity["group_id"], "model_id": model_id, "input_price": "0.01",
               "output_price": "0.02", "multiplier": "1.25"}
    first_price = check(finance.post("/admin/prices", json=pricing), 201)
    payload = {**body(), "model": code}
    assert call(original["api_key"], "wrong-model", payload).status_code == 403
    key = check(user.post("/me/keys", json={"name": "新版模型令牌", "credit_limit": "30", "model_ids": [model_id]}), 201)
    old = check(call(key["api_key"], "old-price", payload))
    assert old["charge"] == "3.5000"
    second_price = check(finance.post("/admin/prices", json={**pricing, "multiplier": "2.50"}), 201)
    assert second_price["version"] == first_price["version"] + 1
    new = check(call(key["api_key"], "new-price", payload))
    assert new["charge"] == "7.0000"
    assert check(call(key["api_key"], "old-price", payload))["charge"] == "3.5000"
    with engine.begin() as conn:
        for request, price in [(old["id"], first_price), (new["id"], second_price)]:
            assert one(conn, "SELECT price_id FROM api_requests WHERE id=:id", id=request)["price_id"] == price["id"]
        run(conn, "UPDATE api_keys SET expires_at=UTC_TIMESTAMP(6)-INTERVAL 1 SECOND WHERE id=:id", id=key["id"])
    assert call(key["api_key"], "expired", payload).status_code == 401
    assert any(row["id"] == key["id"] and row["status"] == "expired" for row in check(user.get("/me/keys")))
