from sqlalchemy.exc import IntegrityError

from app import upstream
from app.accounts import audit
from app.db import one, run, transact
from app.errors import RuleError


def save_model(actor, data, model_id=None):
    fields = data.model_dump()

    def save(conn):
        if model_id is None:
            row_id = run(conn, """
                INSERT INTO models(code,name,kind,context_length,active)
                VALUES (:code,:name,:kind,:context_length,:active)
            """, **fields).lastrowid
        else:
            if not one(conn, "SELECT id FROM models WHERE id=:id FOR UPDATE", id=model_id):
                raise RuleError(404, "model_missing", "模型不存在")
            run(conn, """
                UPDATE models SET code=:code,name=:name,kind=:kind,context_length=:context_length,active=:active
                WHERE id=:id
            """, id=model_id, **fields)
            row_id = model_id
        audit(conn, actor, "model.save", "model", row_id)
        return {"id": row_id}

    return unique_save(save, "模型编码已存在")


def save_channel(actor, data, channel_id=None):
    if data.endpoint.startswith("relay://"):
        if data.secret_ref is not None:
            raise RuleError(422, "invalid_secret_reference", "转发渠道的密钥由服务端的上游配置管理")
        profile = data.endpoint.removeprefix("relay://")
        if data.status == "enabled" and profile not in upstream.profiles():
            raise RuleError(422, "upstream_profile_missing", "该上游未配置或密钥尚未就绪")
    fields = data.model_dump()

    def save(conn):
        if channel_id is None:
            row_id = run(conn, """
                INSERT INTO channels(code,name,provider,endpoint,secret_ref,priority,quota_hint,status,scenario)
                VALUES (:code,:name,:provider,:endpoint,:secret_ref,:priority,:quota_hint,:status,:scenario)
            """, **fields).lastrowid
        else:
            if not one(conn, "SELECT id FROM channels WHERE id=:id FOR UPDATE", id=channel_id):
                raise RuleError(404, "channel_missing", "渠道不存在")
            run(conn, """
                UPDATE channels SET code=:code,name=:name,provider=:provider,endpoint=:endpoint,
                    secret_ref=:secret_ref,priority=:priority,quota_hint=:quota_hint,status=:status,scenario=:scenario
                WHERE id=:id
            """, id=channel_id, **fields)
            row_id = channel_id
        audit(conn, actor, "channel.save", "channel", row_id)
        return {"id": row_id}

    return unique_save(save, "渠道编码已存在")


def unique_save(action, message):
    try:
        return transact(action)
    except IntegrityError as exc:
        if exc.orig.args[0] != 1062:
            raise
        raise RuleError(409, "duplicate_code", message) from exc


def save_mapping(actor, channel_id, model_id, data):
    def save(conn):
        if not one(conn, "SELECT id FROM channels WHERE id=:id FOR UPDATE", id=channel_id):
            raise RuleError(404, "channel_missing", "渠道不存在")
        if not one(conn, "SELECT id FROM models WHERE id=:id", id=model_id):
            raise RuleError(404, "model_missing", "模型不存在")
        current = one(conn, """
            SELECT id FROM channel_models WHERE channel_id=:channel AND model_id=:model FOR UPDATE
        """, channel=channel_id, model=model_id)
        if current:
            mapping_id = current["id"]
            run(conn, """
                UPDATE channel_models SET upstream_model=:upstream_model,active=:active WHERE id=:id
            """, id=mapping_id, **data.model_dump())
        else:
            mapping_id = run(conn, """
                INSERT INTO channel_models(channel_id,model_id,upstream_model,active)
                VALUES (:channel,:model,:upstream_model,:active)
            """, channel=channel_id, model=model_id, **data.model_dump()).lastrowid
        audit(conn, actor, "mapping.save", "mapping", mapping_id)
        return {"id": mapping_id}

    return transact(save)


def publish_price(actor, data):
    def publish(conn):
        if not one(conn, "SELECT id FROM user_groups WHERE id=:id FOR UPDATE", id=data.group_id):
            raise RuleError(404, "group_missing", "分组不存在")
        if not one(conn, "SELECT id FROM models WHERE id=:id", id=data.model_id):
            raise RuleError(404, "model_missing", "模型不存在")
        row = one(conn, """
            SELECT COALESCE(MAX(version),0)+1 AS version FROM group_model_prices
            WHERE group_id=:group_id AND model_id=:model_id
        """, group_id=data.group_id, model_id=data.model_id)
        price_id = run(conn, """
            INSERT INTO group_model_prices(group_id,model_id,version,allowed,input_price,output_price,multiplier)
            VALUES (:group_id,:model_id,:version,:allowed,:input_price,:output_price,:multiplier)
        """, version=row["version"], **data.model_dump()).lastrowid
        audit(conn, actor, "price.publish", "price", price_id)
        return {"id": price_id, "version": row["version"]}

    return transact(publish)


def save_user(actor, user_id, data):
    updates = data.model_dump(exclude={"reason"}, exclude_none=True)
    if not updates:
        raise RuleError(422, "no_user_change", "至少填写一项修改")
    if actor == user_id and ("role_id" in updates or "status" in updates):
        raise RuleError(409, "self_protection", "不能修改自己的角色或账号状态")

    def save(conn):
        if not one(conn, "SELECT id FROM users WHERE id=:id FOR UPDATE", id=user_id):
            raise RuleError(404, "user_missing", "用户不存在")
        if data.role_id and not one(conn, "SELECT id FROM roles WHERE id=:id", id=data.role_id):
            raise RuleError(404, "role_missing", "角色不存在")
        if data.group_id and not one(conn, "SELECT id FROM user_groups WHERE id=:id", id=data.group_id):
            raise RuleError(404, "group_missing", "分组不存在")
        assignments = ", ".join(f"{key}=:{key}" for key in updates)
        run(conn, f"UPDATE users SET {assignments} WHERE id=:id", id=user_id, **updates)
        audit(conn, actor, "user.update", "user", user_id, data.reason)
        return {"id": user_id, **updates}

    return transact(save)


def save_group(actor, group_id, data):
    def save(conn):
        if not one(conn, "SELECT id FROM user_groups WHERE id=:id FOR UPDATE", id=group_id):
            raise RuleError(404, "group_missing", "分组不存在")
        run(conn, """
            UPDATE user_groups SET active=:active,max_balance=:max_balance WHERE id=:id
        """, id=group_id, active=data.active, max_balance=data.max_balance)
        audit(conn, actor, "group.update", "group", group_id, data.reason)
        return {"id": group_id, "active": data.active, "max_balance": data.max_balance}

    return transact(save)
