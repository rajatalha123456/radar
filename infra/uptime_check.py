#!/usr/bin/env python3
"""Uptime check (ENG-07): run from cron every 5 minutes on the server, outside Docker.

    */5 * * * * python3 /opt/novu/infra/uptime_check.py >> /var/log/novu-uptime.log 2>&1

It asks GET /health. When the check fails twice in a row (two runs, so about 10 minutes) it
e-mails the Admin once; when the site is healthy again it sends one "recovered" e-mail. It
uses only the Python standard library, so it still works when the app, the worker or the
database is broken. Settings come from the server's .env (SMTP_*, ADMIN_EMAIL, APP_BASE_URL).

State is a small JSON file; nothing else is stored.
"""

import argparse
import json
import os
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

FAILS_BEFORE_ALERT = 2
DEFAULT_STATE = "/var/tmp/novu-uptime.json"  # noqa: S108 - a fixed path the cron user owns


def load_env(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines; real environment variables win."""
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip("'\"")
    for key, value in os.environ.items():
        if key.startswith("SMTP_") or key in ("ADMIN_EMAIL", "APP_BASE_URL"):
            values[key] = value
    return values


def probe(url: str, timeout: float = 15.0) -> tuple[bool, str]:
    """True only for HTTP 200 from /health, which means DB, Redis, workers and AI are up."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - our own URL
            return resp.status == 200, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(400).decode("utf-8", "replace")
        except OSError:
            pass
        return False, f"HTTP {exc.code} {detail}".strip()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"no answer: {exc}"


def decide(state: dict[str, Any], ok: bool) -> tuple[dict[str, Any], str | None]:
    """Next state and what to send: None, "down" or "recovered". Pure, so it is tested."""
    fails = 0 if ok else int(state.get("fails", 0)) + 1
    alerted = bool(state.get("alerted"))
    action = None
    if not ok and fails >= FAILS_BEFORE_ALERT and not alerted:
        action, alerted = "down", True
    elif ok and alerted:
        action, alerted = "recovered", False
    return {"fails": fails, "alerted": alerted}, action


def send_mail(env: dict[str, str], subject: str, body: str) -> None:
    host, to = env.get("SMTP_HOST"), env.get("ADMIN_EMAIL")
    if not host or not to:
        raise RuntimeError("SMTP_HOST or ADMIN_EMAIL is not set in .env")
    msg = EmailMessage()
    msg["From"] = env.get("SMTP_FROM") or env.get("SMTP_USERNAME") or to
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    port = int(env.get("SMTP_PORT") or 587)
    context = ssl.create_default_context()
    if (env.get("SMTP_SSL") or "").lower() in ("1", "true", "yes"):
        smtp: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=30, context=context)
    else:
        smtp = smtplib.SMTP(host, port, timeout=30)
        if (env.get("SMTP_STARTTLS") or "true").lower() in ("1", "true", "yes"):
            smtp.starttls(context=context)
    with smtp:
        if env.get("SMTP_USERNAME") and env.get("SMTP_PASSWORD"):
            smtp.login(env["SMTP_USERNAME"], env["SMTP_PASSWORD"])
        smtp.send_message(msg)


def run(
    url: str,
    state_file: Path,
    env: dict[str, str],
    *,
    check: Callable[[str], tuple[bool, str]] = probe,
    mail: Callable[[dict[str, str], str, str], None] = send_mail,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> str:
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    ok, detail = check(url)
    new_state, action = decide(state, ok)
    stamp = now().strftime("%Y-%m-%d %H:%M UTC")
    if action == "down":
        mail(
            env,
            "[Novu Deal Radar] DOWN: health check failed twice",
            f"{url} failed two checks in a row.\nLast answer: {detail}\nTime: {stamp}\n\n"
            "Check: docker compose ps; docker compose logs --tail=100 api worker "
            "(docs/RUNBOOK.md, 'Site is down').",
        )
    elif action == "recovered":
        mail(
            env,
            "[Novu Deal Radar] Recovered: health check is green again",
            f"{url} answers HTTP 200 again.\nTime: {stamp}",
        )
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps(new_state), encoding="utf-8")
    return f"{stamp} {'ok' if ok else 'FAIL'} {detail}" + (f" -> mailed {action}" if action else "")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", default=str(Path(__file__).resolve().parent.parent / ".env"))
    parser.add_argument("--state-file", default=DEFAULT_STATE)
    parser.add_argument("--url", help="default: APP_BASE_URL + /health")
    args = parser.parse_args()
    env = load_env(Path(args.env_file))
    url = args.url or env.get("APP_BASE_URL", "http://localhost").rstrip("/") + "/health"
    try:
        print(run(url, Path(args.state_file), env))
    except Exception as exc:  # a mail failure must show in the log, not stop cron silently
        print(f"uptime check could not alert: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
