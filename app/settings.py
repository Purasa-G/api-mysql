import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def setting(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"缺少配置 {name}，请先初始化项目环境")
    return value


def database_url(*, migration: bool = False) -> URL:
    prefix = "MIGRATION_DB_" if migration else "DB_"
    return URL.create(
        "mysql+pymysql",
        username=setting(prefix + "USER"),
        password=setting(prefix + "PASSWORD"),
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "33316")),
        database=os.getenv("DB_NAME", "ai_relay"),
        query={"charset": "utf8mb4"},
    )
