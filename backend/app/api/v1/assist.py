"""Architect Assist API (AA-01..AA-08): inquiries, the opportunity workspace, meetings,
NDAs, proposals with versions and approval, holidays and document templates.

Permission matrix row "Architect Assist and proposals": Admin W, Director A, Architect W,
BD Executive R, Bid Coordinator R, Marketing none. Holidays and templates are settings
(Settings W).
"""

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.accounts import Account, Contact, Opportunity
from app.models.assist import Holiday, Inquiry, Proposal
from app.models.core import StoredFile, User
from app.schemas.assist import (
    Decision,
    ExportOut,
    FirstContactIn,
    HolidayIn,
    HolidayOut,
    InquiryCreate,
    InquiryOut,
    InquiryUpdate,
    MeetingCreate,
    MeetingOut,
    MeetingUpdate,
    NdaCreate,
    NdaOut,
    NdaStatus,
    NotesEdit,
    NotesRequest,
    Outcome,
    ProposalCreate,
    ProposalOut,
    ReplyDraft,
    TemplateInfo,
    VersionCreate,
    VersionOut,
    VersionUpdate,
    WorkspaceOut,
)
from app.schemas.common import Page
from app.services import (
    documents,
    file_service,
    inquiry_service,
    meeting_service,
    nda_service,
    pipeline_service,
    proposal_service,
    settings_service,
)

router = APIRouter(tags=["architect-assist"])

Reader = Annotated[User, Depends(require(Area.ARCHITECT_ASSIST, Level.R))]
Writer = Annotated[User, Depends(require(Area.ARCHITECT_ASSIST, Level.W))]
Approver = Annotated[User, Depends(require(Area.ARCHITECT_ASSIST, Level.A))]
SettingsWriter = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]

MAX_DOC = 10 * 1024 * 1024


# ------------------------------------------------------------------ helpers
def _inquiry_out(db: DB, inquiries: list[Inquiry]) -> list[InquiryOut]:
    user_ids = {i.assigned_architect_id for i in inquiries if i.assigned_architect_id}
    user_ids |= {i.first_contact_by for i in inquiries if i.first_contact_by}
    account_ids = {i.account_id for i in inquiries if i.account_id}
    names = (
        dict(db.execute(select(User.id, User.name).where(User.id.in_(user_ids))).all())
        if user_ids
        else {}
    )
    accounts = (
        dict(db.execute(select(Account.id, Account.name).where(Account.id.in_(account_ids))).all())
        if account_ids
        else {}
    )
    out = []
    for i in inquiries:
        item = InquiryOut.model_validate(i)
        item.architect_name = (
            names.get(i.assigned_architect_id) if i.assigned_architect_id else None
        )
        item.account_name = accounts.get(i.account_id) if i.account_id else None
        item.first_contact_by_name = names.get(i.first_contact_by) if i.first_contact_by else None
        out.append(item)
    return out


def _proposal_out(db: DB, proposal: Proposal) -> ProposalOut:
    out = ProposalOut.model_validate(proposal)
    out.sla = proposal_service.sla_state(db, proposal)
    out.versions = [VersionOut.model_validate(v) for v in proposal_service.versions(db, proposal)]
    return out


def _read_upload(file: UploadFile, limit: int) -> bytes:
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise AppError("File too large", code="file_too_large", status_code=413)
    return data


def _opp(db: DB, opp_id: uuid.UUID) -> Opportunity:
    return pipeline_service.get_opportunity(db, opp_id)


# ------------------------------------------------------------------ inquiries (AA-01..03)
@router.get("/inquiries", response_model=Page[InquiryOut])
def list_inquiries(
    user: Reader,
    db: DB,
    paging: Paging,
    status: str | None = None,
    channel: str | None = None,
    mine: bool = False,
) -> Page[InquiryOut]:
    q = select(Inquiry)
    if status:
        q = q.where(Inquiry.status == status)
    if channel:
        q = q.where(Inquiry.channel == channel)
    if mine:
        q = q.where(Inquiry.assigned_architect_id == user.id)
    if paging.q:
        q = q.where(inquiry_service.search_filter(paging.q))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = list(
        db.scalars(
            q.order_by(Inquiry.received_at.desc()).offset(paging.offset).limit(paging.page_size)
        )
    )
    return Page(
        items=_inquiry_out(db, rows), total=total, page=paging.page, page_size=paging.page_size
    )


