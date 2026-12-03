import argparse

from sqlalchemy import create_engine

from app.db import one, run
from app.security import password_hash
from app.settings import ROOT, database_url, setting

ROLES = {"user": "普通用户", "channel_admin": "渠道管理员",
         "finance": "财务管理员", "sysadmin": "系统管理员"}
GROUPS = {
    "normal": ("普通", "10000.0000", "1.250000"),
    "vip": ("VIP", "50000.0000", "1.000000"),
    "internal": ("内部", "100000.0000", "0.800000"),
}
ACCOUNTS = {
    "demo": ("演示用户", "user", "normal"),
    "demo2": ("第二位用户", "user", "normal"),
    "channel": ("渠道管理员", "channel_admin", "internal"),
    "finance": ("财务管理员", "finance", "internal"),
    "admin": ("系统管理员", "sysadmin", "internal"),
}


def seed(write_credentials=False):
    engine = create_engine(database_url(migration=True))
    password = setting("DEMO_PASSWORD")
    hashed = password_hash(password)

    with engine.begin() as conn:
        conn.exec_driver_sql("SET time_zone='+00:00'")
        for code, name in ROLES.items():
            if not one(conn, "SELECT id FROM roles WHERE code=:code", code=code):
                run(conn, "INSERT INTO roles(code,name) VALUES (:code,:name)", code=code, name=name)
        for code, (name, maximum, _) in GROUPS.items():
            if not one(conn, "SELECT id FROM user_groups WHERE code=:code", code=code):
                run(conn, "INSERT INTO user_groups(code,name,max_balance) VALUES (:code,:name,:max)",
                    code=code, name=name, max=maximum)
        for username, (nickname, role, group) in ACCOUNTS.items():
            if one(conn, "SELECT id FROM users WHERE username=:name", name=username):
                continue
            user_id = run(conn, """
                INSERT INTO users(username,email,nickname,password_hash,role_id,group_id)
                SELECT :name,:email,:nick,:hash,r.id,g.id FROM roles r JOIN user_groups g
                WHERE r.code=:role AND g.code=:group
            """, name=username, email=f"{username}@example.test", nick=nickname, hash=hashed,
                role=role, group=group).lastrowid
            run(conn, "INSERT INTO wallets(user_id) VALUES (:id)", id=user_id)
        model = one(conn, "SELECT id FROM models WHERE code='relay-chat'")
        model_id = model["id"] if model else run(conn, """
            INSERT INTO models(code,name,kind,context_length) VALUES ('relay-chat','Relay Chat','chat',8192)
        """).lastrowid
        for code, name, priority in [("mock-primary","模拟主渠道",10), ("mock-secondary","模拟备用渠道",20)]:
            channel = one(conn, "SELECT id FROM channels WHERE code=:code", code=code)
            channel_id = channel["id"] if channel else run(conn, """
                INSERT INTO channels(code,name,provider,endpoint,priority)
                VALUES (:code,:name,'mock',:endpoint,:priority)
            """, code=code, name=name, endpoint=f"mock://{code}", priority=priority).lastrowid
            if not one(conn, "SELECT id FROM channel_models WHERE channel_id=:cid AND model_id=:mid",
                       cid=channel_id, mid=model_id):
                run(conn, """
                    INSERT INTO channel_models(channel_id,model_id,upstream_model)
                    VALUES (:cid,:mid,'mock-chat')
                """, cid=channel_id, mid=model_id)
        for code, (_, _, multiplier) in GROUPS.items():
            group_id = one(conn, "SELECT id FROM user_groups WHERE code=:code", code=code)["id"]
            if not one(conn, "SELECT id FROM group_model_prices WHERE group_id=:gid AND model_id=:mid",
                       gid=group_id, mid=model_id):
                run(conn, """
                    INSERT INTO group_model_prices(group_id,model_id,version,allowed,input_price,output_price,multiplier)
                    VALUES (:gid,:mid,1,1,0.01000000,0.02000000,:rate)
                """, gid=group_id, mid=model_id, rate=multiplier)
    engine.dispose()
    if write_credentials:
        target = ROOT / "docs" / "local-accounts.txt"
        target.parent.mkdir(exist_ok=True)
        with target.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write("本机课程演示账号\n\n")
            for username, (_, role, _) in ACCOUNTS.items():
                handle.write(f"{username}  {ROLES[role]}\n")
            handle.write(f"演示初始密码 {password}\n")
    print("Seeded demo roles, users, channels and prices")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-credentials", action="store_true")
    seed(not parser.parse_args().no_credentials)
