"""Only immutable, already-public vote activity participates in opaque cursors."""
from fastapi import HTTPException
from sqlalchemy import func, literal, select, true

from app.chat import ChatMessageOutput, ChatPage
from app.db.models import User, VoteActivity, VoteRound


async def read_vote_page(db,room,round_id=None,*,before=None,after=None,updates=None,limit=30,anchor=None):
    source=VoteActivity
    filters=[source.room_id==room.id]
    if round_id is not None:filters.append(source.vote_round_id==round_id)
    highwater=select(func.coalesce(func.max(source.updated_sequence),0)).where(*filters).scalar_subquery()
    anchor_sequence=None
    if anchor is not None:
        if anchor[0]!='vote_activity':
            raise HTTPException(status_code=404,detail='Không tìm thấy diễn biến trong kênh')
        anchor_sequence=select(source.sequence).where(*filters,source.id==anchor[1]).correlate(None).scalar_subquery()
        filters.append(source.sequence>=anchor_sequence)
    if before is not None:filters.append(source.sequence<before)
    if after is not None:filters.append(source.sequence>after)
    if updates is not None:filters.append(source.updated_sequence>updates)
    ascending=after is not None or updates is not None or anchor is not None
    column=source.updated_sequence if updates is not None else source.sequence
    page=select(source,User.display_name.label('sender_name'),VoteRound.day_number).outerjoin(
        User,User.id==source.sender_user_id).join(VoteRound,VoteRound.id==source.vote_round_id)\
        .where(*filters).order_by(column.asc() if ascending else column.desc()).limit(limit+1).cte('vote_page')
    boundary=select(highwater.label('cursor'),(anchor_sequence if anchor_sequence is not None else literal(0))
        .label('anchor')).cte('vote_boundary')
    order=page.c.updated_sequence if updates is not None else page.c.sequence
    rows=(await db.execute(select(page,boundary.c.cursor,boundary.c.anchor).select_from(
        boundary.outerjoin(page,true())).order_by(order.asc() if ascending else order.desc()))).mappings().all()
    cursor=rows[0]['cursor']
    if anchor is not None and rows[0]['anchor'] is None:
        raise HTTPException(status_code=404,detail='Không tìm thấy diễn biến trong kênh')
    rows=[row for row in rows if row['id'] is not None]
    more=len(rows)>limit;selected=rows[:limit]
    ordered=selected if ascending else list(reversed(selected))
    messages=[ChatMessageOutput(source_kind='vote_activity',id=row['id'],event_id=row['event_id'],
        sequence=row['sequence'],updated_sequence=row['updated_sequence'],channel='common',
        team_label=None,participant_user_id=None,sender_user_id=row['sender_user_id'] or room.owner_user_id,
        sender_name=row['sender_name'] or 'Hệ thống',system=row['sender_user_id'] is None,
        text=row['text'],created_at=row['created_at'],phase_type='day',round_number=row['day_number']) for row in ordered]
    return ChatPage(messages=messages,room_cursor=cursor,
        next_before_sequence=selected[0]['sequence'] if anchor is not None and selected else
            selected[-1]['sequence'] if more and not ascending else None,
        next_after_sequence=selected[-1]['sequence'] if more and (after is not None or anchor is not None) else None,
        next_after_updated_sequence=selected[-1]['updated_sequence'] if more and updates is not None else None)