@router.post("/inquiries", response_model=InquiryOut, status_code=201)
def create_inquiry(body: InquiryCreate, user: Writer, db: DB) -> InquiryOut:
    """Manual entry for WhatsApp and phone inquiries (AA-01)."""
    data = body.model_dump()
    inquiry, created = inquiry_service.create_inquiry(
        db, data, channel=body.channel, raw={"entered_by": str(user.id)}, user=user
    )
    if not created:
        raise Conflict("This inquiry was already recorded")
    return _inquiry_out(db, [inquiry])[0]


@router.get("/inquiries/architects")
def architects(_: Reader, db: DB) -> list[dict[str, Any]]:
    """Architects and their open workload, for routing (AA-03)."""
    return [
        {"id": a.id, "name": a.name, "workload": inquiry_service.workload(db, a.id)}
        for a in inquiry_service.architects(db)
    ]


@router.get("/inquiries/{inquiry_id}", response_model=InquiryOut)
def get_inquiry(inquiry_id: uuid.UUID, _: Reader, db: DB) -> InquiryOut:
    return _inquiry_out(db, [inquiry_service.get_inquiry(db, inquiry_id)])[0]


@router.patch("/inquiries/{inquiry_id}", response_model=InquiryOut)
def update_inquiry(inquiry_id: uuid.UUID, body: InquiryUpdate, _: Writer, db: DB) -> InquiryOut:
    inquiry = inquiry_service.get_inquiry(db, inquiry_id)
    if body.assigned_architect_id is not None:
        inquiry_service.reassign(db, inquiry, body.assigned_architect_id)
    if body.status is not None:
        inquiry_service.update_status(db, inquiry, body.status)
    return _inquiry_out(db, [inquiry])[0]


@router.post("/inquiries/{inquiry_id}/first-contact", response_model=InquiryOut)
def first_contact(inquiry_id: uuid.UUID, body: FirstContactIn, user: Writer, db: DB) -> InquiryOut:
    """ENG-05: "First contact made". The elapsed time since the inquiry came in is shown on
    the Inquiries list and is the pilot's speed-to-lead figure."""
    inquiry = inquiry_service.get_inquiry(db, inquiry_id)
    inquiry_service.mark_first_contact(db, inquiry, user, body.at)
    return _inquiry_out(db, [inquiry])[0]


@router.post("/inquiries/{inquiry_id}/brief", response_model=InquiryOut, status_code=202)
def rerun_brief(inquiry_id: uuid.UUID, _: Writer, db: DB) -> InquiryOut:
    """Run the research brief again (AA-02), e.g. after adding an AI key."""
    inquiry = inquiry_service.get_inquiry(db, inquiry_id)
    inquiry.brief_status, inquiry.brief_error = "pending", None
    db.commit()
    inquiry_service.enqueue_brief(inquiry.id)
    db.refresh(inquiry)
    return _inquiry_out(db, [inquiry])[0]


@router.get("/inquiries/{inquiry_id}/reply-draft", response_model=ReplyDraft)
def reply_draft(inquiry_id: uuid.UUID, _: Reader, db: DB) -> ReplyDraft:
    """Text to copy into a reply. The system never sends it (C6)."""
    return ReplyDraft(
        text=inquiry_service.reply_draft(db, inquiry_service.get_inquiry(db, inquiry_id))
    )


# ------------------------------------------------------------------ workspace
@router.get("/opportunities/{opp_id}/workspace", response_model=WorkspaceOut)
def workspace(opp_id: uuid.UUID, user: Reader, db: DB) -> WorkspaceOut:
    opp = _opp(db, opp_id)
    account = db.get(Account, opp.account_id) if opp.account_id else None
    contact = db.get(Contact, opp.primary_contact_id) if opp.primary_contact_id else None
    owner = db.get(User, opp.owner_id) if opp.owner_id else None
    inquiries = list(
        db.scalars(
            select(Inquiry)
            .where(Inquiry.opportunity_id == opp.id)
            .order_by(Inquiry.received_at.desc())
        )
    )
    proposal = proposal_service.for_opportunity(db, opp.id)
    return WorkspaceOut(
        opportunity={
            "id": opp.id,
            "title": opp.title,
            "stage": opp.stage,
            "value": float(opp.value) if opp.value is not None else None,
            "currency": opp.currency,
            "source": opp.source,
            "owner_id": opp.owner_id,
            "owner_name": owner.name if owner else None,
            "confidential": meeting_service.is_confidential(db, opp),
            "account_id": opp.account_id,
        },
        account=(
            {
                "id": account.id,
                "name": account.name,
                "website": account.website,
                "city": account.city,
                "confidential": account.confidential,
            }
            if account
            else None
        ),
        contact=(
            {
                "id": contact.id,
                "name": contact.name,
                "designation": contact.designation,
                "email": contact.email,
                "phone": contact.phone,
            }
            if contact
            else None
        ),
        inquiries=_inquiry_out(db, inquiries),
        meetings=[MeetingOut.model_validate(m) for m in meeting_service.list_meetings(db, opp.id)],
        ndas=[NdaOut.model_validate(n) for n in nda_service.list_ndas(db, opp.id)],
        proposal=_proposal_out(db, proposal) if proposal else None,
        can_write=has_permission(user.roles, Area.ARCHITECT_ASSIST, Level.W),
        can_approve=has_permission(user.roles, Area.ARCHITECT_ASSIST, Level.A),
    )


