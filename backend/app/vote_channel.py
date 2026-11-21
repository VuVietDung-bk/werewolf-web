"""Public round discovery and mode-aware ballot commands; never expose host review."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import current_user, require_room_access
from app.db.models import Room, RoomMember, User, VoteRound
from app.db.session import get_db
from app.votes import (BallotInput, VoteMutationOutput, VoteRoundOutput, close_expired_vote,
                       current_round_output, submit_ballot_command)

router=APIRouter(prefix='/api/v2/rooms/{room_id}/votes',tags=['vote channel'])


class RoundRef(BaseModel):
    id: UUID
    day_number: int
    visibility: Literal['secret','public']
    status: Literal['open','closed']
    opened_at: datetime


class RoundPage(BaseModel):
    items: list[RoundRef]
    next_before: UUID | None


class ModeAwareBallot(BallotInput):
    expected_visibility: Literal['secret','public']


@router.get('',response_model=RoundPage)
async def round_catalog(room_id: UUID,before: UUID | None=None,limit: int=Query(default=30,ge=1,le=50),
                        user: User=Depends(current_user),db: AsyncSession=Depends(get_db)):
    await require_room_access(db,room_id,user.id)
    await close_expired_vote(db,room_id)
    await db.get(RoomMember,(room_id,user.id),populate_existing=True)
    await require_room_access(db,room_id,user.id)
    filters=[VoteRound.room_id==room_id]
    if before:
        anchor=await db.get(VoteRound,before)
        if anchor is None or anchor.room_id!=room_id:
            raise HTTPException(status_code=404,detail='Không tìm thấy vòng vote')
        filters.append(or_(VoteRound.opened_at<anchor.opened_at,
            and_(VoteRound.opened_at==anchor.opened_at,VoteRound.id<anchor.id)))
    rows=(await db.scalars(select(VoteRound).where(*filters).order_by(
        VoteRound.opened_at.desc(),VoteRound.id.desc()).limit(limit+1))).all()
    return RoundPage(items=[RoundRef(id=row.id,day_number=row.day_number,visibility=row.visibility,
        status=row.status,opened_at=row.opened_at) for row in rows[:limit]],
        next_before=rows[limit-1].id if len(rows)>limit else None)


@router.get('/{vote_id}',response_model=VoteRoundOutput)
async def round_state(room_id: UUID,vote_id: UUID,user: User=Depends(current_user),db: AsyncSession=Depends(get_db)):
    await require_room_access(db,room_id,user.id)
    await close_expired_vote(db,room_id)
    await db.get(RoomMember,(room_id,user.id),populate_existing=True)
    await require_room_access(db,room_id,user.id)
    vote=await db.get(VoteRound,vote_id,populate_existing=True)
    if vote is None or vote.room_id!=room_id:
        raise HTTPException(status_code=404,detail='Không tìm thấy vòng vote')
    room=await db.get(Room,room_id,populate_existing=True)
    return await current_round_output(db,room,vote,user.id)


@router.post('/{vote_id}/ballots',response_model=VoteMutationOutput)
async def ballot(room_id: UUID,vote_id: UUID,body: ModeAwareBallot,
                  user: User=Depends(current_user),db: AsyncSession=Depends(get_db)):
    return await submit_ballot_command(room_id,vote_id,body,user,db,expected_visibility=body.expected_visibility)
