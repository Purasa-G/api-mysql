import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time

from dotenv import dotenv_values
import pymysql

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
DATABASES = ("ai_relay", "ai_relay_test")
MUTABLE = ("users", "wallets", "user_groups", "models", "channels", "channel_models",
           "api_keys", "recharge_orders", "redeem_codes", "api_requests", "upstream_dispatches")
APPEND_ONLY = ("group_model_prices", "api_key_models", "demo_dispatches",
               "quota_ledger", "operation_logs")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def binary_dir():
    configured = os.getenv("MYSQL_BIN")
    if configured:
        return Path(configured)
    matches = sorted(RUNTIME.glob("mysql-8.4*-winx64/bin/mysqld.exe"))
    if not matches:
        raise SystemExit("请将 MySQL 8.4 Windows ZIP 解压到 .runtime，或设置 MYSQL_BIN")
    return matches[-1].parent


def create_config():
    env = ROOT / ".env"
    if not env.exists():
        settings = dotenv_values(ROOT / ".env.example")
        for name in settings:
            if name.endswith("_PASSWORD") or name.endswith("_SECRET"):
                settings[name] = secrets.token_hex(24)
        settings["MYSQL_BIN"] = binary_dir().as_posix()
        with env.open("x", encoding="utf-8", newline="\n") as handle:
            handle.writelines(f"{key}={value}\n" for key, value in settings.items())
    return dotenv_values(env)


def connect(settings, password, *, wait=False):
    for _ in range(50 if wait else 1):
        try:
            return pymysql.connect(
                host=settings["DB_HOST"], port=int(settings["DB_PORT"]), user="root",
                password=password, autocommit=True, connect_timeout=1,
            )
        except pymysql.err.OperationalError as exc:
            if not wait or exc.args[0] != 2003:
                raise
            time.sleep(0.3)
    raise SystemExit("独立 MySQL 实例未就绪，检查 .runtime/mysql-error.log")


def start(settings):
    RUNTIME.mkdir(exist_ok=True)
    server = Path(settings["MYSQL_BIN"]) / "mysqld.exe"
    if not server.is_file():
        raise SystemExit("找不到 MySQL 8.4 的 mysqld.exe")
    output = subprocess.check_output([str(server), "--version"], text=True)
    if "8.4." not in output:
        raise SystemExit("本项目的本地数据库必须使用 MySQL 8.4")
    data = RUNTIME / "mysql-data"
    secret_file = RUNTIME / "mysql-root.secret"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32), encoding="ascii")
    secret = secret_file.read_text(encoding="ascii").strip()
    options = [
        str(server), "--no-defaults", f"--basedir={server.parent.parent}",
        f"--datadir={data}", f"--log-error={RUNTIME / 'mysql-error.log'}",
    ]
    if not (data / "mysql").exists():
        subprocess.run([*options, "--initialize-insecure"], check=True, creationflags=NO_WINDOW)
    try:
        conn = connect(settings, secret)
        conn.close()
        return secret
    except pymysql.err.OperationalError as exc:
        if exc.args[0] not in (1045, 2003):
            raise
        if exc.args[0] == 2003:
            subprocess.Popen(
                [*options, f"--port={settings['DB_PORT']}", "--bind-address=127.0.0.1",
                 "--mysqlx=0", "--default-time-zone=+00:00", "--max-connections=100",
                 "--innodb-buffer-pool-size=128M", f"--pid-file={RUNTIME / 'mysql.pid'}"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0),
            )
    try:
        conn = connect(settings, secret, wait=True)
        conn.close()
    except pymysql.err.OperationalError as exc:
        if exc.args[0] != 1045:
            raise
        with connect(settings, "", wait=True) as conn, conn.cursor() as cur:
            cur.execute("SELECT @@datadir")
            if Path(cur.fetchone()[0]).resolve() != data.resolve():
                raise SystemExit("端口所指数据库与本项目不符")
            cur.execute("ALTER USER 'root'@'localhost' IDENTIFIED BY %s", (secret,))
    return secret


def configure_accounts(settings, secret, *, table_grants=False):
    users = {
        "relay_app": settings["DB_PASSWORD"],
        "relay_migrator": settings["MIGRATION_DB_PASSWORD"],
        "relay_backup": settings["BACKUP_DB_PASSWORD"],
        "relay_restore": settings["RESTORE_DB_PASSWORD"],
    }
    with connect(settings, secret) as conn, conn.cursor() as cur:
        cur.execute("SELECT @@version,@@datadir")
        version, directory = cur.fetchone()
        if not version.startswith("8.4.") or Path(directory).resolve() != (RUNTIME / "mysql-data").resolve():
            raise SystemExit("检测到其他数据库实例")
        for schema in (*DATABASES, "ai_relay_restore"):
            cur.execute(f"CREATE DATABASE IF NOT EXISTS {schema} CHARACTER SET utf8mb4")
        for user, password in users.items():
            cur.execute(f"CREATE USER IF NOT EXISTS '{user}'@'127.0.0.1' IDENTIFIED BY %s", (password,))
        for schema in DATABASES:
            cur.execute(f"GRANT ALL ON {schema}.* TO 'relay_migrator'@'127.0.0.1'")
            cur.execute(f"GRANT SELECT ON {schema}.* TO 'relay_app'@'127.0.0.1'")
            if table_grants:
                for table in MUTABLE:
                    cur.execute(f"GRANT INSERT,UPDATE ON {schema}.{table} TO 'relay_app'@'127.0.0.1'")
                for table in APPEND_ONLY:
                    cur.execute(f"GRANT INSERT ON {schema}.{table} TO 'relay_app'@'127.0.0.1'")
        cur.execute("GRANT SELECT,SHOW VIEW,TRIGGER ON ai_relay.* TO 'relay_backup'@'127.0.0.1'")
        cur.execute("GRANT ALL ON ai_relay_restore.* TO 'relay_restore'@'127.0.0.1'")
        return version


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["start", "provision"])
    args = parser.parse_args()
    settings = create_config()
    secret = start(settings)
    if args.command == "start":
        print(f"MySQL 8.4 is listening at {settings['DB_HOST']}:{settings['DB_PORT']}")
        return
    version = configure_accounts(settings, secret)
    for schema in DATABASES:
        env = {**os.environ, "DB_NAME": schema}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                       cwd=ROOT, env=env, check=True)
    configure_accounts(settings, secret, table_grants=True)
    for schema in DATABASES:
        arguments = [] if schema == "ai_relay" else ["--no-credentials"]
        env = {**os.environ, "DB_NAME": schema}
        subprocess.run([sys.executable, "-m", "scripts.seed", *arguments], cwd=ROOT, env=env, check=True)
    print(f"Provisioned MySQL {version}, databases ai_relay and ai_relay_test")


if __name__ == "__main__":
    main()
