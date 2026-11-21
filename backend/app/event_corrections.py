"""Append-only corrections for moderator and public game events."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, require_room_access, require_room_host
from app.db.events import append_event
from app.db.models import ContentRevision, GameEvent, Room, RoomMember, ScheduledAnnouncement, User
from app.db.session import get_db
from app.rooms import locked_host_room
from app.scheduled_announcements import cancel_scheduled

router = APIRouter(prefix="/api/rooms/{room_id}/game/events", tags=["game"])
AnnouncementKind = Literal["general", "death", "revival", "attack", "role", "vote", "other"]
LINKABLE_ANNOUNCEMENT_KINDS = {"player.kill", "player.revive", "player.add_effect",
                               "player.remove_effect", "player.change_role", "player.change_faction",
                               "player.change_team", "vote.decided"}


class PublicPerson(BaseModel):
    user_id: UUID
    display_name: str
    seat_number: int


class LinkableAnnouncementEvent(BaseModel):
    event_id: UUID
    sequence: int
    kind: str
    target_name: str | None
    created_at: datetime


class HostEvent(BaseModel):
    id: UUID
    sequence: int
    kind: str
    visibility: str
    payload: dict
    created_at: datetime


class PublicMetadata(BaseModel):
    @model_serializer(mode='wrap')
    def safe_metadata(self,handler):
        data=handler(self)
        for key in ('sequence','source_sequence'):
            if data.get(key) is None:data.pop(key,None)
        return data


class PublicCorrection(PublicMetadata):
    id: UUID
    sequence: int | None = None
    source_event_id: UUID
    source_sequence: int | None = None
    source_kind: str
    text: str
    created_at: datetime
    edited_at: datetime | None


class PublicAnnouncement(PublicMetadata):
    id: UUID
    sequence: int | None = None
    phase_type: str
    round_number: int
    text: str
    kind: AnnouncementKind
    related_player: PublicPerson | None
    source_player: PublicPerson | None
    created_at: datetime
    edited_at: datetime | None


class AnnouncementInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    text: str = Field(min_length=1, max_length=2000)
    kind: AnnouncementKind = "general"
    related_user_id: UUID | None = None
    source_user_id: UUID | None = None
    linked_event_id: UUID | None = None
    publish_timing: Literal["immediate", "next_phase"] = "immediate"

    @model_validator(mode="after")
    def strip_text(self):
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("Cần nội dung thông báo")
        return self


class AnnouncementOutput(BaseModel):
    event_id: UUID
    repeated: bool


class ScheduledAnnouncementOutput(BaseModel):
    version: int
    message: str
    id: UUID
    kind: Literal["status", "custom"]
    player_id: UUID | None
    text: str
    target_phase_type: Literal["day", "night"]
    target_round_number: int
    created_at: datetime


class CancelScheduledInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_request_id: UUID
    expected_version: int | None = Field(default=None, ge=1)


class EditScheduledInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_request_id: UUID
    expected_version: int = Field(ge=1)
    text: str = Field(max_length=2000)



async def public_person(db: AsyncSession, room_id: UUID, user_id: UUID | None) -> dict | None:
    if user_id is None:
        return None
    row = (await db.execute(select(RoomMember, User.display_name).join(
        User, User.id == RoomMember.user_id).where(
            RoomMember.room_id == room_id, RoomMember.user_id == user_id,
            RoomMember.left_at.is_(None)))).one_or_none()
    if row is None:
        raise HTTPException(status_code=422, detail="Người được nêu tên không thuộc phòng")
    member, name = row
    return {"user_id": str(user_id), "display_name": name, "seat_number": member.seat_number}


class CorrectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_request_id: UUID
    source_event_id: UUID
    reason: str = Field(min_length=1, max_length=1000)
    corrected_text: str = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def strip_text(self):
        self.reason = self.reason.strip()
        self.corrected_text = self.corrected_text.strip()
        if not self.reason or not self.corrected_text:
            raise ValueError("Cần lý do và nội dung đính chính")
        return self


class CorrectionOutput(BaseModel):
    event_id: UUID
    repeated: bool
    public_event_id: UUID | None


@router.get("/scheduled", response_model=list[ScheduledAnnouncementOutput])
async def pending_announcements(room_id: UUID, user: User = Depends(current_user),
                                db: AsyncSession = Depends(get_db)) -> list[ScheduledAnnouncementOutput]:
    await require_room_host(db, room_id, user.id)
    room = await db.get(Room, room_id)
    if room.status != "playing":
        return []
    next_phase = "night" if room.phase_type == "day" else "day"
    next_round = room.round_number + 1 if room.phase_type == "day" else room.round_number
    items = (await db.scalars(select(ScheduledAnnouncement).where(
        ScheduledAnnouncement.room_id == room_id
    ).order_by(ScheduledAnnouncement.created_at, ScheduledAnnouncement.id))).all()
    return [ScheduledAnnouncementOutput(
        id=item.id, kind=item.kind, player_id=item.player_id, version=item.version,
        message=(item.payload.get("public_cause") or "") if item.kind=="status" and item.payload.get("publish_notice",True)
          else (item.payload.get("public_message") or "") if item.kind=="status" else item.payload["text"],
        text=(f"{item.payload['display_name']}: "
              f"{'hồi sinh' if item.payload['is_alive'] else 'đã chết'}"
              if item.kind == "status" else item.payload["text"]),
        target_phase_type=next_phase, target_round_number=next_round,
        created_at=item.created_at) for item in items]


@router.post("/scheduled/{scheduled_id}/cancel", response_model=AnnouncementOutput)
async def cancel_pending_announcement(room_id: UUID, scheduled_id: UUID,
                                      body: CancelScheduledInput,
                                      user: User = Depends(current_user),
                                      db: AsyncSession = Depends(get_db)) -> AnnouncementOutput:
    room = await locked_host_room(db, room_id, user.id)
    prior = await db.scalar(select(GameEvent).where(
        GameEvent.room_id == room_id,
        GameEvent.client_request_id == body.client_request_id))
    if prior is not None:
        if (prior.kind != "event.scheduled_announcement_cancelled"
                or prior.actor_user_id != user.id
                or prior.payload.get("scheduled_event_id") != str(scheduled_id)
                or prior.payload.get("expected_version") != body.expected_version):
            raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
        return AnnouncementOutput(event_id=prior.id, repeated=True)
    if room.status != "playing":
        raise HTTPException(status_code=409, detail="Trận không ở trạng thái đang chơi")
    item = await db.get(ScheduledAnnouncement, scheduled_id)
    if item is None or item.room_id != room_id:
        raise HTTPException(status_code=404, detail="Không còn thông báo hẹn giờ")
    if body.expected_version is not None and item.version != body.expected_version:
        raise HTTPException(status_code=409, detail="Lịch đã thay đổi; hãy tải lại trước khi hủy")
    event = await cancel_scheduled(db, item, user.id, "Quản trò hủy lịch",
                                   client_request_id=body.client_request_id)
    if body.expected_version is not None:
        event.payload = {**event.payload, "expected_version":body.expected_version}
    await db.commit()
    return AnnouncementOutput(event_id=event.id, repeated=False)


@router.patch("/scheduled/{scheduled_id}", response_model=AnnouncementOutput)
async def edit_pending_announcement(room_id: UUID, scheduled_id: UUID, body: EditScheduledInput,
                                    user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    room = await locked_host_room(db,room_id,user.id)
    request = {"scheduled_id":str(scheduled_id), "expected_version":body.expected_version, "text":body.text.strip()}
    prior = await db.scalar(select(GameEvent).where(GameEvent.room_id==room_id,GameEvent.client_request_id==body.client_request_id))
    if prior is not None:
        if prior.kind != "event.scheduled_announcement_edited" or prior.actor_user_id!=user.id or prior.payload.get("request")!=request:
            raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
        return AnnouncementOutput(event_id=prior.id,repeated=True)
    if room.status!="playing":
        raise HTTPException(status_code=409,detail="Trận không ở trạng thái đang chơi")
    item = await db.get(ScheduledAnnouncement,scheduled_id)
    if item is None or item.room_id!=room_id:
        raise HTTPException(status_code=404,detail="Không còn thông báo hẹn giờ")
    if item.version!=body.expected_version:
        raise HTTPException(status_code=409,detail="Lịch đã thay đổi; hãy tải lại trước khi sửa")
    key = "text" if item.kind=="custom" else "public_cause" if item.payload.get("publish_notice",True) else "public_message"
    text = request["text"]
    if (key=="text" and not text) or (key=="public_cause" and len(text)>500):
        raise HTTPException(status_code=422,detail="Nội dung không hợp lệ")
    if text==(item.payload.get(key) or ""):
        raise HTTPException(status_code=409,detail="Nội dung chưa thay đổi")
    previous = item.payload.get(key)
    item.payload = {**item.payload,key:text or None}
    item.version += 1
    event = await append_event(db,room_id,user.id,"event.scheduled_announcement_edited","host",
        {"request":request,"previous_text":previous,"version":item.version},client_request_id=body.client_request_id)
    await db.commit()
    return AnnouncementOutput(event_id=event.id,repeated=False)


@router.get("/announcements", response_model=list[PublicAnnouncement])
async def public_announcements(room_id: UUID, user: User = Depends(current_user),
                               db: AsyncSession = Depends(get_db)) -> list[PublicAnnouncement]:
    host=await require_room_access(db, room_id, user.id)
    room=await db.get(Room,room_id)
    show_position=host or room.status=='finished'
    events = (await db.scalars(select(GameEvent).where(
        GameEvent.room_id == room_id, GameEvent.kind == "event.custom_announcement",
        GameEvent.visibility == "room",
    ).order_by(GameEvent.sequence))).all()
    revisions = {row.source_event_id: row for row in (await db.scalars(
        select(ContentRevision).where(ContentRevision.room_id == room_id,
                                      ContentRevision.source_event_id.in_([event.id for event in events]))
    )).all()} if events else {}
    return [PublicAnnouncement(
        id=event.id, sequence=event.sequence if show_position else None,
        phase_type=event.payload["phase_type"], round_number=event.payload["round_number"],
        kind=event.payload.get("kind", "general"),
        related_player=event.payload.get("related_player"),
        source_player=event.payload.get("source_player"),
        text=(revisions[event.id].current_text
              if event.id in revisions and revisions[event.id].edited_at
              else event.payload["text"]),
        created_at=event.created_at,
        edited_at=revisions[event.id].edited_at if event.id in revisions else None,
    ) for event in events if event.id not in revisions or revisions[event.id].deleted_at is None]


@router.get("/announcements/linkable-events", response_model=list[LinkableAnnouncementEvent])
async def linkable_announcement_events(room_id: UUID, user: User = Depends(current_user),
                                       db: AsyncSession = Depends(get_db)) -> list[LinkableAnnouncementEvent]:
    await require_room_host(db, room_id, user.id)
    events = (await db.scalars(select(GameEvent).where(
        GameEvent.room_id == room_id, GameEvent.actor_user_id == user.id,
        GameEvent.kind.in_(LINKABLE_ANNOUNCEMENT_KINDS)
    ).order_by(GameEvent.sequence.desc()).limit(50))).all()
    target_ids = {UUID(target_id) for event in events
                  if (target_id := event.payload.get("request", {}).get("user_id")
                      or event.payload.get("request", {}).get("target_user_id"))}
    names = dict((await db.execute(select(User.id, User.display_name).where(
        User.id.in_(target_ids)))).all()) if target_ids else {}
    return [LinkableAnnouncementEvent(
        event_id=event.id, sequence=event.sequence, kind=event.kind,
        target_name=names.get(UUID(target_id)) if (target_id :=
            event.payload.get("request", {}).get("user_id")
            or event.payload.get("request", {}).get("target_user_id")) else None,
        created_at=event.created_at,
    ) for event in events]


@router.post("/announcements", response_model=AnnouncementOutput)
async def publish_announcement(room_id: UUID, body: AnnouncementInput,
                               user: User = Depends(current_user),
                               db: AsyncSession = Depends(get_db)) -> AnnouncementOutput:
    room = await locked_host_room(db, room_id, user.id)
    request = {"text": body.text, "kind": body.kind,
               "related_user_id": str(body.related_user_id) if body.related_user_id else None,
               "source_user_id": str(body.source_user_id) if body.source_user_id else None,
               "linked_event_id": str(body.linked_event_id) if body.linked_event_id else None}
    if body.publish_timing == "next_phase":
        request["publish_timing"] = "next_phase"
    prior = await db.scalar(select(GameEvent).where(
        GameEvent.room_id == room_id, GameEvent.client_request_id == body.client_request_id))
    if prior is not None:
        if body.publish_timing == "next_phase":
            if (prior.kind != "event.announcement_scheduled"
                    or prior.actor_user_id != user.id or prior.payload.get("request") != request):
                raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
            return AnnouncementOutput(event_id=prior.id, repeated=True)
        if prior.kind == "event.custom_announcement" and request == {
            "text": prior.payload.get("text"), "kind": "general", "related_user_id": None,
            "source_user_id": None, "linked_event_id": None,
        }:
            return AnnouncementOutput(event_id=prior.id, repeated=True)
        if prior.kind != "event.announcement_decided" or prior.actor_user_id != user.id or prior.payload.get("request") != request:
            raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
        return AnnouncementOutput(event_id=UUID(prior.payload["public_event_id"]), repeated=True)
    if room.status != "playing":
        raise HTTPException(status_code=409, detail="Chỉ đăng thông báo khi trận đang chơi")
    related = await public_person(db, room_id, body.related_user_id)
    source = await public_person(db, room_id, body.source_user_id)
    if body.linked_event_id:
        linked = await db.get(GameEvent, body.linked_event_id)
        if (linked is None or linked.room_id != room_id or linked.actor_user_id != user.id
                or linked.kind not in LINKABLE_ANNOUNCEMENT_KINDS):
            raise HTTPException(status_code=422, detail="Thao tác hoặc quyết định vote liên kết không hợp lệ")
    if body.publish_timing == "next_phase":
        decision = await append_event(db, room_id, user.id, "event.announcement_scheduled", "host",
                                      {"request": request, "phase_type": room.phase_type,
                                       "round_number": room.round_number},
                                      client_request_id=body.client_request_id)
        db.add(ScheduledAnnouncement(id=decision.id, room_id=room_id, kind="custom",
                                     payload={"text": body.text, "kind": body.kind,
                                              "related_player": related, "source_player": source}))
        await db.commit()
        return AnnouncementOutput(event_id=decision.id, repeated=False)
    decision = await append_event(db, room_id, user.id, "event.announcement_decided", "host",
                                  {"request": request}, client_request_id=body.client_request_id)
    event = await append_event(db, room_id, user.id, "event.custom_announcement", "room",
                               {"text": body.text, "kind": body.kind,
                                "related_player": related, "source_player": source,
                                "phase_type": room.phase_type, "round_number": room.round_number})
    decision.payload = {**decision.payload, "public_event_id": str(event.id)}
    await db.commit()
    return AnnouncementOutput(event_id=event.id, repeated=False)


@router.get("/host", response_model=list[HostEvent])
async def host_events(room_id: UUID, user: User = Depends(current_user),
                      db: AsyncSession = Depends(get_db)) -> list[HostEvent]:
    await require_room_host(db, room_id, user.id)
    room = await db.get(Room, room_id)
    if room.status not in {"playing", "finished"}:
        raise HTTPException(status_code=409, detail="Trận chưa bắt đầu")
    events = (await db.scalars(select(GameEvent).where(GameEvent.room_id == room_id)
                               .order_by(GameEvent.sequence.desc()).limit(50))).all()
    return [HostEvent(id=event.id, sequence=event.sequence, kind=event.kind,
                      visibility=event.visibility, payload=event.payload,
                      created_at=event.created_at) for event in events]


@router.get("/public-corrections", response_model=list[PublicCorrection])
async def public_corrections(room_id: UUID, user: User = Depends(current_user),
                             db: AsyncSession = Depends(get_db)) -> list[PublicCorrection]:
    host=await require_room_access(db, room_id, user.id)
    room=await db.get(Room,room_id)
    show_position=host or room.status=='finished'
    events = (await db.scalars(select(GameEvent).where(
        GameEvent.room_id == room_id, GameEvent.kind == "event.public_correction",
        GameEvent.visibility == "room",
    ).order_by(GameEvent.sequence))).all()
    revisions = {row.source_event_id: row for row in (await db.scalars(
        select(ContentRevision).where(ContentRevision.room_id == room_id,
                                      ContentRevision.source_event_id.in_([event.id for event in events]))
    )).all()} if events else {}
    return [PublicCorrection(id=event.id, sequence=event.sequence if show_position else None,
                             source_event_id=UUID(event.payload["source_event_id"]),
                             source_sequence=event.payload["source_sequence"] if show_position else None,
                             source_kind=event.payload["source_kind"],
                             text=(revisions[event.id].current_text
                                   if event.id in revisions and revisions[event.id].edited_at
                                   else event.payload["text"]),
                             created_at=event.created_at,
                             edited_at=revisions[event.id].edited_at if event.id in revisions else None)
            for event in events if event.id not in revisions or revisions[event.id].deleted_at is None]


@router.post("/corrections", response_model=CorrectionOutput)
async def correct_event(room_id: UUID, body: CorrectionInput,
                        user: User = Depends(current_user),
                        db: AsyncSession = Depends(get_db)) -> CorrectionOutput:
    await require_room_host(db, room_id, user.id)
    room = (await db.scalars(select(Room).where(Room.id == room_id).with_for_update())).one()
    if room.status not in {"playing", "finished"}:
        raise HTTPException(status_code=409, detail="Trận chưa bắt đầu")
    request = {"source_event_id": str(body.source_event_id), "reason": body.reason,
               "corrected_text": body.corrected_text}
    prior = await db.scalar(select(GameEvent).where(
        GameEvent.room_id == room_id, GameEvent.client_request_id == body.client_request_id))
    if prior is not None:
        if prior.kind != "event.correction_decided" or prior.payload.get("request") != request:
            raise HTTPException(status_code=409, detail="Mã yêu cầu đã dùng cho thao tác khác")
        return CorrectionOutput(event_id=prior.id, repeated=True,
                                public_event_id=UUID(prior.payload["public_event_id"])
                                if prior.payload.get("public_event_id") else None)
    source = await db.scalar(select(GameEvent).where(
        GameEvent.id == body.source_event_id, GameEvent.room_id == room_id))
    if source is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện trong phòng")
    if source.visibility not in {"host", "room"}:
        raise HTTPException(status_code=409, detail="Sự kiện này chưa hỗ trợ đính chính")
    decision = await append_event(db, room_id, user.id, "event.correction_decided", "host",
                                  {"request": request, "source_sequence": source.sequence,
                                   "source_kind": source.kind},
                                  client_request_id=body.client_request_id)
    public_event_id = None
    if source.visibility == "room":
        public_event = await append_event(db, room_id, user.id, "event.public_correction", "room",
                                          {"source_event_id": str(source.id),
                                           "source_sequence": source.sequence,
                                           "source_kind": source.kind,
                                           "text": body.corrected_text})
        public_event_id = public_event.id
        decision.payload = {**decision.payload, "public_event_id": str(public_event_id)}
    await db.commit()
    return CorrectionOutput(event_id=decision.id, repeated=False, public_event_id=public_event_id)
