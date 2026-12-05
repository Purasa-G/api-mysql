from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, localcontext

from app.accounts import audit
from app.credits import available, lock_wallet, write_ledger
from app.db import engine, many, one, run, transact, utc_now
from app.errors import RuleError
from app.security import payload_digest, token_digest
from app import upstream

UNIT = Decimal("0.0001")
CONCLUSIVE = {"settled", "failed"}


def cost(count_in, count_out, pricing):
    with localcontext() as context:
        context.prec = 48
        subtotal = count_in * pricing["input_price"] + count_out * pricing["output_price"]
        return (subtotal * pricing["multiplier"]).quantize(UNIT, rounding=ROUND_CEILING)


def record_view(row):
    return {
        key: row[key] for key in (
            "id", "request_id", "model_id", "channel_id", "status", "upstream_status",
            "input_tokens", "output_tokens", "charge", "error_code", "created_at",
        )
    }


def reserve(secret, request_id, payload, address, protocol="chat"):
    digest = token_digest(secret)
    body = payload.model_dump(mode="json", exclude_none=True)
    if not payload.stream:
        body.pop("stream")
    request_digest = payload_digest(body)
    inputs = payload.input_texts()
    input_bytes = sum(len(value.encode("utf-8")) for value in inputs)
    output_limit = payload.output_limit
    configured = upstream.profiles()

    def claim(conn):
        source = one(conn, "SELECT id,user_id FROM api_keys WHERE key_digest=:digest", digest=digest)
        if not source:
            raise RuleError(401, "invalid_api_key", "API Key 无效")
        user, wallet = lock_wallet(conn, source["user_id"], active=True)
        key = one(conn, "SELECT * FROM api_keys WHERE id=:id FOR UPDATE", id=source["id"])
        if key["status"] != "enabled" or key["expires_at"] <= utc_now():
            raise RuleError(401, "inactive_api_key", "API Key 已停用或过期")
        group = one(conn, "SELECT active FROM user_groups WHERE id=:id FOR SHARE", id=user["group_id"])
        if not group["active"]:
            raise RuleError(403, "group_disabled", "分组已停用")
        existing = one(conn, """
            SELECT * FROM api_requests WHERE user_id=:user AND request_id=:request FOR UPDATE
        """, user=user["id"], request=request_id)
        if existing:
            if existing["key_id"] != key["id"] or existing["request_digest"] != request_digest:
                raise RuleError(409, "request_conflict", "请求编号对应不同令牌或请求内容")
            return existing, False, 0
        pricing = one(conn, """
            SELECT p.*,m.context_length FROM group_model_prices p
            JOIN models m ON m.id=p.model_id
            JOIN api_key_models km ON km.model_id=m.id AND km.key_id=:key
            WHERE m.code=:model AND m.kind='chat' AND m.active=1 AND p.group_id=:group_id
            ORDER BY p.version DESC LIMIT 1
        """, model=payload.model, key=key["id"], group_id=user["group_id"])
        if not pricing or not pricing["allowed"]:
            raise RuleError(403, "model_not_allowed", "令牌或分组无权调用该模型")
        candidates = many(conn, """
            SELECT c.id,c.scenario,c.endpoint,cm.upstream_model
            FROM channel_models cm JOIN channels c ON c.id=cm.channel_id
            WHERE cm.model_id=:model AND cm.active=1 AND c.status='enabled'
            ORDER BY c.priority,c.id
        """, model=pricing["model_id"])
        channel = next((row for row in candidates
                        if protocol in upstream.route_protocols(row["endpoint"], configured)), None)
        if not channel:
            raise RuleError(503, "channel_unavailable", "暂无可用渠道")
        profile = configured.get(channel["endpoint"].removeprefix("relay://"))
        mode = "upstream" if profile else "mock"
        incoming = (input_bytes + 16 * (len(inputs) + 1)) if profile else max(1, (input_bytes + 3) // 4)
        if incoming + output_limit > pricing["context_length"]:
            raise RuleError(422, "context_limit", "输入和最大输出超过模型上下文")
        amount = cost(incoming, output_limit, pricing)
        if amount > available(wallet) or amount > key["credit_limit"] - key["spent"] - key["reserved"]:
            raise RuleError(402, "insufficient_balance", "钱包或令牌额度不足")
        pk = run(conn, """
            INSERT INTO api_requests(user_id,key_id,request_id,request_digest,model_id,channel_id,
                price_id,input_price,output_price,multiplier,reserve_amount,scenario,ip_address,dispatch_mode)
            VALUES (:user,:key,:request,:digest,:model,:channel,:price,:input,:output,:multiple,:amount,:scenario,:address,:mode)
        """, user=user["id"], key=key["id"], request=request_id, digest=request_digest,
            model=pricing["model_id"], channel=channel["id"], price=pricing["id"],
            input=pricing["input_price"], output=pricing["output_price"], multiple=pricing["multiplier"],
            amount=amount, scenario=channel["scenario"], address=address, mode=mode).lastrowid
        run(conn, "UPDATE wallets SET reserved=reserved+:amount WHERE user_id=:id", amount=amount, id=user["id"])
        run(conn, """
            UPDATE api_keys SET reserved=reserved+:amount,last_used_at=UTC_TIMESTAMP(6) WHERE id=:id
        """, amount=amount, id=key["id"])
        record = one(conn, "SELECT * FROM api_requests WHERE id=:id", id=pk)
        return {**record, "profile": profile, "upstream_model": channel["upstream_model"]}, True, incoming

    return transact(claim)


def dispatch_mock(request_pk, incoming, max_tokens):
    def dispatch(conn):
        record = one(conn, "SELECT status,scenario FROM api_requests WHERE id=:id FOR UPDATE", id=request_pk)
        if record["status"] != "reserved":
            return
        scenario = record["scenario"]
        upstream_status = {"failure": "failure", "timeout": "unknown"}.get(scenario, "success")
        output = min(max_tokens, 80)
        if scenario == "overrun":
            output = max_tokens + 1
        if scenario in {"failure", "timeout", "missing_usage"}:
            incoming_value = output = None
        else:
            incoming_value = incoming
        run(conn, """
            INSERT INTO demo_dispatches(request_pk,status,input_tokens,output_tokens)
            VALUES (:id,:status,:incoming,:output)
        """, id=request_pk, status=upstream_status, incoming=incoming_value, output=output)
        run(conn, "UPDATE api_requests SET status='dispatching' WHERE id=:id", id=request_pk)

    transact(dispatch)


def begin_upstream(request_pk):
    def mark(conn):
        row = one(conn, "SELECT status FROM api_requests WHERE id=:id FOR UPDATE", id=request_pk)
        if row["status"] != "reserved":
            raise RuleError(409, "request_inactive", "该请求已结束，请使用新的请求编号")
        run(conn, """
            INSERT INTO upstream_dispatches(request_pk,status,expires_at) VALUES (:id,'in_flight',:expires)
        """, id=request_pk, expires=utc_now() + timedelta(seconds=upstream.TIMEOUT + 30))
        run(conn, "UPDATE api_requests SET status='dispatching' WHERE id=:id", id=request_pk)

    transact(mark)


def finish_upstream(request_pk, outcome):
    incoming, outgoing = outcome.usage or (None, None)
    with engine.begin() as conn:
        run(conn, """
            UPDATE upstream_dispatches
            SET status=:status,input_tokens=:incoming,output_tokens=:outgoing,error_code=:code,created_at=UTC_TIMESTAMP(6)
            WHERE request_pk=:id AND status='in_flight'
        """, id=request_pk, status=outcome.status, incoming=incoming, outgoing=outgoing, code=outcome.error_code)
    return settle(request_pk)


def finish(conn, row, wallet, *, success, amount=Decimal(0), code=None, actor=None, reason=""):
    reserved = row["reserve_amount"]
    run(conn, """
        UPDATE wallets SET reserved=reserved-:reserved,spent=spent+:amount WHERE user_id=:id
    """, reserved=reserved, amount=amount, id=row["user_id"])
    run(conn, """
        UPDATE api_keys SET reserved=reserved-:reserved,spent=spent+:amount WHERE id=:id
    """, reserved=reserved, amount=amount, id=row["key_id"])
    if success:
        write_ledger(conn, wallet, f"charge:{row['id']}", "charge", -amount, actor=actor,
                     request_pk=row["id"], note=reason)
    run(conn, """
        UPDATE api_requests SET charge=:amount,status=:status,error_code=:code,
            resolved_at=UTC_TIMESTAMP(6) WHERE id=:id
    """, amount=amount, status="settled" if success else "failed", code=code, id=row["id"])


def settle(request_pk, *, stale_before=None, manual=None, actor=None):
    def apply(conn):
        source = one(conn, "SELECT user_id,key_id FROM api_requests WHERE id=:id", id=request_pk)
        if not source:
            raise RuleError(404, "request_missing", "调用记录不存在")
        _, wallet = lock_wallet(conn, source["user_id"])
        run(conn, "SELECT id FROM api_keys WHERE id=:id FOR UPDATE", id=source["key_id"])
        row = one(conn, "SELECT * FROM api_requests WHERE id=:id FOR UPDATE", id=request_pk)
        if row["status"] in CONCLUSIVE:
            if manual:
                raise RuleError(409, "request_resolved", "请求已经结算")
            return record_view(row)
        if row["dispatch_mode"] == "upstream":
            outcome = one(conn, "SELECT * FROM upstream_dispatches WHERE request_pk=:id FOR UPDATE", id=request_pk)
            if outcome and outcome["status"] == "in_flight":
                if stale_before is None or outcome["expires_at"] > utc_now():
                    return record_view(row)
                run(conn, """
                    UPDATE upstream_dispatches SET status='unknown',error_code='upstream_interrupted',
                        created_at=UTC_TIMESTAMP(6) WHERE request_pk=:id
                """, id=request_pk)
                outcome.update(status="unknown", error_code="upstream_interrupted", created_at=utc_now())
        else:
            outcome = one(conn, "SELECT * FROM demo_dispatches WHERE request_pk=:id", id=request_pk)
        if manual:
            if row["status"] != "review":
                raise RuleError(409, "review_required", "请求需进入待核对状态")
            if manual.action == "charge" and manual.amount > row["reserve_amount"]:
                raise RuleError(422, "reserve_exceeded", "扣费金额不得超出预占")
            finish(conn, row, wallet, success=manual.action == "charge", amount=manual.amount or Decimal(0),
                   code=None if manual.action == "charge" else "review_released", actor=actor, reason=manual.reason)
            audit(conn, actor, f"request.{manual.action}", "api_request", request_pk, manual.reason)
        elif outcome is None:
            if stale_before is not None and row["created_at"] <= stale_before:
                finish(conn, row, wallet, success=False, code="not_dispatched")
        else:
            status, inp, out = outcome["status"], outcome["input_tokens"], outcome["output_tokens"]
            latency = max(0, round((outcome["created_at"] - row["created_at"]).total_seconds() * 1000))
            run(conn, """
                UPDATE api_requests SET input_tokens=:inp,output_tokens=:out,upstream_status=:status,
                    latency_ms=:latency WHERE id=:id
            """, inp=inp, out=out, status=None if status == "unknown" else status, latency=latency, id=request_pk)
            if status == "failure":
                finish(conn, row, wallet, success=False, code=outcome.get("error_code") or "upstream_failed")
            else:
                amount = cost(inp, out, row) if inp is not None and out is not None else None
                if status == "unknown" or amount is None or amount > row["reserve_amount"]:
                    code = outcome.get("error_code") or (
                        "upstream_timeout" if status == "unknown" else "usage_missing" if amount is None else "usage_overrun"
                    )
                    run(conn, "UPDATE api_requests SET status='review',error_code=:code WHERE id=:id",
                        code=code, id=request_pk)
                else:
                    finish(conn, row, wallet, success=True, amount=amount)
        return record_view(one(conn, "SELECT * FROM api_requests WHERE id=:id", id=request_pk))

    return transact(apply)


def recover_pending(age_seconds):
    cutoff = utc_now() - timedelta(seconds=age_seconds)
    with engine.connect() as conn:
        rows = many(conn, """
            SELECT a.id FROM api_requests a LEFT JOIN upstream_dispatches d ON d.request_pk=a.id
            WHERE a.status IN ('reserved','dispatching') AND a.created_at<=:cutoff
              AND (d.status IS NULL OR d.status<>'in_flight' OR d.expires_at<=UTC_TIMESTAMP(6))
            ORDER BY a.created_at,a.id LIMIT 100
        """, cutoff=cutoff)
    for row in rows:
        settle(row["id"], stale_before=cutoff)
    return len(rows)


def complete_mock(record, created, incoming, output_limit):
    if not created:
        return {**record_view(record), "replayed": True}
    dispatch_mock(record["id"], incoming, output_limit)
    return {**settle(record["id"]), "replayed": False}
