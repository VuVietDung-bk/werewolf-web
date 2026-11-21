"""Scoped announcement snapshots using the shared opaque timeline protocol."""
from fastapi import HTTPException
from sqlalchemy import func, literal, select, true

from app.chat import ChatMessageOutput, ChatPage
from app.db.models import ContentRevision, GameEvent, NoticeMessage, User
from app.notice_projection import notice_text


async def read_notice_page(db, room, *, before=None, after=None, updates=None, limit=30,
                           tombstones=False, anchor=None):
    source = NoticeMessage
    finished = room.status == 'finished'
    filters = [source.room_id == room.id]
    highwater = select(func.coalesce(func.max(source.updated_sequence), 0)).where(*filters).scalar_subquery()
    anchor_sequence = None
    if anchor is not None:
        if anchor[0] != 'announcement':
            raise HTTPException(status_code=404, detail='Không tìm thấy tin trong kênh')
        anchor_query = select(source.sequence).outerjoin(ContentRevision,
            ContentRevision.source_event_id == source.event_id).where(*filters, source.id == anchor[1])
        if not finished:
            anchor_query = anchor_query.where(ContentRevision.deleted_at.is_(None))
        anchor_sequence = anchor_query.correlate(None).scalar_subquery()
        filters.append(source.sequence >= anchor_sequence)
    if before is not None: filters.append(source.sequence < before)
    if after is not None: filters.append(source.sequence > after)
    if updates is not None: filters.append(source.updated_sequence > updates)
    if updates is None and not finished and not tombstones:
        filters.append(ContentRevision.deleted_at.is_(None))
    ascending = after is not None or updates is not None or anchor is not None
    sort = source.updated_sequence if updates is not None else source.sequence
    page = select(source, User.display_name.label('sender_name'),
        ContentRevision.edited_at, ContentRevision.deleted_at,
        GameEvent.kind, GameEvent.payload).join(User, User.id == source.sender_user_id)\
        .join(GameEvent, GameEvent.id == source.event_id)\
        .outerjoin(ContentRevision, ContentRevision.source_event_id == source.event_id)\
        .where(*filters).order_by(sort.asc() if ascending else sort.desc()).limit(limit + 1).cte('notice_page')
    boundary = select(highwater.label('cursor'),
        (anchor_sequence if anchor_sequence is not None else literal(0)).label('anchor')).cte('notice_boundary')
    order = page.c.updated_sequence if updates is not None else page.c.sequence
    rows = (await db.execute(select(page, boundary.c.cursor, boundary.c.anchor).select_from(
        boundary.outerjoin(page, true())).order_by(order.asc() if ascending else order.desc()))).mappings().all()
    cursor = rows[0]['cursor']
    if anchor is not None and rows[0]['anchor'] is None:
        raise HTTPException(status_code=404, detail='Không tìm thấy tin trong kênh')
    rows = [row for row in rows if row['id'] is not None]
    more = len(rows) > limit
    selected = rows[:limit]
    ordered = selected if ascending else list(reversed(selected))
    histories = {}
    originals = {str(row['id']): row for row in selected}
    if finished and originals:
        revisions = (await db.scalars(select(GameEvent).where(GameEvent.room_id == room.id,
            GameEvent.kind == 'content.revision_decided',
            GameEvent.payload['request']['source_event_id'].astext.in_(list(originals)))
            .order_by(GameEvent.sequence))).all()
        for revision in revisions:
            request = revision.payload['request']
            source_row = originals[request['source_event_id']]
            text = revision.payload.get('new_text')
            if request['action'] == 'edit' and not request.get('full_notice'):
                text = notice_text(source_row['kind'], source_row['payload'], text, edited=True)
            histories.setdefault(request['source_event_id'], []).append(dict(
                action=request['action'], text=text, created_at=revision.created_at.isoformat()))
    messages = [ChatMessageOutput(source_kind='announcement', id=row['id'],event_id=row['event_id'],
        sequence=row['sequence'],updated_sequence=row['updated_sequence'],channel='common',
        team_label=None,participant_user_id=None,sender_user_id=row['sender_user_id'],sender_name=row['sender_name'],
        text='' if row['deleted_at'] else row['current_text'],created_at=row['created_at'],
        edited_at=row['edited_at'],deleted=bool(row['deleted_at']),phase_type=row['payload'].get('phase_type'),
        round_number=row['payload'].get('round_number'),
        history=[dict(action='send',text=row['text'],created_at=row['created_at'].isoformat()),
                 *histories.get(str(row['id']), [])] if finished else None) for row in ordered]
    return ChatPage(messages=messages, room_cursor=cursor,
        next_before_sequence=(selected[0]['sequence'] if anchor and selected else
            selected[-1]['sequence'] if more and not ascending else None),
        next_after_sequence=selected[-1]['sequence'] if more and (after is not None or anchor is not None) else None,
        next_after_updated_sequence=selected[-1]['updated_sequence'] if more and updates is not None else None)
