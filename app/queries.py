from datetime import datetime, time, timedelta, timezone

from app import upstream
from app.accounts import MODEL_RIGHTS, USER_VIEW, available_models
from app.db import engine, many, one
from app.errors import RuleError
from app.security import token_digest

CHINA = timezone(timedelta(hours=8))


def wallet(user_id):
    with engine.connect() as conn:
        return one(conn, """
            SELECT credited,spent,reserved,credited-spent AS balance,credited-spent-reserved AS available
            FROM wallets WHERE user_id=:id
        """, id=user_id)


def keys(user_id):
    with engine.connect() as conn:
        rows = many(conn, """
            SELECT id,name,key_prefix,credit_limit,spent,reserved,expires_at,created_at,last_used_at,
                   CASE WHEN status='enabled' AND expires_at<=UTC_TIMESTAMP(6) THEN 'expired' ELSE status END AS status
            FROM api_keys WHERE user_id=:id ORDER BY id DESC LIMIT 100
        """, id=user_id)
        model_rows = many(conn, """
            SELECT km.key_id,m.id,m.name FROM api_key_models km
            JOIN api_keys k ON k.id=km.key_id JOIN models m ON m.id=km.model_id WHERE k.user_id=:id
        """, id=user_id)
        by_key = {}
        for model in model_rows:
            by_key.setdefault(model["key_id"], []).append({"id": model["id"], "name": model["name"]})
        for key in rows:
            key["models"] = by_key.get(key["id"], [])
        return rows


def user_models(user):
    with engine.connect() as conn:
        return available_models(conn, user["group_id"]) if user["group_active"] else []


def available_routes(conn):
    configured = upstream.profiles()
    rows = many(conn, """
        SELECT cm.model_id,c.endpoint FROM channel_models cm JOIN channels c ON c.id=cm.channel_id
        WHERE cm.active=1 AND c.status='enabled'
        ORDER BY c.priority,c.id
    """)
    routes = {}
    for row in rows:
        protocols = upstream.route_protocols(row["endpoint"], configured)
        if protocols:
            mode = "mock" if row["endpoint"].startswith("mock://") else "upstream"
            model_routes = routes.setdefault(row["model_id"], {})
            for protocol in protocols:
                model_routes.setdefault(protocol, mode)
    return routes


def public_models():
    with engine.connect() as conn:
        routes = available_routes(conn)
        rows = many(conn, """
            SELECT m.id,m.code,m.name,m.context_length,g.code AS group_code,g.name AS group_name,
                   p.input_price,p.output_price,p.multiplier
            FROM group_model_prices p JOIN models m ON m.id=p.model_id
            JOIN user_groups g ON g.id=p.group_id
            WHERE m.active=1 AND m.kind='chat' AND g.active=1 AND p.allowed=1
              AND p.version=(SELECT MAX(version) FROM group_model_prices
                             WHERE group_id=p.group_id AND model_id=p.model_id)
            ORDER BY m.code,g.id
        """)
    models = {}
    for row in rows:
        if row["id"] not in routes:
            continue
        model = models.setdefault(row["id"], {
            **{field: row[field] for field in ("code", "name", "context_length")},
            "routes": routes[row["id"]], "prices": [],
        })
        model["prices"].append({
            "group_code": row["group_code"], "group_name": row["group_name"],
            "input": format((row["input_price"] * row["multiplier"] * 1_000_000).normalize(), "f"),
            "output": format((row["output_price"] * row["multiplier"] * 1_000_000).normalize(), "f"),
        })
    return list(models.values())


