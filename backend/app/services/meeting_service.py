"""Discovery calls and follow-ups (AA-03, AA-05).

A meeting can carry a call recording (transcribed with Whisper on Groq through LLMService) or
pasted notes; either is turned into structured call notes by the `call_notes` AI task.
Marking the discovery call as held starts the 5-business-day proposal SLA (AA-08).

Section 7: audio cannot be redacted, so recordings of confidential accounts or
opportunities are refused; their notes are kept but not sent to the AI.
"""

import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.core.errors import AppError, NotFound
from app.models.accounts import Account, Opportunity
from app.models.assist import MEETING_TYPES, Meeting
from app.models.core import StoredFile, User
from app.services import file_service, kb_service, pipeline_service, proposal_service

# Whisper on Groq accepts files up to 25 MB; ffmpeg re-encodes to 16 kHz mono 32 kbit/s MP3
# in 10-minute parts (about 2.4 MB each), so an hour-long call is six requests.
SEGMENT_SECONDS = 600
DIRECT_LIMIT = 24 * 1024 * 1024
WHISPER_PROMPT = (
    "Business discovery call between NovuLabs, a Pakistani software company, and a client. "
    "English and Urdu. Software, ERP, government, banking, integration, proposal."
)
FFMPEG_TIMEOUT = 900


def _enqueue_transcribe_default(meeting_id: uuid.UUID) -> None:
    from app.workers.tasks import transcribe_meeting

    transcribe_meeting.apply_async(args=[str(meeting_id)], queue="ai")


def _enqueue_notes_default(meeting_id: uuid.UUID) -> None:
    from app.workers.tasks import meeting_notes

    meeting_notes.apply_async(args=[str(meeting_id)], queue="ai")


# Replaced in tests so the AI steps run inline.
enqueue_transcribe: Callable[[uuid.UUID], None] = _enqueue_transcribe_default
enqueue_notes: Callable[[uuid.UUID], None] = _enqueue_notes_default


def get_meeting(db: Session, meeting_id: uuid.UUID) -> Meeting:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        raise NotFound("Meeting not found")
    return meeting


def list_meetings(db: Session, opp_id: uuid.UUID) -> list[Meeting]:
    return list(
        db.scalars(
            select(Meeting)
            .where(Meeting.opportunity_id == opp_id)
            .order_by(Meeting.scheduled_at.desc().nulls_last(), Meeting.created_at.desc())
        )
    )


def is_confidential(db: Session, opp: Opportunity) -> bool:
    if opp.confidential:
        return True
    account = db.get(Account, opp.account_id) if opp.account_id else None
    return bool(account and account.confidential)


def _check(data: dict[str, Any]) -> None:
    if data.get("type") is not None and data["type"] not in MEETING_TYPES:
        raise AppError(f"Unknown meeting type '{data['type']}'", code="validation_error")


def create_meeting(db: Session, opp: Opportunity, data: dict[str, Any], user: User) -> Meeting:
    _check(data)
    meeting = Meeting(
        opportunity_id=opp.id,
        type=data.get("type") or "discovery",
        scheduled_at=data.get("scheduled_at"),
        attendees=data.get("attendees") or [],
        pasted_notes=data.get("pasted_notes"),
        created_by=user.id,
    )
    db.add(meeting)
    db.flush()
    if data.get("held_at"):
        mark_held(db, meeting, data["held_at"], user, commit=False)
    db.commit()
    return meeting


def update_meeting(db: Session, meeting: Meeting, changes: dict[str, Any], user: User) -> Meeting:
    _check(changes)
    for key in ("type", "scheduled_at", "attendees", "pasted_notes"):
        if key in changes:
            setattr(meeting, key, changes[key])
    if changes.get("held_at") and meeting.held_at is None:
        mark_held(db, meeting, changes["held_at"], user, commit=False)
    elif "held_at" in changes and changes["held_at"] is not None:
        meeting.held_at = changes["held_at"]
    db.commit()
    return meeting


def mark_held(
    db: Session, meeting: Meeting, held_at: datetime | None, user: User, *, commit: bool = True
) -> Meeting:
    """The call happened. A discovery call starts the proposal SLA (AA-08) and moves the
    opportunity to the Discovery call stage."""
    meeting.held_at = held_at or utcnow()
    opp = pipeline_service.get_opportunity(db, meeting.opportunity_id)
    if meeting.type == "discovery":
        proposal_service.start_sla(db, opp, meeting.held_at)
        db.flush()
        pipeline_service.advance_stage(db, opp, "discovery_call", user)
    if commit:
        db.commit()
    return meeting


# ------------------------------------------------------------------ recording (AA-05)
def attach_recording(db: Session, meeting: Meeting, data: bytes, filename: str) -> Meeting:
    opp = pipeline_service.get_opportunity(db, meeting.opportunity_id)
    if is_confidential(db, opp):
        raise AppError(
            "This account is confidential: call audio is not sent to the AI (Section 7). "
            "Paste your own notes instead.",
            code="confidential",
            status_code=409,
        )
    stored = file_service.save_audio(db, data, filename)
    meeting.recording_file_id = stored.id
    meeting.transcript_status = "pending"
    meeting.ai_error = None
    db.commit()
    enqueue_transcribe(meeting.id)
    return meeting


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


def split_audio(path: Path, workdir: Path) -> list[Path]:
    """16 kHz mono MP3 parts of at most SEGMENT_SECONDS, made with ffmpeg."""
    exe = ffmpeg_path()
    if exe is None:
        raise AppError("ffmpeg is not installed", code="ffmpeg_missing")
    pattern = workdir / "part%03d.mp3"
    cmd = [
        exe,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "32k",
        "-f",
        "segment",
        "-segment_time",
        str(SEGMENT_SECONDS),
        str(pattern),
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=FFMPEG_TIMEOUT, check=False)  # noqa: S603
    parts = sorted(workdir.glob("part*.mp3"))
    if result.returncode != 0 or not parts:
        err = result.stderr.decode("utf-8", errors="replace")[-300:]
        raise AppError(f"Could not read the recording: {err}", code="audio_error")
    return parts


