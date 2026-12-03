from uuid import uuid4

from app.accounts import audit
from app.db import one, run, transact
from app.errors import RuleError
from app.security import new_token, token_digest


def lock_wallet(conn, user_id, *, active=False):
    user = one(conn, """
        SELECT id,group_id,status FROM users WHERE id=:id FOR UPDATE
    """, id=user_id)
    if not user:
        raise RuleError(404, "user_missing", "用户不存在")
    if active and user["status"] != "active":
        raise RuleError(403, "account_restricted", "账号状态不允许此操作")
    wallet = one(conn, "SELECT * FROM wallets WHERE user_id=:id FOR UPDATE", id=user_id)
    if not wallet:
        raise RuntimeError("账户缺少额度钱包")
    return user, wallet


def book_balance(wallet):
    return wallet["credited"] - wallet["spent"]


def available(wallet):
    return book_balance(wallet) - wallet["reserved"]


def write_ledger(conn, wallet, event, kind, delta, *, actor=None, request_pk=None, note=""):
    before = book_balance(wallet)
    return run(conn, """
        INSERT INTO quota_ledger(user_id,event_key,kind,delta,balance_before,balance_after,
                                 request_pk,operator_id,note)
        VALUES (:user,:event,:kind,:delta,:before,:after,:request_pk,:actor,:note)
    """, user=wallet["user_id"], event=event, kind=kind, delta=delta, before=before,
        after=before + delta, request_pk=request_pk, actor=actor, note=note).lastrowid


def change_credit(conn, user, wallet, delta):
    if delta > 0:
        group = one(conn, "SELECT max_balance FROM user_groups WHERE id=:id FOR SHARE", id=user["group_id"])
        if book_balance(wallet) + delta > group["max_balance"]:
            raise RuleError(409, "group_balance_limit", "操作后余额将超过分组上限")
    if available(wallet) + delta < 0:
        raise RuleError(409, "insufficient_balance", "可用额度不足")
    run(conn, "UPDATE wallets SET credited=credited+:delta WHERE user_id=:id", delta=delta, id=user["id"])


def create_order(user_id, amount):
    number = uuid4().hex

    def create(conn):
        lock_wallet(conn, user_id, active=True)
        order_id = run(conn, """
            INSERT INTO recharge_orders(order_no,user_id,amount) VALUES (:num,:user,:amount)
        """, num=number, user=user_id, amount=amount).lastrowid
        return {"id": order_id, "order_no": number, "status": "pending", "amount": amount}

    return transact(create)


def decide_order(actor, order_id, data):
    def decide(conn):
        source = one(conn, "SELECT user_id FROM recharge_orders WHERE id=:id", id=order_id)
        if not source:
            raise RuleError(404, "order_missing", "充值订单不存在")
        user, wallet = lock_wallet(conn, source["user_id"])
        order = one(conn, "SELECT * FROM recharge_orders WHERE id=:id FOR UPDATE", id=order_id)
        if order["status"] == data.decision:
            return {"id": order_id, "status": order["status"], "replayed": True}
        if order["status"] != "pending":
            raise RuleError(409, "order_processed", "订单已经处理")
        if data.decision == "approved":
            change_credit(conn, user, wallet, order["amount"])
            write_ledger(conn, wallet, f"recharge:{order_id}", "recharge", order["amount"],
                         actor=actor, note=data.reason)
        run(conn, """
            UPDATE recharge_orders SET status=:status,operator_id=:actor,processed_at=UTC_TIMESTAMP(6)
            WHERE id=:id
        """, status=data.decision, actor=actor, id=order_id)
        audit(conn, actor, f"order.{data.decision}", "order", order_id, data.reason)
        return {"id": order_id, "status": data.decision, "replayed": False}

    return transact(decide)


def create_code(actor, amount):
    raw, prefix, digest = new_token("credit")

    def create(conn):
        code_id = run(conn, """
            INSERT INTO redeem_codes(digest,code_prefix,amount,created_by)
            VALUES (:digest,:prefix,:amount,:actor)
        """, digest=digest, prefix=prefix, amount=amount, actor=actor).lastrowid
        audit(conn, actor, "code.issue", "redeem_code", code_id)
        return {"id": code_id, "code": raw, "amount": amount}

    return transact(create)


def redeem(user_id, raw):
    digest = token_digest(raw)

    def apply(conn):
        user, wallet = lock_wallet(conn, user_id, active=True)
        code = one(conn, "SELECT * FROM redeem_codes WHERE digest=:val FOR UPDATE", val=digest)
        if not code:
            raise RuleError(404, "code_missing", "兑换码无效")
        if code["redeemed_by"] == user_id:
            return {"amount": code["amount"], "replayed": True}
        if code["redeemed_by"] is not None:
            raise RuleError(409, "code_used", "兑换码已使用")
        change_credit(conn, user, wallet, code["amount"])
        run(conn, """
            UPDATE redeem_codes SET redeemed_by=:user,redeemed_at=UTC_TIMESTAMP(6) WHERE id=:id
        """, user=user_id, id=code["id"])
        write_ledger(conn, wallet, f"redeem:{code['id']}", "redeem", code["amount"], actor=user_id)
        return {"amount": code["amount"], "replayed": False}

    return transact(apply)


def adjust(actor, user_id, data):
    event = f"adjust:{user_id}:{data.event_id}"

    def apply(conn):
        user, wallet = lock_wallet(conn, user_id)
        previous = one(conn, "SELECT id,delta,note FROM quota_ledger WHERE event_key=:event", event=event)
        if previous:
            if previous["delta"] != data.delta or previous["note"] != data.reason:
                raise RuleError(409, "adjustment_conflict", "调账单号对应不同内容")
            return {"id": previous["id"], "replayed": True}
        change_credit(conn, user, wallet, data.delta)
        entry = write_ledger(conn, wallet, event, "adjust", data.delta, actor=actor, note=data.reason)
        audit(conn, actor, "wallet.adjust", "wallet", user_id, data.reason)
        return {"id": entry, "replayed": False}

    return transact(apply)


def refund(actor, request_pk, reason):
    def apply(conn):
        source = one(conn, "SELECT user_id,key_id FROM api_requests WHERE id=:id", id=request_pk)
        if not source:
            raise RuleError(404, "request_missing", "调用记录不存在")
        _, wallet = lock_wallet(conn, source["user_id"])
        run(conn, "SELECT id FROM api_keys WHERE id=:id FOR UPDATE", id=source["key_id"])
        record = one(conn, "SELECT * FROM api_requests WHERE id=:id FOR UPDATE", id=request_pk)
        if record["status"] != "settled" or record["charge"] <= 0:
            raise RuleError(409, "no_charge", "该调用没有可退款的扣费")
        event = f"refund:{request_pk}"
        existing = one(conn, "SELECT id FROM quota_ledger WHERE event_key=:event", event=event)
        if existing:
            return {"id": existing["id"], "replayed": True}
        amount = record["charge"]
        run(conn, "UPDATE wallets SET spent=spent-:amount WHERE user_id=:id",
            amount=amount, id=source["user_id"])
        run(conn, "UPDATE api_keys SET spent=spent-:amount WHERE id=:id",
            amount=amount, id=source["key_id"])
        entry = write_ledger(conn, wallet, event, "refund", amount, actor=actor,
                             request_pk=request_pk, note=reason)
        audit(conn, actor, "wallet.refund", "api_request", request_pk, reason)
        return {"id": entry, "amount": amount, "replayed": False}

    return transact(apply)
