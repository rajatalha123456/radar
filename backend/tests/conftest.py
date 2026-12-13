"""Test fixtures.

The database is real PostgreSQL with pgvector, because the app relies on ARRAY, JSONB and
vector types. Set TEST_DATABASE_URL to use an existing server (CI, Docker); otherwise an
embedded server is started with the `pgserver` package. Redis is fakeredis. No test calls a
live website or AI API (Section 13, rule 7): HTTP is mocked with respx.
"""

import contextlib
import logging
import os
import tempfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="ndr-test-"))
os.environ.update(
    {
        "APP_ENV": "test",
        "APP_SECRET_KEY": "test-secret-key-that-is-long-enough-1234567890",
        "COOKIE_SECURE": "false",
        "FILE_STORAGE_DIR": str(_TMP / "files"),
        "GEMINI_API_KEY": "test-gemini-key",
        "GROQ_API_KEY": "test-groq-key",
        "AI_BACKOFF_BASE_SECONDS": "0",
        "AI_MAX_WAIT_SECONDS": "0",
        "SMTP_HOST": "smtp.test.local",
        "TELEGRAM_BOT_TOKEN": "123:TEST",
        "SLACK_WEBHOOK_URL": "https://hooks.slack.test/services/T/B/X",
        "ADMIN_PASSWORD": "Admin-Password-123",
    }
)


# pgserver logs at interpreter exit, after pytest has closed the captured streams.
logging.getLogger("pgserver").disabled = True


def _database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    import pgserver  # embedded PostgreSQL 16 + pgvector for local runs

    server = pgserver.get_server(str(_TMP / "pg"), cleanup_mode="stop")
    server.psql("CREATE DATABASE novu_test;")
    base = server.get_uri().rsplit("/", 1)[0]
    return base.replace("postgresql://", "postgresql+psycopg://") + "/novu_test"


os.environ["DATABASE_URL"] = _database_url()

import fakeredis  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.ai.providers.base import Completion, Transcription  # noqa: E402
from app.core.db import get_engine, get_sessionmaker  # noqa: E402
from app.core.redis import set_redis  # noqa: E402
from app.core.security import CSRF_COOKIE, CSRF_HEADER, hash_password  # noqa: E402
from app.models import Base  # noqa: E402
from app.models.core import User  # noqa: E402

BACKEND = Path(__file__).resolve().parent.parent
PASSWORD = "Correct-Horse-Battery-9"


@pytest.fixture(scope="session", autouse=True)
def _migrated_db() -> Iterator[None]:
    with get_engine().begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean(_migrated_db: None) -> Iterator[None]:
    yield
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def _reference_data(_clean: None) -> None:
    """Sectors and account types are seeded by migration 0003; the truncate after each test
    removes them, so put the defaults back before every test (SEC-01, SEC-03)."""
    from app.services import sector_service

    with get_sessionmaker()() as s:
        sector_service.ensure_defaults(s)


@pytest.fixture(autouse=True)
def redis() -> Iterator[fakeredis.FakeRedis]:
    client = fakeredis.FakeRedis(decode_responses=True)
    client.flushall()
    set_redis(client)
    yield client
    set_redis(None)


@pytest.fixture
def db() -> Iterator[Session]:
    session = get_sessionmaker()()
    yield session
    session.close()


