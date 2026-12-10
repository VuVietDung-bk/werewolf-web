"""Bounded SQL expression shapes only; every request supplies its own values."""
from functools import lru_cache
from sqlalchemy import BigInteger, Integer, String, bindparam, case, cast, exists, func, literal, null, select, true, union_all
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID, aggregate_order_by
from app.db.models import ChatMessage, PrivateMessage, RoleRequest, ContentRevision, GameEvent, User, MessageReaction


@lru_cache(maxsize=64)
def page_statement(channel, restricted, team_filter, participant_filter,
                   include_private, include_requests, finished, mode, anchored, include_tombstones, include_reactions=False):
    room_id = bindparam('page_room', type_=PG_UUID(as_uuid=True))
    filters = [ChatMessage.room_id == room_id, ChatMessage.channel == channel]
    private_filters = [PrivateMessage.room_id == room_id]
    if channel == 'team':
        if restricted:
            filters.append(ChatMessage.recipient_ids.contains(bindparam('page_recipients', type_=JSONB)))
        if team_filter:
            filters.append(ChatMessage.team_label == bindparam('page_team', type_=String))
    participant = bindparam('page_participant', type_=PG_UUID(as_uuid=True)) if participant_filter else None
    if channel == 'host' and participant_filter:
        filters.append(ChatMessage.participant_user_id == participant)
        private_filters.append(PrivateMessage.user_id == participant)
    before_sequence = bindparam('page_before', type_=BigInteger) if mode == 'before' else None
    after_sequence = bindparam('page_after', type_=BigInteger) if mode in ('after', 'changes') else None
    after_updated_sequence = bindparam('page_updated', type_=BigInteger) if mode in ('updates', 'changes') else None
    anchor_item = (bindparam('page_anchor_kind', type_=String), bindparam('page_anchor_id', type_=PG_UUID(as_uuid=True))) if anchored else None
    # Union before applying limit: sources interleave by their committed event position,
    # even when timestamps or UUIDs collide. Reads never copy or create messages.
    chats = select(
        ChatMessage.id, ChatMessage.event_id, ChatMessage.sequence, ChatMessage.updated_sequence,
        ChatMessage.channel, ChatMessage.team_label, ChatMessage.participant_user_id,
        ChatMessage.sender_user_id, ChatMessage.text, ChatMessage.created_at,
        literal("chat").label("source_kind")).where(*filters)
    if include_private and channel == "host":
        privates = select(
            PrivateMessage.id, PrivateMessage.event_id, PrivateMessage.sequence, PrivateMessage.updated_sequence,
            literal("host"), cast(null(), String), PrivateMessage.user_id,
            PrivateMessage.sender_user_id, PrivateMessage.text, PrivateMessage.created_at,
            literal("private_message")).where(*private_filters)
        sources = [chats, privates]
        if include_requests:
            request_filters = [RoleRequest.room_id == room_id]
            if participant is not None:
                request_filters.append(RoleRequest.user_id == participant)
            sources.append(select(RoleRequest.id, RoleRequest.event_id, RoleRequest.sequence, RoleRequest.updated_sequence,
                literal('host'), cast(null(), String), RoleRequest.user_id, RoleRequest.user_id,
                RoleRequest.text, RoleRequest.created_at, literal('role_request')).where(*request_filters))
        source = union_all(*sources).subquery()
    else:
        source = chats.subquery()

    # Compute a scoped high-water mark and page in one database snapshot. Revisions and
    # source rows commit together; a racing edit/create is either here or in changes.
    visible_cursor = select(func.coalesce(func.max(source.c.updated_sequence), 0)).scalar_subquery()
    anchor_sequence = None
    if anchor_item is not None:
        anchor_query = select(source.c.sequence).outerjoin(
            ContentRevision, ContentRevision.source_event_id == source.c.event_id).where(
                source.c.source_kind == anchor_item[0], source.c.id == anchor_item[1])
        if not finished:
            anchor_query = anchor_query.where(ContentRevision.deleted_at.is_(None))
        anchor_sequence = anchor_query.correlate(None).scalar_subquery()
    if mode == 'changes':
        # Bounded creation-first branch, materialized once; revisions are only
        # evaluated when this branch is empty. No full-history materialization.
        base = select(source, User.display_name.label("sender_name"),
            ContentRevision.current_text, ContentRevision.edited_at, ContentRevision.deleted_at,
            GameEvent.payload["phase_type"].as_string().label("phase_type"),
            GameEvent.payload["round_number"].as_integer().label("round_number"))\
            .join(User, User.id == source.c.sender_user_id).join(GameEvent, GameEvent.id == source.c.event_id)\
            .outerjoin(ContentRevision, ContentRevision.source_event_id == source.c.event_id)
        count = bindparam("page_count", type_=Integer)
        arrivals = base.where(source.c.sequence > after_sequence).order_by(
            source.c.sequence).limit(count).cte("chat_change_arrivals").prefix_with(
                "MATERIALIZED", dialect="postgresql")
        revisions = base.where(source.c.updated_sequence > after_updated_sequence,
            ~exists(select(1).select_from(arrivals))).order_by(
                source.c.updated_sequence).limit(count).subquery("chat_change_revisions")
        page = union_all(select(arrivals, literal(True).label("is_arrival")),
            select(revisions, literal(False).label("is_arrival"))).cte("chat_change_page")
        boundary = select(visible_cursor.label("cursor"), literal(0).label("anchor_sequence")).cte("chat_change_boundary")
        ordering = case((page.c.is_arrival, page.c.sequence), else_=page.c.updated_sequence)
        statement = select(page, boundary.c.cursor, boundary.c.anchor_sequence).select_from(
            boundary.outerjoin(page, true())).order_by(ordering)
        return _with_reactions(statement) if include_reactions else statement
    page_filters = []
    if anchor_sequence is not None:
        page_filters.append(source.c.sequence >= anchor_sequence)
    if before_sequence is not None:
        page_filters.append(source.c.sequence < before_sequence)
    if after_sequence is not None:
        page_filters.append(source.c.sequence > after_sequence)
    if after_updated_sequence is not None:
        page_filters.append(source.c.updated_sequence > after_updated_sequence)
    if after_updated_sequence is None and not finished and not include_tombstones:
        page_filters.append(ContentRevision.deleted_at.is_(None))
    ascending = after_sequence is not None or after_updated_sequence is not None or anchor_item is not None
    sort_column = source.c.updated_sequence if after_updated_sequence is not None else source.c.sequence
    page = select(source, User.display_name.label("sender_name"),
                  ContentRevision.current_text, ContentRevision.edited_at, ContentRevision.deleted_at,
                  GameEvent.payload["phase_type"].as_string().label("phase_type"),
                  GameEvent.payload["round_number"].as_integer().label("round_number"))\
        .join(User, User.id == source.c.sender_user_id).join(GameEvent, GameEvent.id == source.c.event_id)\
        .outerjoin(ContentRevision, ContentRevision.source_event_id == source.c.event_id)\
        .where(*page_filters).order_by(sort_column.asc() if ascending else sort_column.desc()).limit(bindparam("page_count", type_=Integer)).cte("timeline_page")
    # OUTER JOIN retains the cursor for an empty page (including all-deleted channels).
    boundary = select(visible_cursor.label("cursor"),
        (anchor_sequence if anchor_sequence is not None else literal(0)).label("anchor_sequence")).cte("timeline_boundary")
    page_sort = page.c.updated_sequence if after_updated_sequence is not None else page.c.sequence
    return select(page, boundary.c.cursor, boundary.c.anchor_sequence).select_from(
        boundary.outerjoin(page, true())).order_by(page_sort.asc() if ascending else page_sort.desc())


