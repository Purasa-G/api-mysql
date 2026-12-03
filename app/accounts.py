from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from app.db import engine, many, one, run, transact, utc_now
from app.errors import RuleError
from app.security import new_token, password_hash, password_matches

USER_VIEW = """
SELECT u.id, u.username, u.email, u.nickname, u.phone, u.status, u.group_id,
       u.role_id, r.code AS role, g.name AS group_name, g.active AS group_active
FROM users u JOIN roles r ON r.id=u.role_id JOIN user_groups g ON g.id=u.group_id
"""
MODEL_RIGHTS = """
SELECT m.id, m.code, m.name, m.kind, m.context_length, p.input_price, p.output_price, p.multiplier
FROM group_model_prices p JOIN models m ON m.id=p.model_id
WHERE p.group_id=:group_id AND p.allowed=1 AND m.active=1
AND p.version=(SELECT MAX(newer.version) FROM group_model_prices newer
               WHERE newer.group_id=p.group_id AND newer.model_id=p.model_id)
"""


def audit(conn, actor, action, kind, object_id, reason=""):
    run(conn, """
        INSERT INTO operation_logs(actor_id, action, object_type, object_id, reason)
        VALUES (:actor, :action, :kind, :object_id, :reason)
    """, actor=actor, action=action, kind=kind, object_id=object_id, reason=reason)


def profile(user_id):
    with engine.connect() as conn:
        return one(conn, USER_VIEW + " WHERE u.id=:id", id=user_id)


def register(data):
    hashed = password_hash(data.password)

    def insert(conn):
        role = one(conn, "SELECT id FROM roles WHERE code='user'")
        group = one(conn, "SELECT id FROM user_groups WHERE code='normal' AND active=1")
        if not role or not group:
            raise RuleError(503, "registration_closed", "注册暂不可用")
        user_id = run(conn, """
            INSERT INTO users(username, email, password_hash, nickname, role_id, group_id)
            VALUES (:name, :email, :password, :nickname, :role, :group_id)
        """, name=data.username, email=data.email.lower(), password=hashed,
            nickname=data.nickname, role=role["id"], group_id=group["id"]).lastrowid
        run(conn, "INSERT INTO wallets(user_id) VALUES (:id)", id=user_id)
        return {"id": user_id, "username": data.username}

    try:
        return transact(insert)
    except IntegrityError as exc:
        if exc.orig.args[0] != 1062:
            raise
        raise RuleError(409, "duplicate_account", "账号或邮箱已被使用") from exc


def login(data):
    with engine.connect() as conn:
        row = one(conn, "SELECT id,password_hash,status FROM users WHERE username=:name", name=data.username)
    if not password_matches(row["password_hash"] if row else None, data.password):
        raise RuleError(401, "login_failed", "账号或密码错误")
    if row["status"] == "banned":
        raise RuleError(403, "account_banned", "该账号已封禁")
    with engine.begin() as conn:
        run(conn, "UPDATE users SET last_login_at=UTC_TIMESTAMP(6) WHERE id=:id", id=row["id"])
    return profile(row["id"])


def update_profile(user_id, data):
    with engine.begin() as conn:
        run(conn, "UPDATE users SET nickname=:nickname,phone=:phone WHERE id=:id",
            id=user_id, **data.model_dump())
    return profile(user_id)


def available_models(conn, group_id):
    return many(conn, MODEL_RIGHTS + " ORDER BY m.name,m.id", group_id=group_id)


def issue_key(user_id, data):
    raw, prefix, digest = new_token("relay")
    expiry = utc_now() + timedelta(days=data.valid_days)

    def insert(conn):
        user = one(conn, "SELECT id,group_id,status FROM users WHERE id=:id FOR UPDATE", id=user_id)
        if not user or user["status"] != "active":
            raise RuleError(403, "account_restricted", "账号状态不允许签发令牌")
        group = one(conn, "SELECT active FROM user_groups WHERE id=:id FOR SHARE", id=user["group_id"])
        if not group["active"]:
            raise RuleError(403, "group_disabled", "分组已停用")
        allowed = {m["id"] for m in available_models(conn, user["group_id"])}
        models = set(data.model_ids)
        if not models <= allowed:
            raise RuleError(422, "model_not_allowed", "所选模型超出分组权限")
        key_id = run(conn, """
            INSERT INTO api_keys(user_id,name,key_prefix,key_digest,credit_limit,expires_at)
            VALUES (:id,:name,:prefix,:digest,:credit_limit,:expiry)
        """, id=user_id, name=data.name, prefix=prefix, digest=digest,
            credit_limit=data.credit_limit, expiry=expiry).lastrowid
        for model_id in sorted(models):
            run(conn, "INSERT INTO api_key_models(key_id,model_id) VALUES (:key,:model)", key=key_id, model=model_id)
        audit(conn, user_id, "key.issue", "api_key", key_id)
        return {"id": key_id, "api_key": raw, "prefix": prefix, "expires_at": expiry}

    return transact(insert)


def disable_key(actor_id, key_id, reason, *, owner=None):
    def disable(conn):
        query = "SELECT id,status FROM api_keys WHERE id=:id"
        params = {"id": key_id}
        if owner is not None:
            query += " AND user_id=:owner"
            params["owner"] = owner
        key = one(conn, query + " FOR UPDATE", **params)
        if not key:
            raise RuleError(404, "key_missing", "令牌不存在")
        if key["status"] == "enabled":
            run(conn, "UPDATE api_keys SET status='disabled' WHERE id=:id", id=key_id)
            audit(conn, actor_id, "key.disable", "api_key", key_id, reason)
        return {"id": key_id, "status": "disabled"}

    return transact(disable)
