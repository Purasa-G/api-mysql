import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import pymysql

from app.settings import ROOT, setting

RUNTIME = ROOT / ".runtime"
TRACKED_TABLES = ("users", "wallets", "recharge_orders", "api_requests", "quota_ledger", "operation_logs")


def credentials(role):
    return {
        "host": os.getenv("DB_HOST", "127.0.0.1"),
        "port": int(os.getenv("DB_PORT", "33316")),
        "user": setting(role + "_DB_USER"),
        "password": setting(role + "_DB_PASSWORD"),
        "charset": "utf8mb4",
    }


@contextmanager
def client_args(program, role):
    RUNTIME.mkdir(exist_ok=True)
    config = credentials(role)
    with TemporaryDirectory(prefix="mysql-client-", dir=RUNTIME) as directory:
        options = Path(directory) / "client.ini"
        options.write_text(
            "[client]\n"
            f"host={config['host']}\nport={config['port']}\n"
            f"user={config['user']}\npassword={config['password']}\n"
            "default-character-set=utf8mb4\nprotocol=tcp\n",
            encoding="utf-8", newline="\n",
        )
        yield [str(Path(setting("MYSQL_BIN")) / f"{program}.exe"), f"--defaults-file={options}", "--no-login-paths"]


def backup(schema_only=False):
    if schema_only:
        destination = ROOT / "sql" / "schema_mysql.sql"
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = ROOT / "backups" / f"relay-{stamp}.sql"
    destination.parent.mkdir(exist_ok=True)
    pending = destination.with_suffix(".sql.part")
    try:
        with client_args("mysqldump", "BACKUP") as args:
            options = ["--single-transaction", "--no-tablespaces", "--set-gtid-purged=OFF",
                       "--skip-add-drop-table", "--skip-add-locks"]
            if schema_only:
                options += ["--no-data", "--skip-comments"]
            subprocess.run([*args, *options, f"--result-file={pending}", "ai_relay"], check=True)
        text = pending.read_bytes().replace(b"\r\n", b"\n")
        pending.write_bytes(text)
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)
    print(destination)
    return destination


def restore(source):
    destination = "ai_relay_restore"
    with pymysql.connect(**credentials("RESTORE"), database=destination) as conn, conn.cursor() as cursor:
        cursor.execute("SHOW TABLES")
        if cursor.fetchone():
            raise SystemExit("恢复库必须为空，现有恢复数据已保留")
    path = source.resolve(strict=True)
    with client_args("mysql", "RESTORE") as args, path.open("rb") as sql_input:
        subprocess.run([*args, f"--database={destination}"], stdin=sql_input, check=True)
    print(f"Restored {path.name} into {destination}")


def snapshot(role, schema):
    with pymysql.connect(**credentials(role), database=schema) as conn, conn.cursor() as cursor:
        counts = {}
        for table in TRACKED_TABLES:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            counts[table] = cursor.fetchone()[0]
        cursor.execute("""
            SELECT w.user_id,w.credited,w.spent,w.reserved,COALESCE(SUM(l.delta),0) AS ledger_balance
            FROM wallets w LEFT JOIN quota_ledger l ON l.user_id=w.user_id
            GROUP BY w.user_id,w.credited,w.spent,w.reserved ORDER BY w.user_id
        """)
        wallets = cursor.fetchall()
        for user_id, credited, spent, reserved, ledger_balance in wallets:
            if credited - spent != ledger_balance or credited - spent < reserved:
                raise SystemExit(f"用户 {user_id} 的钱包与额度流水不一致")
        cursor.execute("""
            SELECT id,user_id,event_key,kind,delta,balance_before,balance_after,request_pk
            FROM quota_ledger ORDER BY id
        """)
        digest = hashlib.sha256(json.dumps([wallets, cursor.fetchall()], default=str).encode()).hexdigest()
        return {"counts": counts, "wallet_ledger_sha256": digest}


def verify():
    original = snapshot("BACKUP", "ai_relay")
    restored = snapshot("RESTORE", "ai_relay_restore")
    if original != restored:
        raise SystemExit("恢复库与当前主库校验不一致。请在无新写入的验收时段重新采集快照")
    result = {"mysql_restore_verified": True, **restored}
    (RUNTIME / "acceptance-restore.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["dump", "schema", "restore", "verify"])
    parser.add_argument("file", type=Path, nargs="?")
    options = parser.parse_args()
    if options.command == "restore":
        if options.file is None:
            parser.error("restore requires a dump file")
        restore(options.file)
    elif options.command == "verify":
        verify()
    else:
        backup(schema_only=options.command == "schema")