# ------------------------------------------------------------------ meetings (AA-03, AA-05)
@router.get("/opportunities/{opp_id}/meetings", response_model=list[MeetingOut])
def list_meetings(opp_id: uuid.UUID, _: Reader, db: DB) -> list[MeetingOut]:
    return [MeetingOut.model_validate(m) for m in meeting_service.list_meetings(db, opp_id)]


@router.post("/opportunities/{opp_id}/meetings", response_model=MeetingOut, status_code=201)
def create_meeting(opp_id: uuid.UUID, body: MeetingCreate, user: Writer, db: DB) -> MeetingOut:
    meeting = meeting_service.create_meeting(db, _opp(db, opp_id), body.model_dump(), user)
    return MeetingOut.model_validate(meeting)


@router.patch("/meetings/{meeting_id}", response_model=MeetingOut)
def update_meeting(meeting_id: uuid.UUID, body: MeetingUpdate, user: Writer, db: DB) -> MeetingOut:
    meeting = meeting_service.get_meeting(db, meeting_id)
    changes = body.model_dump(exclude_unset=True)
    return MeetingOut.model_validate(meeting_service.update_meeting(db, meeting, changes, user))


@router.post("/meetings/{meeting_id}/held", response_model=MeetingOut)
def mark_held(meeting_id: uuid.UUID, user: Writer, db: DB) -> MeetingOut:
    """The call took place now; a discovery call starts the 5-business-day SLA (AA-08)."""
    meeting = meeting_service.get_meeting(db, meeting_id)
    if meeting.held_at is not None:
        raise Conflict("This meeting is already marked as held")
    return MeetingOut.model_validate(meeting_service.mark_held(db, meeting, None, user))


@router.post("/meetings/{meeting_id}/recording", response_model=MeetingOut, status_code=202)
def upload_recording(
    meeting_id: uuid.UUID, _: Writer, db: DB, file: Annotated[UploadFile, File()]
) -> MeetingOut:
    """AA-05: upload the call audio; it is transcribed with Whisper (English and Urdu)."""
    meeting = meeting_service.get_meeting(db, meeting_id)
    data = _read_upload(file, get_settings().max_audio_mb * 1024 * 1024)
    meeting = meeting_service.attach_recording(db, meeting, data, file.filename or "call")
    db.refresh(meeting)
    return MeetingOut.model_validate(meeting)


@router.post("/meetings/{meeting_id}/notes", response_model=MeetingOut, status_code=202)
def request_notes(meeting_id: uuid.UUID, body: NotesRequest, _: Writer, db: DB) -> MeetingOut:
    """AA-05: structured notes from the transcript and/or pasted notes."""
    meeting = meeting_service.get_meeting(db, meeting_id)
    meeting = meeting_service.request_notes(db, meeting, body.pasted_notes)
    db.refresh(meeting)
    return MeetingOut.model_validate(meeting)


@router.put("/meetings/{meeting_id}/notes", response_model=MeetingOut)
def edit_notes(meeting_id: uuid.UUID, body: NotesEdit, _: Writer, db: DB) -> MeetingOut:
    meeting = meeting_service.get_meeting(db, meeting_id)
    return MeetingOut.model_validate(meeting_service.edit_notes(db, meeting, body.notes))


# ------------------------------------------------------------------ NDA (AA-04)
@router.post("/opportunities/{opp_id}/nda", response_model=NdaOut, status_code=201)
def create_nda(opp_id: uuid.UUID, body: NdaCreate, user: Writer, db: DB) -> NdaOut:
    return NdaOut.model_validate(nda_service.generate(db, _opp(db, opp_id), user, body.fields))


@router.patch("/ndas/{nda_id}", response_model=NdaOut)
def nda_status(nda_id: uuid.UUID, body: NdaStatus, user: Writer, db: DB) -> NdaOut:
    nda = nda_service.get_nda(db, nda_id)
    return NdaOut.model_validate(nda_service.set_status(db, nda, body.status, user))