def key_model_codes(secret):
    with engine.connect() as conn:
        key = one(conn, """
            SELECT k.id,k.status,k.expires_at<=UTC_TIMESTAMP(6) AS expired,
                   u.group_id,u.status AS account_status,g.active AS group_active
            FROM api_keys k JOIN users u ON u.id=k.user_id JOIN user_groups g ON g.id=u.group_id
            WHERE k.key_digest=:digest
        """, digest=token_digest(secret))
        if not key or key["status"] != "enabled" or key["expired"]:
            raise RuleError(401, "invalid_api_key", "API Key 无效、已停用或已过期")
        if key["account_status"] != "active" or not key["group_active"]:
            raise RuleError(403, "account_restricted", "当前账号或分组无法使用 API")
        rows = many(conn, MODEL_RIGHTS + """
            AND m.kind='chat' AND EXISTS (
                SELECT 1 FROM api_key_models km WHERE km.key_id=:key AND km.model_id=m.id
            ) ORDER BY m.code
        """, group_id=key["group_id"], key=key["id"])
        routes = available_routes(conn)
    return [model["code"] for model in rows if model["id"] in routes]


def recharge_orders(user_id=None, limit=100, offset=0):
    condition = "" if user_id is None else "WHERE o.user_id=:user"
    with engine.connect() as conn:
        return many(conn, f"""
            SELECT o.id,o.order_no,o.user_id,u.username,o.amount,o.status,o.created_at,o.processed_at
            FROM recharge_orders o JOIN users u ON u.id=o.user_id
            {condition} ORDER BY o.id DESC LIMIT :limit OFFSET :offset
        """, user=user_id, limit=limit, offset=offset)


def ledger(user_id=None, limit=100, offset=0):
    condition = "" if user_id is None else "WHERE l.user_id=:user"
    with engine.connect() as conn:
        return many(conn, f"""
            SELECT l.id,l.user_id,l.kind,l.delta,l.balance_before,l.balance_after,l.note,l.created_at,
                   a.request_id
            FROM quota_ledger l LEFT JOIN api_requests a ON a.id=l.request_pk
            {condition} ORDER BY l.created_at DESC,l.id DESC LIMIT :limit OFFSET :offset
        """, user=user_id, limit=limit, offset=offset)


def bounds(start, end):
    if start and end and end < start:
        raise RuleError(422, "invalid_dates", "结束日期不得早于开始日期")
    def boundary(value):
        return datetime.combine(value, time.min, CHINA).astimezone(timezone.utc).replace(tzinfo=None)
    return (boundary(start) if start else None, boundary(end) + timedelta(days=1) if end else None)


def usage_filters(user_id, key_id, channel_id, model_id, status, start, end):
    lower, upper = bounds(start, end)
    values = {"user_id": user_id, "key_id": key_id, "channel_id": channel_id, "model_id": model_id, "status": status}
    clauses = [f"a.{key}=:{key}" for key, value in values.items() if value is not None]
    if lower:
        clauses.append("a.created_at>=:lower")
    if upper:
        clauses.append("a.created_at<:upper")
    return " AND ".join(clauses) or "1=1", {**values, "lower": lower, "upper": upper}


def usage_detail(user_id, request_id):
    with engine.connect() as conn:
        result = one(conn, """
            SELECT a.id,a.request_id,m.code AS model,a.status,a.input_tokens,a.output_tokens,
                   a.charge,a.latency_ms,a.error_code,a.created_at,a.resolved_at
            FROM api_requests a JOIN models m ON m.id=a.model_id
            WHERE a.user_id=:user AND a.request_id=:request
        """, user=user_id, request=request_id)
    if not result:
        raise RuleError(404, "request_missing", "调用记录不存在")
    return result


def usage(*, user_id=None, key_id=None, channel_id=None, model_id=None, status=None,
          start=None, end=None, limit=100, offset=0, show_ip=False):
    condition, params = usage_filters(user_id, key_id, channel_id, model_id, status, start, end)
    ip = ",a.ip_address" if show_ip else ""
    with engine.connect() as conn:
        return many(conn, f"""
            SELECT a.id,a.user_id,a.key_id,a.channel_id,a.model_id,a.request_id,a.status,a.upstream_status,
                   a.input_tokens,a.output_tokens,a.latency_ms,a.charge,a.reserve_amount,
                   a.error_code,a.created_at,m.code AS model,c.name AS channel{ip}
            FROM api_requests a JOIN models m ON a.model_id=m.id JOIN channels c ON a.channel_id=c.id
            WHERE {condition} ORDER BY a.created_at DESC,a.id DESC LIMIT :limit OFFSET :offset
        """, limit=limit, offset=offset, **params)


