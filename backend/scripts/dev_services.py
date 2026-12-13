"""Local development services WITHOUT Docker (dev only, never production).

Starts:
  * an embedded PostgreSQL 16 + pgvector (pgserver package), data kept in ../.localdev/pg
  * Redis: uses one already running on 127.0.0.1:6379 (Redis, Memurai), otherwise starts a
    Redis-compatible in-memory server (fakeredis TCP server). Database 1 is used.

and writes/updates backend/.env so the API, worker and seed find them. Keep this window open;
Ctrl+C stops both. Run from the backend folder:

    .venv\\Scripts\\python scripts\\dev_services.py
"""

import logging
import time
from pathlib import Path

import pgserver
from fakeredis import TcpFakeServer
from redis import Redis
from redis.exceptions import RedisError

BACKEND = Path(__file__).resolve().parent.parent
LOCALDEV = BACKEND.parent / ".localdev"
ENV_FILE = BACKEND / ".env"
REDIS_PORT = 6379

DEFAULTS = {
    "APP_ENV": "development",
    "APP_SECRET_KEY": "local-dev-secret-key-not-for-production-0123456789",
    "COOKIE_SECURE": "false",
    "APP_BASE_URL": "http://localhost:3000",
    "REDIS_URL": f"redis://127.0.0.1:{REDIS_PORT}/1",
    "FILE_STORAGE_DIR": str(LOCALDEV / "files"),
    "ADMIN_EMAIL": "admin@novulabs.net",
    "ADMIN_PASSWORD": "Admin-Local-12345",
    "GEMINI_API_KEY": "",
    "GROQ_API_KEY": "",
}


def write_env(database_url: str) -> None:
    """Create backend/.env, or update only DATABASE_URL in an existing one (keeps your keys)."""
    values: dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value
    for key, value in DEFAULTS.items():
        values.setdefault(key, value)
    values["DATABASE_URL"] = database_url
    lines = ["# Local development settings written by scripts/dev_services.py (not for production)"]
    lines += [f"{k}={v}" for k, v in values.items()]
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    logging.getLogger("pgserver").setLevel(logging.WARNING)
    LOCALDEV.mkdir(exist_ok=True)
    (LOCALDEV / "files").mkdir(exist_ok=True)

    print("Starting embedded PostgreSQL 16 + pgvector ...", flush=True)
    pg = pgserver.get_server(str(LOCALDEV / "pg"), cleanup_mode="stop")
    exists = pg.psql("SELECT 1 FROM pg_database WHERE datname = 'novu';")
    if "1 row" not in exists:
        pg.psql("CREATE DATABASE novu;")
    base = pg.get_uri().rsplit("/", 1)[0]
    database_url = base.replace("postgresql://", "postgresql+psycopg://") + "/novu"
    write_env(database_url)
    print(f"  PostgreSQL: {database_url}")

    if existing_redis():
        print(f"  Redis:      existing server on 127.0.0.1:{REDIS_PORT}, database 1")
        print(f"  Settings:   {ENV_FILE}")
        print("Ready. Keep this window open; press Ctrl+C to stop PostgreSQL.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("Stopping ...")
        return

    redis = TcpFakeServer(("127.0.0.1", REDIS_PORT), server_type="redis")
    print(f"  Redis:      redis://127.0.0.1:{REDIS_PORT}/1 (in memory)")
    print(f"  Settings:   {ENV_FILE}")
    print("Ready. Keep this window open; press Ctrl+C to stop.", flush=True)
    try:
        redis.serve_forever()
    except KeyboardInterrupt:
        print("Stopping ...")
    finally:
        redis.server_close()


def existing_redis() -> bool:
    try:
        return bool(Redis(host="127.0.0.1", port=REDIS_PORT, socket_timeout=2).ping())
    except (RedisError, OSError):
        return False


if __name__ == "__main__":
    main()
