"""Health endpoint, error format, request IDs, seed data, migrations and backup script."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import func, select

from app.api.v1 import health
from app.core.db import get_engine
from app.models import Base
from app.models.core import User
from app.models.kb import KBItem, RateCard

ROOT = Path(__file__).resolve().parents[2]


def test_health_reports_all_components(client, monkeypatch) -> None:
    monkeypatch.setattr(
        health, "check_workers", lambda: {"ok": True, "workers": ["celery@worker-ai"]}
    )
    monkeypatch.setattr(
        health,
        "check_ai",
        lambda: {
            "gemini": {"ok": True, "configured": True},
            "groq": {"ok": True, "configured": True},
        },
    )
    resp = client.get("/api/v1/health")
    body = resp.json()
    assert resp.status_code == 200 and body["status"] == "ok"
    assert body["db"]["ok"] and body["db"]["pgvector"]
    assert body["redis"]["ok"] and body["workers"]["ok"] and body["ai"]["gemini"]["ok"]
    assert client.get("/health").status_code == 200


def test_health_degraded_without_workers(client, monkeypatch) -> None:
    monkeypatch.setattr(health, "check_workers", lambda: {"ok": False, "workers": []})
    monkeypatch.setattr(health, "check_ai", lambda: {"gemini": {"ok": True}})
    resp = client.get("/api/v1/health")
    assert resp.status_code == 503 and resp.json()["status"] == "degraded"


def test_request_id_and_security_headers(client) -> None:
    resp = client.get("/api/v1/auth/me", headers={"X-Request-ID": "abc123"})
    assert resp.headers["x-request-id"] == "abc123"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.json() == {
        "error": {"code": "unauthorized", "message": "Not logged in", "details": {}}
    }


def test_openapi_docs_served(client) -> None:
    assert client.get("/api/docs").status_code == 200
    assert "/api/v1/kb/search" in client.get("/api/openapi.json").json()["paths"]


def test_page_size_capped_at_100(as_role, client) -> None:
    as_role("admin")
    assert client.get("/api/v1/users", params={"page_size": 101}).status_code == 422


def test_seed_is_idempotent(db) -> None:
    from app import seed

    seed.main()
    seed.main()
    admin = db.scalar(select(User).where(User.email == "admin@novulabs.net"))
    assert admin and admin.roles == ["admin"]
    products = db.scalar(select(func.count()).select_from(KBItem).where(KBItem.type == "product"))
    assert products == 6
    assert db.scalar(select(func.count()).select_from(RateCard)) == 5
    assert all(i.embedding_status == "ok" for i in db.scalars(select(KBItem)))


def test_migrations_match_models() -> None:
    with get_engine().connect() as conn:
        diff = compare_metadata(
            MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def _bash_path(path: Path) -> str:
    """Path as bash sees it: unchanged on Linux/macOS, /c/... under Git Bash on Windows."""
    text = str(path).replace("\\", "/")
    if os.name == "nt" and len(text) > 1 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:]}"
    return text


def _usable_bash() -> bool:
    if shutil.which("bash") is None:
        return False
    out = subprocess.run(["bash", "-c", "uname -s"], capture_output=True, text=True, check=False)
    # On Windows only Git Bash/MSYS understands /c/ paths (WSL bash does not).
    return os.name != "nt" or out.stdout.startswith(("MINGW", "MSYS", "CYGWIN"))


@pytest.mark.skipif(not _usable_bash(), reason="no usable bash")
def test_backup_script_rotation(tmp_path) -> None:
    """backup.sh keeps 14 daily and 8 weekly copies (NFR-08). Docker calls are stubbed."""
    backup_dir = tmp_path / "backups"
    (backup_dir / "daily").mkdir(parents=True)
    (backup_dir / "weekly").mkdir(parents=True)
    for i in range(20):
        (backup_dir / "daily" / f"novu-2026-01-{i + 1:02d}T0200.tar.gz").write_text("x")
    for i in range(10):
        (backup_dir / "weekly" / f"novu-2025-W{i + 10:02d}.tar.gz").write_text("x")

    env = {
        **os.environ,
        "BACKUP_DIR": _bash_path(backup_dir),
        "PG_DUMP_CMD": "echo fake-dump",
        "FILES_TAR_SRC": _bash_path(tmp_path),
        "FORCE_WEEKLY": "1",
    }
    script = _bash_path(ROOT / "infra" / "backup.sh")
    result = subprocess.run(
        ["bash", script], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr + result.stdout
    daily = sorted(p.name for p in (backup_dir / "daily").iterdir())
    weekly = sorted(p.name for p in (backup_dir / "weekly").iterdir())
    assert len(daily) == 14 and len(weekly) == 8
    assert daily[-1].startswith("novu-20")  # the new backup is kept
