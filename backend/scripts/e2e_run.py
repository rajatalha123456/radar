"""Self-contained end-to-end run (no Docker): everything is created for this run and removed after.

    .venv/bin/python scripts/e2e_run.py [--keep] [-- <extra playwright args>]

For each run:
  * a unique run ID (the mock portal, regulator, news feed and AI answer with it);
  * a fresh PostgreSQL database `novu_e2e_<run>` (embedded PostgreSQL in .localdev/e2e-pg, or
    the server in E2E_PG_URL, e.g. postgresql+psycopg://novu:pw@localhost:5432/postgres);
  * its own Redis on a free port (redis-server or Memurai, in memory, nothing saved; E2E_REDIS
    names another binary), so no shared Redis is touched;
  * the mock server, the API, one Celery worker and the Next.js production server, with the AI
    pointed at the mock, outreach simulated and no SMTP, Telegram or real AI keys;
  * a random admin password, generated for this run.

At the end every process is stopped, the database is dropped and the files are deleted (unless
--keep). Logs: .localdev/e2e-<run>/. Exit code = Playwright's.

Ports 8000 (API), 3000 (web) and 4010 (mock) must be free: the Next.js build sends /api to :8000.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
FRONTEND = ROOT / "frontend"
LOCALDEV = ROOT / ".localdev"
API_PORT, WEB_PORT, MOCK_PORT = 8000, 3000, 4010
IS_WINDOWS = sys.platform == "win32"


def log(msg: str) -> None:
    print(f"[e2e] {msg}", flush=True)


def port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def fetch(url: str) -> tuple[int, str]:
    """(status, body); (0, error) when nothing answers."""
    try:
        with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310 - local URLs only
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except Exception as exc:  # connection refused while starting
        return 0, str(exc)


def wait_http(url: str, what: str, timeout: float = 120) -> None:
    end = time.monotonic() + timeout
    status, body = 0, ""
    while time.monotonic() < end:
        status, body = fetch(url)
        if 0 < status < 500:
            log(f"{what} is up")
            return
        time.sleep(1)
    raise RuntimeError(f"{what} did not start: {url} -> {status} {body[:500]}")


def wait_healthy(url: str, timeout: float = 120) -> None:
    """The API answers and its database and Redis checks pass. (The worker is checked from
    its log: the health check caches its worker probe for 30 s.)"""
    end = time.monotonic() + timeout
    status, body = 0, ""
    while time.monotonic() < end:
        status, body = fetch(url)
        with contextlib.suppress(ValueError, AttributeError, TypeError):
            checks = json.loads(body)
            if checks["db"]["ok"] and checks["redis"]["ok"]:
                log("API is up (database and Redis OK)")
                return
        time.sleep(2)
    raise RuntimeError(f"API not healthy: {url} -> {status} {body[:800]}")


def wait_redis(port: int, timeout: float = 30) -> None:
    from redis import Redis

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        with contextlib.suppress(Exception):
            if Redis(host="127.0.0.1", port=port, socket_timeout=2).ping():
                log(f"Redis is up on port {port}")
                return
        time.sleep(0.5)
    raise RuntimeError(f"Redis did not start on port {port}")


def wait_log(path: Path, marker: str, what: str, timeout: float = 120) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.exists() and marker in path.read_text("utf-8", "replace"):
            log(f"{what} is up")
            return
        time.sleep(1)
    raise RuntimeError(f"{what} did not start; see {path}")


def example_env() -> dict[str, str]:
    """Every variable in .env.example at its example value (placeholders are empty), so nothing
    leaks in from backend/.env or the shell: no real key, password or mailbox reaches the run."""
    values: dict[str, str] = {}
    for raw in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        line = raw.strip().lstrip("# ").strip()
        key, sep, value = line.partition("=")
        if sep and key.isupper() and " " not in key:
            values[key] = value.split(" #", 1)[0].strip()
    return values


class Postgres:
    def __init__(self) -> None:
        self.server = None
        base = os.environ.get("E2E_PG_URL")
        if base:
            self.base = base.rsplit("/", 1)[0]
        else:
            import pgserver

            self.server = pgserver.get_server(str(LOCALDEV / "e2e-pg"), cleanup_mode="stop")
            self.base = (
                self.server.get_uri()
                .rsplit("/", 1)[0]
                .replace("postgresql://", "postgresql+psycopg://")
            )

    def _admin(self) -> Engine:
        from sqlalchemy import create_engine

        return create_engine(f"{self.base}/postgres", isolation_level="AUTOCOMMIT")

    def create(self, name: str) -> str:
        from sqlalchemy import text

        engine = self._admin()
        with engine.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
            c.execute(text(f'CREATE DATABASE "{name}"'))
        engine.dispose()
        return f"{self.base}/{name}"

    def drop(self, name: str) -> None:
        from sqlalchemy import text

        engine = self._admin()
        with engine.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        engine.dispose()


def redis_binary() -> str | None:
    """A real Redis-compatible server: the in-memory fakeredis server cannot carry Celery's
    broadcasts and stalls under the full stack's load."""
    candidates = [
        os.environ.get("E2E_REDIS"),
        shutil.which("redis-server"),
        shutil.which("memurai"),
        r"C:\Program Files\Memurai\memurai.exe" if IS_WINDOWS else None,
    ]
    return next((c for c in candidates if c and Path(c).exists()), None)