# ------------------------------------------------------------------ fake AI providers
def bow_vector(text_value: str, dim: int = 768) -> list[float]:
    """Deterministic bag-of-words vector: texts sharing words are 'semantically' close."""
    vec = [0.0] * dim
    for token in "".join(c.lower() if c.isalnum() else " " for c in text_value).split():
        if len(token) > 2:
            vec[zlib.crc32(token.encode()) % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


class FakeProvider:
    """Scriptable provider. `responses` items: str (JSON text) or an Exception to raise."""

    def __init__(self, name: str, responses: list[Any] | None = None) -> None:
        self.name = name
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []
        self.embed_calls: list[list[str]] = []
        # Speech to text (AA-05): texts returned in order, then "segment N".
        self.transcripts: list[Any] = []
        self.transcribe_calls: list[dict[str, Any]] = []

    def is_configured(self) -> bool:
        return True

    def generate(self, **kwargs: Any) -> Completion:
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return Completion(text=item, input_tokens=100, output_tokens=20)

    def embed(
        self, *, model: str, texts: list[str], task_type: str, dimensions: int
    ) -> list[list[float]]:
        self.embed_calls.append(texts)
        return [bow_vector(t, dimensions) for t in texts]

    def transcribe(self, **kwargs: Any) -> Transcription:
        self.transcribe_calls.append(kwargs)
        item = (
            self.transcripts.pop(0)
            if self.transcripts
            else (f"segment {len(self.transcribe_calls)}")
        )
        if isinstance(item, Exception):
            raise item
        return Transcription(text=item, language="en", duration_seconds=60)

    def ping(self) -> bool:
        return True


@pytest.fixture
def fake_providers(monkeypatch: pytest.MonkeyPatch) -> dict[str, FakeProvider]:
    providers = {"gemini": FakeProvider("gemini"), "groq": FakeProvider("groq")}
    monkeypatch.setattr("app.ai.llm_service.default_providers", lambda: providers)
    return providers


@pytest.fixture(autouse=True)
def inline_queues(
    monkeypatch: pytest.MonkeyPatch, fake_providers: dict[str, FakeProvider]
) -> list[str]:
    """Run queued work inline instead of through Celery."""
    from app.services import (
        account_ai,
        brief_service,
        content_service,
        inquiry_service,
        job_service,
        kb_service,
        meeting_service,
        notification_service,
        outreach_replies,
        proposal_service,
        regulatory_ai,
        regulatory_service,
        signal_ai,
        signal_service,
        tender_ai,
        tender_service,
    )

    delivered: list[str] = []

    def deliver(notification_id: Any) -> None:
        with get_sessionmaker()() as s:
            n = notification_service.deliver(s, notification_id)
            delivered.append(n.channel)

    def embed(item_id: Any) -> None:
        with get_sessionmaker()() as s:
            kb_service.embed_item(s, item_id)

    def run(job_name: str, run_id: Any) -> str:
        # A failure is recorded on the run row; tests assert on that.
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            job_service.execute(s, job_name, run_id)
        return "inline"

    def process(tender_id: Any) -> None:
        # Like a Celery worker, errors never reach the caller: quota errors would re-queue the
        # task, and the tender row records the state that tests assert on.
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            tender_ai.process_tender(s, tender_id)

    def go_no_go(tender_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            tender_ai.assess_go_no_go(s, tender_id)

    def process_regulatory(item_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            regulatory_ai.process_item(s, item_id)

    def suggest(account_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            account_ai.suggest(s, account_id)

    def process_signal(signal_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            signal_ai.process_signal(s, signal_id)

    def brief(inquiry_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            brief_service.process_brief(s, inquiry_id)

    def transcribe(meeting_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            meeting_service.transcribe(s, meeting_id)

    def notes(meeting_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            meeting_service.make_notes(s, meeting_id)

    def draft(version_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            proposal_service.generate(s, version_id)

    def classify(message_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            outreach_replies.classify(s, message_id)

    def content(item_id: Any) -> None:
        with get_sessionmaker()() as s, contextlib.suppress(Exception):
            content_service.generate(s, item_id)

    monkeypatch.setattr(outreach_replies, "enqueue_classify", classify)
    monkeypatch.setattr(content_service, "enqueue_draft", content)
    monkeypatch.setattr(inquiry_service, "enqueue_brief", brief)
    monkeypatch.setattr(meeting_service, "enqueue_transcribe", transcribe)
    monkeypatch.setattr(meeting_service, "enqueue_notes", notes)
    monkeypatch.setattr(proposal_service, "enqueue_draft", draft)
    monkeypatch.setattr(signal_service, "enqueue_ai", process_signal)
    monkeypatch.setattr(regulatory_service, "enqueue_ai", process_regulatory)
    monkeypatch.setattr(account_ai, "enqueue", suggest)
    monkeypatch.setattr(notification_service, "enqueue", deliver)
    monkeypatch.setattr(kb_service, "enqueue_embedding", embed)
    monkeypatch.setattr(job_service, "enqueue", run)
    monkeypatch.setattr(tender_service, "enqueue_ai", process)
    monkeypatch.setattr(tender_service, "enqueue_go_no_go", go_no_go)
    return delivered


@pytest.fixture(autouse=True)
def instant_crawl_waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Polite crawl delays are recorded instead of slept."""
    waits: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr("app.adapters.http.polite_sleep", fake_sleep)
    return waits


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Outreach never reaches a real SMTP server in tests: sends are recorded here."""
    from app.services import outreach_sender

    sent: list[Any] = []

    def send(box: Any, msg: Any) -> None:
        sent.append((box.email, msg))

    monkeypatch.setattr(outreach_sender, "smtp_send", send)
    return sent


@pytest.fixture(autouse=True)
def fake_channels(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Capture external notification sends; channel-specific tests use the real channels."""
    sent: dict[str, list[Any]] = {"email": [], "telegram": [], "slack": []}

    class Capture:
        def __init__(self, name: str) -> None:
            self.name = name

        def is_configured(self) -> bool:
            return True

        def send(self, user: User, n: Any) -> None:
            sent[self.name].append((user.email, n.title))

    from app.notifications.channels import WhatsAppChannel
    from app.services import notification_service

    monkeypatch.setattr(
        notification_service,
        "channel_registry",
        lambda: {
            "email": Capture("email"),
            "telegram": Capture("telegram"),
            "slack": Capture("slack"),
            "whatsapp": WhatsAppChannel(),
        },
    )
    return sent


# ------------------------------------------------------------------ users and clients
@pytest.fixture
def make_user(db: Session):  # type: ignore[no-untyped-def]
    counter = {"n": 0}

    def _make(*roles: str, email: str | None = None, **kwargs: Any) -> User:
        counter["n"] += 1
        user = User(
            email=email or f"user{counter['n']}@novulabs.net",
            name=kwargs.pop("name", f"User {counter['n']}"),
            password_hash=hash_password(PASSWORD),
            roles=list(roles),
            **kwargs,
        )
        db.add(user)
        db.commit()
        return user

    return _make


class ApiClient(TestClient):
    """TestClient that sends the CSRF header like the frontend does."""

    def request(self, method: str, url: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        token = self.cookies.get(CSRF_COOKIE)
        if token and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            headers = dict(kwargs.pop("headers", None) or {})
            headers.setdefault(CSRF_HEADER, token)
            kwargs["headers"] = headers
        return super().request(method, url, **kwargs)


@pytest.fixture
def client() -> ApiClient:
    from app.main import app

    return ApiClient(app)


@pytest.fixture
def login(client: ApiClient):  # type: ignore[no-untyped-def]
    def _login(user: User, password: str = PASSWORD) -> ApiClient:
        resp = client.post("/api/v1/auth/login", json={"email": user.email, "password": password})
        assert resp.status_code == 200, resp.text
        return client

    return _login


@pytest.fixture
def as_role(make_user, login):  # type: ignore[no-untyped-def]
    """Log in as a fresh user holding the given roles; returns (client, user)."""

    def _as(*roles: str) -> tuple[ApiClient, User]:
        user = make_user(*roles)
        return login(user), user

    return _as
