"""NFR-09: time the list endpoints against the perf database (scripts/perf_seed.py first).

Target: every list page loads in under 2 seconds with 50,000 tenders and 20,000 contacts.
Each endpoint is called RUNS times in-process (the API code, the SQL and JSON encoding; no
network or browser). The slowest run must stay under the target. Exit code 1 if any fails.

    .venv/bin/python scripts/perf_check.py [--runs 5] [--target 2.0]
"""

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))
os.chdir(BACKEND)

from perf_seed import PERF_ADMIN, perf_url  # noqa: E402

# (label, path, query) - the first page of each list screen, as the frontend asks for it.
CHECKS: list[tuple[str, str, dict[str, object]]] = [
    ("tenders: newest", "/api/v1/tenders", {"page_size": 25}),
    ("tenders: by score", "/api/v1/tenders", {"page_size": 25, "sort": "-score"}),
    ("tenders: IT, score 70+", "/api/v1/tenders", {"it_only": "true", "min_score": 70}),
    (
        "tenders: open, closing",
        "/api/v1/tenders",
        {"open_only": "true", "sort": "closing_at", "page_size": 50},
    ),
    ("tenders: search", "/api/v1/tenders", {"q": "software"}),
    ("tenders: sector filter", "/api/v1/tenders", {"sector": "health"}),
    ("tenders: page 1000", "/api/v1/tenders", {"page": 1000, "page_size": 25}),
    ("tender board", "/api/v1/tenders/board", {}),
    ("today", "/api/v1/tenders/today", {}),
    ("contacts", "/api/v1/contacts", {"page_size": 25}),
    ("contacts: search", "/api/v1/contacts", {"q": "contact19"}),
    ("accounts", "/api/v1/accounts", {"page_size": 25}),
    ("accounts: search", "/api/v1/accounts", {"q": "health"}),
    ("pipeline", "/api/v1/opportunities", {}),
    ("tasks", "/api/v1/tasks", {"page_size": 25}),
    ("regulatory", "/api/v1/regulatory", {"page_size": 25}),
    ("signals", "/api/v1/signals", {"page_size": 25}),
    ("analytics overview (90 days)", "/api/v1/analytics/overview", {}),
    ("analytics overview (1 year)", "/api/v1/analytics/overview", {"start": "2026-01-01"}),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--target", type=float, default=2.0)
    args = parser.parse_args()

    os.environ["DATABASE_URL"] = perf_url()
    import fakeredis
    from fastapi.testclient import TestClient
    from sqlalchemy import func, select

    from app.core.db import get_sessionmaker
    from app.core.redis import set_redis
    from app.core.security import SESSION_COOKIE, create_session_token
    from app.main import app
    from app.models.accounts import Contact
    from app.models.core import User
    from app.models.tenders import Tender

    set_redis(fakeredis.FakeRedis())  # sessions and rate limits only; no shared state needed
    with get_sessionmaker()() as db:
        n_tenders = db.scalar(select(func.count()).select_from(Tender)) or 0
        n_contacts = db.scalar(select(func.count()).select_from(Contact)) or 0
        admin = db.scalar(select(User).where(User.email == PERF_ADMIN))
    if admin is None or n_tenders < 50_000 or n_contacts < 20_000:
        print("Run scripts/perf_seed.py first (needs 50,000 tenders and 20,000 contacts).")
        return 1
    token, _, _ = create_session_token(admin.id)
    client = TestClient(app)
    client.cookies.set(SESSION_COOKIE, token)

    print(
        f"Database: {n_tenders} tenders, {n_contacts} contacts. "
        f"{args.runs} runs each, target {args.target:.1f} s.\n"
    )
    print(f"{'endpoint':32} {'median':>8} {'slowest':>8}  result")
    failed = 0
    for label, path, query in CHECKS:
        times = []
        for _ in range(args.runs):
            started = time.perf_counter()
            resp = client.get(path, params=query)
            times.append(time.perf_counter() - started)
            if resp.status_code != 200:
                print(f"{label:32} HTTP {resp.status_code}: {resp.text[:200]}")
                failed += 1
                break
        else:
            slowest = max(times)
            ok = slowest < args.target
            failed += not ok
            print(
                f"{label:32} {statistics.median(times):7.3f}s {slowest:7.3f}s  "
                f"{'OK' if ok else 'TOO SLOW'}"
            )
    print(f"\n{len(CHECKS) - failed}/{len(CHECKS)} within {args.target:.1f} s")

    # Information only (an export is a download, not a list page): all 50,000 tenders as CSV.
    started = time.perf_counter()
    resp = client.get("/api/v1/export/tenders.csv")
    took = time.perf_counter() - started
    rows = resp.content.count(b"\n") - 1
    print(
        f"CSV export of all tenders: {rows} rows, {len(resp.content) / 1e6:.1f} MB "
        f"in {took:.1f} s (HTTP {resp.status_code})"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