class Stack:
    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self.procs: list[tuple[str, subprocess.Popen[bytes]]] = []

    def start(self, name: str, cmd: list[str], cwd: Path, env: dict[str, str]) -> None:
        out = open(self.run_dir / f"{name}.log", "wb")  # noqa: SIM115 - closed with the process
        kwargs: dict[str, object] = {}
        if IS_WINDOWS:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(  # type: ignore[call-overload]  # noqa: S603
            cmd, cwd=cwd, env=env, stdout=out, stderr=subprocess.STDOUT, **kwargs
        )
        self.procs.append((name, proc))
        log(f"started {name} (pid {proc.pid})")

    def stop(self) -> None:
        for name, proc in reversed(self.procs):
            if proc.poll() is not None:
                continue
            if IS_WINDOWS:  # the whole tree: npx/next and celery start children
                subprocess.run(  # noqa: S603
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],  # noqa: S607
                    capture_output=True,
                    check=False,
                )
            else:
                with contextlib.suppress(ProcessLookupError):
                    getattr(os, "killpg")(proc.pid, signal.SIGTERM)  # noqa: B009 - POSIX only
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=15)
            log(f"stopped {name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--keep", action="store_true", help="keep the database and files")
    parser.add_argument("--build", action="store_true", help="run `next build` first")
    parser.add_argument("playwright_args", nargs="*")
    args = parser.parse_args()

    busy = [p for p in (API_PORT, WEB_PORT, MOCK_PORT) if not port_free(p)]
    if busy:
        log(f"ports in use: {busy}. Stop the dev stack first (the e2e run starts its own).")
        return 2

    run = f"{secrets.randbelow(10**8):08d}"
    db_name = f"novu_e2e_{run}"
    run_dir = LOCALDEV / f"e2e-{run}"
    files_dir = run_dir / "files"
    files_dir.mkdir(parents=True)
    admin_password = "E2e-" + secrets.token_urlsafe(18)
    log(f"run {run}: database {db_name}, logs {run_dir}")

    redis_bin = redis_binary()
    if redis_bin is None:
        log("no redis-server or Memurai found; install one or set E2E_REDIS")
        return 2
    redis_port = free_port()

    pg = Postgres()
    stack = Stack(run_dir)
    code = 1
    try:
        stack.start(
            "redis",
            [
                redis_bin,
                "--port",
                str(redis_port),
                "--bind",
                "127.0.0.1",
                "--save",
                "",
                "--appendonly",
                "no",
                "--dir",
                str(run_dir),
            ],
            run_dir,
            dict(os.environ),
        )
        wait_redis(redis_port)
        database_url = pg.create(db_name)
        mock = f"http://127.0.0.1:{MOCK_PORT}"
        env = {**os.environ, **example_env()}
        env.update(
            {
                "APP_ENV": "development",
                "APP_SECRET_KEY": secrets.token_urlsafe(48),
                "APP_BASE_URL": f"http://localhost:{WEB_PORT}",
                "COOKIE_SECURE": "false",
                "DATABASE_URL": database_url,
                "REDIS_URL": f"redis://127.0.0.1:{redis_port}/0",
                "FILE_STORAGE_DIR": str(files_dir),
                "ADMIN_EMAIL": "admin@novulabs.net",
                "ADMIN_NAME": "E2E Admin",
                "ADMIN_PASSWORD": admin_password,
                "GEMINI_API_KEY": "e2e-mock-key",
                "GEMINI_BASE_URL": f"{mock}/gemini/v1beta",
                "GROQ_API_KEY": "e2e-mock-key",
                "GROQ_BASE_URL": f"{mock}/groq/openai/v1",
                "INQUIRY_WEBHOOK_SECRET": "e2e-inquiry-secret",
                "OUTREACH_SENDING_ENABLED": "false",  # nothing is e-mailed, ever
                "PYTHONIOENCODING": "utf-8",
            }
        )
        py = sys.executable
        subprocess.run([py, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=env, check=True)  # noqa: S603
        subprocess.run([py, "-m", "app.seed"], cwd=BACKEND, env=env, check=True)  # noqa: S603

        node = shutil.which("node") or "node"
        if args.build or not (FRONTEND / ".next" / "BUILD_ID").exists():
            log("building the frontend")
            subprocess.run(  # noqa: S603
                [node, "node_modules/next/dist/bin/next", "build"],
                cwd=FRONTEND,
                env=env,
                check=True,
            )
        mock_env = {**env, "E2E_RUN": run, "E2E_MOCK_PORT": str(MOCK_PORT)}
        stack.start("mock", [node, "e2e/mock-server.mjs"], FRONTEND, mock_env)
        stack.start(
            "api", [py, "-m", "uvicorn", "app.main:app", "--port", str(API_PORT)], BACKEND, env
        )
        stack.start(
            "worker",
            [
                py,
                "-m",
                "celery",
                "-A",
                "app.workers.celery_app",
                "worker",
                "--pool=solo",
                "-Q",
                "default,ai",
                "--loglevel",
                "INFO",
            ],
            BACKEND,
            env,
        )
        stack.start(
            "web",
            [node, "node_modules/next/dist/bin/next", "start", "--port", str(WEB_PORT)],
            FRONTEND,
            {**env, "BACKEND_URL": f"http://127.0.0.1:{API_PORT}"},
        )
        wait_http(f"{mock}/meta", "mock server")
        wait_healthy(f"http://127.0.0.1:{API_PORT}/api/v1/health")
        wait_log(run_dir / "worker.log", " ready.", "worker")
        wait_http(f"http://127.0.0.1:{WEB_PORT}/login", "web")

        pw_env = {
            **os.environ,
            "E2E_BASE_URL": f"http://localhost:{WEB_PORT}",
            "E2E_ADMIN_EMAIL": "admin@novulabs.net",
            "E2E_ADMIN_PASSWORD": admin_password,
            "E2E_MOCK_PORT": str(MOCK_PORT),
            "E2E_PORTAL_URL": f"{mock}/portal",
            "E2E_MOCK_EXTERNAL": "1",  # the mock is ours: Playwright must not start or reuse one
        }
        npx = shutil.which("npx") or "npx"
        code = subprocess.run(  # noqa: S603
            [npx, "playwright", "test", *args.playwright_args],
            cwd=FRONTEND,
            env=pw_env,
            check=False,
        ).returncode
        log(f"playwright exit code {code}")
    finally:
        stack.stop()
        if args.keep:
            log(f"kept database {db_name} and {run_dir}")
        else:
            with contextlib.suppress(Exception):
                pg.drop(db_name)
            shutil.rmtree(files_dir, ignore_errors=True)
            log(f"dropped {db_name}; logs kept in {run_dir}")
    return code


if __name__ == "__main__":
    sys.exit(main())
