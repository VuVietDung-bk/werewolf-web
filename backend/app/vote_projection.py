"""Immutable public vote activity; secret ballot events never enter this table."""
from uuid import UUID

from app.db.models import VoteActivity, VoteRound

PUBLIC_VOTE_KINDS = frozenset({'vote.opened', 'vote.closed', 'vote.ballot_published'})


def activity_text(kind, payload, visibility):
    if kind == 'vote.opened':
        mode = 'công khai' if visibility == 'public' else 'bí mật'
        return f"Mở vòng vote {mode} · Ngày {payload['day_number']}."
    if kind == 'vote.closed':
        return 'Hết giờ, vòng vote tự đóng.' if payload.get('automatic') else 'Vòng vote đã đóng.'
    return payload['text']


async def project_vote_activity(db, event):
    if event.visibility != 'room' or event.kind not in PUBLIC_VOTE_KINDS:
        return
    vote = await db.get(VoteRound, UUID(event.payload['vote_round_id']))
    if vote is None or vote.room_id != event.room_id:
        raise ValueError('Vote activity must belong to its source room')
    if event.kind == 'vote.ballot_published' and vote.visibility != 'public':
        raise ValueError('Secret ballots cannot have a public projection')
    db.add(VoteActivity(id=event.id, event_id=event.id, room_id=event.room_id,
        vote_round_id=vote.id, sender_user_id=event.actor_user_id,
        ballot_event_id=UUID(event.payload['source_ballot_event_id']) if event.kind=='vote.ballot_published' else None,
        sequence=event.sequence, updated_sequence=event.sequence,
        text=activity_text(event.kind,event.payload,vote.visibility), created_at=event.created_at))
    await db.flush()
