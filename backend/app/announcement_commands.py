"""Plain-text announcement commands for the addressed channel API."""
from uuid import UUID
from fastapi import HTTPException
from sqlalchemy import select
from app.db.events import append_event
from app.db.models import GameEvent, ScheduledAnnouncement


async def send_announcement(db, room, ref, user, body):
    if room.owner_user_id != user.id:
        raise HTTPException(status_code=403, detail='Chỉ quản trò được đăng thông báo')
    request = {'channel_id':str(ref.id), 'text':body.text, 'publish_timing':body.publish_timing}
    prior = await db.scalar(select(GameEvent).where(GameEvent.room_id == room.id,
        GameEvent.client_request_id == body.client_request_id))
    if prior is not None:
        if prior.kind != 'event.announcement_message_decided' or prior.actor_user_id != user.id or prior.payload.get('request') != request:
            raise HTTPException(status_code=409, detail='Mã yêu cầu đã dùng cho thao tác khác')
        return dict(source_kind=prior.payload['source_kind'],id=UUID(prior.payload['source_id']),repeated=True)
    if room.status == 'finished':
        raise HTTPException(status_code=409, detail='Ván đã kết thúc; thông báo chỉ đọc')
    if body.publish_timing == 'next_phase' and room.status != 'playing':
        raise HTTPException(status_code=409, detail='Chỉ hẹn chuyển pha khi ván đang chơi')
    decision = await append_event(db,room.id,user.id,'event.announcement_message_decided','host',{'request':request},
        client_request_id=body.client_request_id)
    payload = dict(text=body.text,kind='general',related_player=None,source_player=None)
    if body.publish_timing == 'next_phase':
        db.add(ScheduledAnnouncement(id=decision.id,room_id=room.id,kind='custom',payload=payload))
        source_id, source_kind = decision.id, 'scheduled_announcement'
    else:
        event = await append_event(db,room.id,user.id,'event.custom_announcement','room',
            {**payload,'phase_type':room.phase_type,'round_number':room.round_number})
        source_id, source_kind = event.id, 'announcement'
    decision.payload = {**decision.payload,'source_id':str(source_id),'source_kind':source_kind}
    await db.commit()
    return dict(source_kind=source_kind,id=source_id,repeated=False)