def page_parameters(room_id, actor_id, team_label, participant, before, after, updated, limit, anchor):
    return {'page_room': room_id, 'page_recipients': [str(actor_id)], 'page_team': team_label,
        'page_participant': participant, 'page_before': before, 'page_after': after,
        'page_updated': updated, 'page_count': limit + 1,
        'page_anchor_kind': anchor[0] if anchor else None, 'page_anchor_id': anchor[1] if anchor else None}


def _with_reactions(statement):
    # Aggregate only the bounded, already authorized page. Actor/room values are
    # bound anew; reaction rows and permissions are never cached.
    page = statement.cte('reaction_page')
    actor = bindparam('reaction_actor', type_=MessageReaction.user_id.type)
    groups = (select(MessageReaction.emoji, func.count().label('n'),
        func.bool_or(MessageReaction.user_id == actor).label('mine'))
        .where(MessageReaction.room_id == bindparam('page_room', type_=MessageReaction.room_id.type),
            MessageReaction.source_event_id == page.c.event_id)
        .group_by(MessageReaction.emoji).correlate(page).subquery('page_emoji'))
    summaries = (select(func.coalesce(func.jsonb_agg(aggregate_order_by(
        func.jsonb_build_object('emoji', groups.c.emoji, 'count', groups.c.n, 'mine', groups.c.mine),
        groups.c.emoji)), literal([], type_=JSONB)))
        .select_from(groups).correlate(page).scalar_subquery())
    ordering = case((page.c.is_arrival, page.c.sequence), else_=page.c.updated_sequence)
    return select(page, summaries.label('reaction_summaries')).order_by(ordering)