def report(*, user_id=None, key_id=None, channel_id=None, model_id=None, status=None, start=None, end=None):
    condition, params = usage_filters(user_id, key_id, channel_id, model_id, status, start, end)
    selection = """
        COUNT(*) AS calls,COALESCE(SUM(a.input_tokens),0) AS input_tokens,
        COALESCE(SUM(a.output_tokens),0) AS output_tokens,COALESCE(SUM(a.charge),0) AS gross_charge,
        COALESCE(SUM(a.upstream_status='success'),0) AS successes,
        COALESCE(SUM(a.upstream_status IS NOT NULL AND a.status IN ('settled','failed','review')),0) AS finished
    """
    with engine.connect() as conn:
        totals = one(conn, f"SELECT {selection} FROM api_requests a WHERE {condition}", **params)
        channels = many(conn, f"""
            SELECT c.id,c.name,{selection} FROM api_requests a JOIN channels c ON c.id=a.channel_id
            WHERE {condition} GROUP BY c.id,c.name ORDER BY calls DESC,c.id
        """, **params)
        ledger_filter = [
            "l.kind IN ('charge','refund')",
            "l.created_at>=:lower" if params["lower"] else "1=1",
            "l.created_at<:upper" if params["upper"] else "1=1",
        ]
        dimensions, _ = usage_filters(user_id, key_id, channel_id, model_id, status, None, None)
        net = one(conn, f"""
            SELECT COALESCE(-SUM(l.delta),0) AS net_charge FROM quota_ledger l
            JOIN api_requests a ON a.id=l.request_pk WHERE {dimensions} AND {' AND '.join(ledger_filter)}
        """, **params)
        for row in [totals, *channels]:
            row["success_rate"] = round(100 * row["successes"] / row["finished"], 2) if row["finished"] else None
        return {"totals": {**totals, **net}, "channels": channels}


def catalog():
    with engine.connect() as conn:
        return {
            "models": many(conn, "SELECT * FROM models ORDER BY id"),
            "channels": many(conn, "SELECT * FROM channels ORDER BY priority,id"),
            "mappings": many(conn, """
                SELECT cm.*,m.code AS model,c.name AS channel FROM channel_models cm
                JOIN models m ON m.id=cm.model_id JOIN channels c ON c.id=cm.channel_id ORDER BY cm.id
            """),
        }


def groups_and_models():
    with engine.connect() as conn:
        return {
            "groups": many(conn, "SELECT * FROM user_groups ORDER BY id"),
            "models": many(conn, "SELECT id,code,name FROM models ORDER BY id"),
            "prices": many(conn, """
                SELECT p.*,g.name AS group_name,m.code AS model FROM group_model_prices p
                JOIN user_groups g ON g.id=p.group_id JOIN models m ON m.id=p.model_id
                ORDER BY p.id DESC LIMIT 100
            """),
        }


def users(limit, offset):
    with engine.connect() as conn:
        return {
            "users": many(conn, USER_VIEW + " ORDER BY u.id DESC LIMIT :limit OFFSET :offset", limit=limit, offset=offset),
            "roles": many(conn, "SELECT * FROM roles ORDER BY id"),
            "groups": many(conn, "SELECT * FROM user_groups ORDER BY id"),
        }


def operation_logs(limit, offset):
    with engine.connect() as conn:
        return many(conn, """
            SELECT o.id,u.username AS actor,o.action,o.object_type,o.object_id,o.reason,o.result,o.created_at
            FROM operation_logs o JOIN users u ON u.id=o.actor_id
            ORDER BY o.created_at DESC,o.id DESC LIMIT :limit OFFSET :offset
        """, limit=limit, offset=offset)