def audio_parts(stored: StoredFile, workdir: Path) -> list[tuple[str, bytes]]:
    """(filename, bytes) pieces small enough for Whisper."""
    path = file_service.absolute_path(stored)
    if ffmpeg_path() is not None:
        return [(p.name, p.read_bytes()) for p in split_audio(path, workdir)]
    if stored.size > DIRECT_LIMIT:
        raise AppError(
            "ffmpeg is not installed, so recordings over 24 MB cannot be split. "
            "Install ffmpeg or upload a shorter or compressed file.",
            code="ffmpeg_missing",
        )
    ext = (stored.mime_type.split("/")[-1] or "mp3").replace("x-", "").replace("mpeg", "mp3")
    return [(f"recording.{ext}", path.read_bytes())]


def transcribe(db: Session, meeting_id: uuid.UUID, llm: LLMService | None = None) -> str:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None or meeting.recording_file_id is None:
        return "deleted"
    opp = db.get(Opportunity, meeting.opportunity_id)
    if opp is None or is_confidential(db, opp):
        meeting.transcript_status = "needs_review"
        meeting.ai_error = "Confidential account: the recording is not sent to the AI."
        db.commit()
        return meeting.transcript_status
    stored = db.get(StoredFile, meeting.recording_file_id)
    if stored is None:
        return "deleted"
    llm = llm or LLMService(db)
    meeting.transcript_status = "running"
    db.commit()
    texts: list[str] = []
    try:
        with tempfile.TemporaryDirectory(prefix="ndr-audio-") as tmp:
            for name, audio in audio_parts(stored, Path(tmp)):
                part = llm.transcribe(audio, name, prompt=WHISPER_PROMPT)
                texts.append(part.text.strip())
    except AppError as exc:
        meeting.transcript_status, meeting.ai_error = "failed", exc.message
        db.commit()
        return meeting.transcript_status
    except AIUnavailable as exc:
        meeting.transcript_status, meeting.ai_error = "ai_unavailable", str(exc)
        db.commit()
        return meeting.transcript_status
    except (QuotaWait, QuotaExhausted) as exc:
        meeting.transcript_status, meeting.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    meeting.transcript = "\n\n".join(t for t in texts if t)
    meeting.transcript_status = "done"
    meeting.ai_error = None
    meeting.notes_status = "pending"
    db.commit()
    enqueue_notes(meeting.id)
    return meeting.transcript_status


# ------------------------------------------------------------------ call notes (AA-05)
def request_notes(db: Session, meeting: Meeting, pasted_notes: str | None = None) -> Meeting:
    if pasted_notes is not None:
        meeting.pasted_notes = pasted_notes
    if not (meeting.transcript or meeting.pasted_notes or "").strip():
        raise AppError("Add a transcript or paste notes first", code="no_notes")
    meeting.notes_status = "pending"
    meeting.ai_error = None
    db.commit()
    enqueue_notes(meeting.id)
    return meeting


def make_notes(db: Session, meeting_id: uuid.UUID, llm: LLMService | None = None) -> str:
    meeting = db.get(Meeting, meeting_id)
    if meeting is None:
        return "deleted"
    opp = db.get(Opportunity, meeting.opportunity_id)
    if opp is None or is_confidential(db, opp):
        meeting.notes_status = "needs_review"
        meeting.ai_error = "Confidential account: notes are not sent to the AI (Section 7)."
        db.commit()
        return meeting.notes_status
    source = "\n\n".join(
        part
        for part in (
            f"Transcript:\n{meeting.transcript}" if meeting.transcript else "",
            f"Architect's notes:\n{meeting.pasted_notes}" if meeting.pasted_notes else "",
        )
        if part
    )
    if not source:
        meeting.notes_status = "failed"
        meeting.ai_error = "Nothing to summarise"
        db.commit()
        return meeting.notes_status
    account = db.get(Account, opp.account_id) if opp.account_id else None
    llm = llm or LLMService(db)
    try:
        run = llm.run(
            "call_notes",
            {
                "meeting_type": meeting.type.replace("_", " "),
                "client": account.name if account else opp.title,
                "transcript": source[:60_000],
            },
            data_level="internal",
            known_names=kb_service.known_names(db),
            entity_type="meeting",
            entity_id=meeting.id,
        )
    except AIUnavailable as exc:
        meeting.notes_status, meeting.ai_error = "ai_unavailable", str(exc)
        db.commit()
        return meeting.notes_status
    except (QuotaWait, QuotaExhausted) as exc:
        meeting.notes_status, meeting.ai_error = "waiting_quota", str(exc)
        db.commit()
        raise
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        meeting.notes_status = "waiting_quota"
        db.commit()
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        meeting.notes_status = "needs_review"
        meeting.ai_error = (
            "call_notes: AI output failed validation; " + "; ".join(run.errors[-3:])
        )[:2000]
        db.commit()
        return meeting.notes_status
    meeting.notes = run.output
    meeting.notes_status = "done"
    meeting.ai_error = None
    db.commit()
    return meeting.notes_status


def edit_notes(db: Session, meeting: Meeting, notes: dict[str, Any]) -> Meeting:
    """The architect corrects the AI notes; the edit is what proposals use."""
    meeting.notes = {**(meeting.notes or {}), **notes, "edited": True}
    meeting.notes_status = "done"
    db.commit()
    return meeting