@router.post("/ndas/{nda_id}/signed", response_model=NdaOut)
def nda_signed(
    nda_id: uuid.UUID, user: Writer, db: DB, file: Annotated[UploadFile, File()]
) -> NdaOut:
    nda = nda_service.get_nda(db, nda_id)
    data = _read_upload(file, MAX_DOC)
    return NdaOut.model_validate(
        nda_service.attach_signed(db, nda, data, file.filename or "signed-nda", user)
    )


# ------------------------------------------------------------------ proposals (AA-06, AA-07)
@router.post("/opportunities/{opp_id}/proposals", response_model=ProposalOut, status_code=201)
def create_proposal(opp_id: uuid.UUID, body: ProposalCreate, user: Writer, db: DB) -> ProposalOut:
    opp = _opp(db, opp_id)
    existing = proposal_service.for_opportunity(db, opp.id)
    if existing is not None and existing.current_version:
        raise Conflict("This opportunity already has a proposal; add a version instead")
    proposal = proposal_service.create_proposal(
        db, opp, user, title=body.title, generate=body.generate
    )
    db.refresh(proposal)
    return _proposal_out(db, proposal)


@router.get("/proposals/{proposal_id}", response_model=ProposalOut)
def get_proposal(proposal_id: uuid.UUID, _: Reader, db: DB) -> ProposalOut:
    return _proposal_out(db, proposal_service.get_proposal(db, proposal_id))


@router.post("/proposals/{proposal_id}/versions", response_model=ProposalOut, status_code=201)
def new_version(proposal_id: uuid.UUID, body: VersionCreate, user: Writer, db: DB) -> ProposalOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.new_version(db, proposal, user, generate=body.generate, content=body.content)
    db.refresh(proposal)
    return _proposal_out(db, proposal)


@router.patch("/proposals/{proposal_id}/versions/{number}", response_model=VersionOut)
def edit_version(
    proposal_id: uuid.UUID, number: int, body: VersionUpdate, _: Writer, db: DB
) -> VersionOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    version = proposal_service.get_version(db, proposal, number)
    return VersionOut.model_validate(proposal_service.update_content(db, version, body.content))


@router.post("/proposals/{proposal_id}/versions/{number}/regenerate", response_model=VersionOut)
def regenerate(proposal_id: uuid.UUID, number: int, _: Writer, db: DB) -> VersionOut:
    """Ask the AI again for a draft version (e.g. after the notes changed)."""
    proposal = proposal_service.get_proposal(db, proposal_id)
    version = proposal_service.get_version(db, proposal, number)
    if version.status != "draft":
        raise Conflict("Only a draft version can be redrafted")
    version.ai_status, version.ai_error = "pending", None
    db.commit()
    proposal_service.enqueue_draft(version.id)
    db.refresh(version)
    return VersionOut.model_validate(version)


@router.post("/proposals/{proposal_id}/submit", response_model=ProposalOut)
def submit(proposal_id: uuid.UUID, user: Writer, db: DB) -> ProposalOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.submit(db, proposal, user)
    return _proposal_out(db, proposal)


@router.post("/proposals/{proposal_id}/approve", response_model=ProposalOut)
def approve(proposal_id: uuid.UUID, body: Decision, user: Approver, db: DB) -> ProposalOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.decide(db, proposal, user, approve=True, comments=body.comments)
    return _proposal_out(db, proposal)


@router.post("/proposals/{proposal_id}/return", response_model=ProposalOut)
def return_for_changes(
    proposal_id: uuid.UUID, body: Decision, user: Approver, db: DB
) -> ProposalOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.decide(db, proposal, user, approve=False, comments=body.comments)
    return _proposal_out(db, proposal)


@router.post("/proposals/{proposal_id}/export", response_model=ExportOut)
def export(
    proposal_id: uuid.UUID,
    _: Reader,
    db: DB,
    fmt: Annotated[str, Query(alias="format", pattern="^(docx|pdf)$")] = "docx",
    version: int | None = None,
) -> ExportOut:
    """DOCX or PDF in the NovuLabs template; download it from /files/{file_id}."""
    proposal = proposal_service.get_proposal(db, proposal_id)
    stored = proposal_service.export(db, proposal, fmt, version)
    return ExportOut(file_id=stored.id, filename=stored.original_name, format=fmt)


@router.post("/proposals/{proposal_id}/sent", response_model=ProposalOut)
def mark_sent(proposal_id: uuid.UUID, user: Writer, db: DB) -> ProposalOut:
    """Record that the approved proposal was sent to the client (by a person)."""
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.mark_sent(db, proposal, user)
    return _proposal_out(db, proposal)


