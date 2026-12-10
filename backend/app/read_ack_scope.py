"""Fresh ACK scope/source proof; postwait authority is still checked separately."""
from dataclasses import dataclass
from email.message import Message
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import ValidationError
from sqlalchemy import and_, bindparam, or_, select, true
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app import auth
from app.chat_access import (AuthenticatedChatAccess, ChatAccess, POSTGAME_POLICY_VERSION,
    _AUTH_CHANNEL_ACCESS_QUERY, authenticated_channel_access)
from app.db.models import (ChatMessage, ContentRevision, NoticeMessage, PrivateMessage,
    RoleRequest, Room, RoomDelivery, RoomMember, User, VoteActivity)
from app.db.session import request_db


@dataclass(frozen=True)
class ReadAckScope(AuthenticatedChatAccess):
    source_kind: str
    source_id: UUID
    source_row: tuple | None


_SOURCE_ID=bindparam('ack_scope_source',type_=ChatMessage.id.type)
_ALLOWED=or_(Room.owner_user_id==User.id,and_(RoomMember.user_id.is_not(None),
    RoomMember.consent_version==POSTGAME_POLICY_VERSION,
    or_(RoomMember.left_at.is_(None),Room.status=='finished')))


def statement(model):
    # LIMIT preserves a one-time authority guard before the unique source lookup.
    # It is a relational subquery, never a saved authorization/result cache.
    rows=select(model).where(model.room_id==Room.id,model.id==_SOURCE_ID,_ALLOWED).correlate(
        Room,RoomMember,User).limit(1).lateral('ack_s')
    source=aliased(model,rows)
    return _AUTH_CHANNEL_ACCESS_QUERY.add_columns(source,ContentRevision.deleted_at,
        RoomDelivery.position).outerjoin(source,true()).outerjoin(ContentRevision,
        ContentRevision.source_event_id==source.event_id).outerjoin(RoomDelivery,and_(
            RoomDelivery.room_id==Room.id,RoomDelivery.user_id==User.id,
            RoomDelivery.source_event_id==source.event_id))


_QUERIES={kind:statement(model) for kind,model in {'chat':ChatMessage,
    'private_message':PrivateMessage,'role_request':RoleRequest,'announcement':NoticeMessage,
    'vote_activity':VoteActivity}.items()}


async def load_scope(db,room_id,channel_id,token,kind,source_id):
    if not token:
        raise HTTPException(status_code=401,detail='Phiên không hợp lệ hoặc đã hết hạn')
    row=(await db.execute(_QUERIES[kind],{'joined_access_room':room_id,'joined_access_channel':channel_id,
        'auth_token_hash':auth.token_hash(token),'auth_checked_at':auth.now_utc(),'ack_scope_source':source_id})).one_or_none()
    if row is None:
        raise HTTPException(status_code=401,detail='Phiên không hợp lệ hoặc đã hết hạn')
    user=row[0]
    access=None if row[1] is None else ChatAccess(user.id,*row[1:7],resolved_channel_id=channel_id,resolved_channel=row[7])
    return ReadAckScope(user,access,kind,source_id,(row[8],row[9],row[10]) if row[8] is not None else None)


def authenticated_ack_scope_for(read_model):
    async def authenticated_ack_scope(request:Request,db:AsyncSession=request_db):
        try:
            rid=UUID(str(request.path_params['room_id']));cid=UUID(str(request.path_params['channel_id']))
        except ValueError:
            return await authenticated_channel_access(request,db)
        # Let the existing route validate malformed/absent/nonJSON bodies. This
        # optimization only inspects a JSON object already cached by FastAPI.
        content_type=request.headers.get('content-type')
        if not content_type:
            return await authenticated_channel_access(request,db)
        mime=Message();mime['content-type']=content_type
        subtype=mime.get_content_subtype()
        if mime.get_content_maintype()!='application' or not (subtype=='json' or subtype.endswith('+json')):
            return await authenticated_channel_access(request,db)
        try:
            raw=await request.json()
            # Wide invalid objects should go through the original validation once,
            # rather than constructing a large extra-field error twice.
            if not isinstance(raw,dict) or len(raw)>len(read_model.model_fields):
                return await authenticated_channel_access(request,db)
            body=read_model.model_validate(raw)
        except (ValueError,ValidationError):
            return await authenticated_channel_access(request,db)
        kind,source_id=body.visible_item_id.split(':')
        return await load_scope(db,rid,cid,request.cookies.get(auth.COOKIE_NAME),kind,UUID(source_id))
    return authenticated_ack_scope