@router.post("/proposals/{proposal_id}/outcome", response_model=ProposalOut)
def outcome(proposal_id: uuid.UUID, body: Outcome, user: Writer, db: DB) -> ProposalOut:
    proposal = proposal_service.get_proposal(db, proposal_id)
    proposal_service.set_outcome(db, proposal, body.outcome, user)
    return _proposal_out(db, proposal)


# ------------------------------------------------------------------ holidays (AA-08)
@router.get("/holidays", response_model=list[HolidayOut])
def list_holidays(_: Reader, db: DB) -> list[HolidayOut]:
    return [
        HolidayOut.model_validate(h) for h in db.scalars(select(Holiday).order_by(Holiday.date))
    ]


@router.post("/holidays", response_model=HolidayOut, status_code=201)
def add_holiday(body: HolidayIn, _: SettingsWriter, db: DB) -> HolidayOut:
    if db.scalar(select(Holiday.id).where(Holiday.date == body.date)):
        raise Conflict("That date is already a holiday")
    holiday = Holiday(date=body.date, name=body.name.strip())
    db.add(holiday)
    db.commit()
    return HolidayOut.model_validate(holiday)


@router.delete("/holidays/{holiday_id}", status_code=204)
def delete_holiday(holiday_id: uuid.UUID, _: SettingsWriter, db: DB) -> None:
    holiday = db.get(Holiday, holiday_id)
    if holiday is None:
        raise NotFound("Holiday not found")
    db.delete(holiday)
    db.commit()


# ------------------------------------------------------------------ templates (AA-04, AA-06)
def _template_info(db: DB, kind: str) -> TemplateInfo:
    file_id = settings_service.get(db, "architect_assist").get(f"{kind}_template_file_id")
    stored = db.get(StoredFile, uuid.UUID(str(file_id))) if file_id else None
    return TemplateInfo(
        kind=kind,
        custom=stored is not None,
        file_id=stored.id if stored else None,
        filename=stored.original_name if stored else None,
    )


def _kind(kind: str) -> str:
    if kind not in documents.TEMPLATE_KINDS:
        raise NotFound("Unknown template")
    return kind


@router.get("/architect-assist/templates", response_model=list[TemplateInfo])
def list_templates(_: Reader, db: DB) -> list[TemplateInfo]:
    return [_template_info(db, k) for k in documents.TEMPLATE_KINDS]


@router.get("/architect-assist/templates/{kind}/download")
def download_template(kind: str, _: Reader, db: DB) -> Response:
    """The template in use (uploaded or built-in), to edit in Word and upload again."""
    data = documents.template_bytes(db, _kind(kind))
    return Response(
        data,
        media_type=file_service.DOCX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{kind}-template.docx"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/architect-assist/templates/{kind}", response_model=TemplateInfo)
def upload_template(
    kind: str, _: SettingsWriter, db: DB, file: Annotated[UploadFile, File()]
) -> TemplateInfo:
    """Upload NovuLabs' own DOCX template. It must fill correctly with sample values."""
    kind = _kind(kind)
    data = _read_upload(file, MAX_DOC)
    stored = file_service.save_upload(db, data, file.filename or f"{kind}.docx")
    if stored.mime_type != file_service.DOCX_MIME:
        raise AppError("Upload a Word .docx file", code="unsupported_file_type", status_code=415)
    documents.check_template(kind, data)
    settings_service.update(db, {"architect_assist": {f"{kind}_template_file_id": str(stored.id)}})
    return _template_info(db, kind)


@router.delete("/architect-assist/templates/{kind}", response_model=TemplateInfo)
def reset_template(kind: str, _: SettingsWriter, db: DB) -> TemplateInfo:
    """Go back to the built-in template."""
    kind = _kind(kind)
    settings_service.update(db, {"architect_assist": {f"{kind}_template_file_id": None}})
    return _template_info(db, kind)


# Meeting and NDA lookups used by tests and the frontend.
@router.get("/meetings/{meeting_id}", response_model=MeetingOut)
def get_meeting(meeting_id: uuid.UUID, _: Reader, db: DB) -> MeetingOut:
    return MeetingOut.model_validate(meeting_service.get_meeting(db, meeting_id))


@router.get("/ndas/{nda_id}", response_model=NdaOut)
def get_nda(nda_id: uuid.UUID, _: Reader, db: DB) -> NdaOut:
    return NdaOut.model_validate(nda_service.get_nda(db, nda_id))
