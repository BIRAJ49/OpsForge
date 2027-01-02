"""Independent authenticated chatbot endpoints; no operational mutations."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from prometheus_client import Counter
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import (
    get_current_user,
    rate_limit,
    request_meta,
    user_rate_limit,
)
from app.core.places import Places
from app.core.response import success_response
from app.models.chatbot import ChatConversation, ChatTurn
from app.models.user import User
from app.schemas.chatbot import ContextRequest, ConversationCreate, MessageCreate
from app.services.argocd_service import can_deploy, runs_here
from app.services.audit_service import record_audit
from app.services.chatbot import attachments
from app.services.chatbot.context import conversation_scope, redact, resolve_scope
from app.services.chatbot.inference import model_configured
from app.services.chatbot.orchestrator import answer_question
from app.services.chatbot.quick_replies import quick_reply
from app.services.chatbot.tools.operations import collect_records
from app.services.chatbot.tools.external import collect_external
from app.services.chatbot.tools.ci import resolve_ci_access

router = APIRouter(tags=["OpsMind"])
# The status says 201 for all of them, so that the page shows what OpsForge found itself.
ANSWERS = Counter(
    "opsforge_opsmind_answers_total",
    "Answers of OpsMind: completed by the model, degraded without it, failed or ready.",
    ("result",),
)
TURN_ENDED = "Turn is no longer active"
# The model answers one question after the other, and each can take a minute.
QUESTIONS = Places(4, wait_seconds=0, busy="OpsMind is busy")
MESSAGE_ERRORS = {
    400: {"description": "The question needs a project"},
    403: {"description": "The account may no longer use OpsMind"},
    404: {"description": "The conversation or a selected record does not exist"},
    409: {"description": "Another question is running, or this one was already sent"},
    429: {"description": "OpsMind is busy with other questions"},
    503: {"description": "OpsMind could not answer"},
}


def _enabled():
    if not settings.CHATBOT_ENABLED:
        raise HTTPException(404, "OpsMind is disabled")


def _owned(db: Session, user: User, conversation_id: UUID | str):
    conversation = db.get(ChatConversation, str(conversation_id))
    if conversation is None or conversation.owner_id != user.id:
        raise HTTPException(404, "Conversation not found")
    conversation_scope(db, user, conversation)
    return conversation


def _conversation_data(conversation: ChatConversation):
    return {
        "id": conversation.id,
        "title": conversation.title,
        "project_id": conversation.project_id,
        "environment": conversation.environment,
        "file_id": conversation.file_id,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
    }


def _turn_data(turn: ChatTurn):
    return {
        "id": turn.id,
        "client_message_id": turn.client_message_id,
        "question": turn.question,
        "context": turn.context_request or ContextRequest().model_dump(),
        "attachment": attachments.public(turn.attachment),
        "status": turn.status,
        "response": turn.response,
        "created_at": turn.created_at,
        "completed_at": turn.completed_at,
    }


def _audit(db, request, user, action, resource_id, status="success"):
    ip, agent = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action=action,
        resource_type="chatbot",
        resource_id=resource_id,
        ip_address=ip,
        user_agent=agent[:500] if agent else None,
        status=status,
    )


@router.get("/capabilities")
def capabilities(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    return success_response(
        "OpsMind capabilities",
        {
            "enabled": settings.CHATBOT_ENABLED,
            "model_configured": settings.CHATBOT_ENABLED and model_configured(),
            "project_context": settings.CHATBOT_ENABLED,
            "generated_file_context": settings.CHATBOT_ENABLED,
            # Live data comes from apps that this server runs.
            "live_telemetry": settings.CHATBOT_ENABLED
            and settings.CHATBOT_RUNTIME_ENABLED
            and can_deploy(db, current_user.id),
            "stored_operational_context": settings.CHATBOT_ENABLED,
            "runtime_requires_verified_application": True,
            "knowledge_retrieval": settings.CHATBOT_ENABLED
            and settings.CHATBOT_KNOWLEDGE_ENABLED
            and bool(settings.CHATBOT_KNOWLEDGE_PATH),
            "mutations": False,
        },
    )


@router.post(
    "/conversations",
    dependencies=[Depends(_enabled), Depends(rate_limit("chatbot-create", 30, 60))],
)
def create_conversation(
    payload: ConversationCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    project, _ = resolve_scope(db, current_user, payload.project_id, payload.file_id)
    conversation = ChatConversation(
        id=str(uuid4()),
        owner_id=current_user.id,
        project_id=payload.project_id,
        environment=project.environment.value if project is not None else None,
        file_id=payload.file_id,
        title=redact(payload.title),
    )
    db.add(conversation)
    db.flush()
    _audit(db, request, current_user, "OpsMind conversation created", conversation.id)
    db.commit()
    return success_response(
        "Conversation created", _conversation_data(conversation), 201
    )


@router.get("/conversations", dependencies=[Depends(_enabled)])
def list_conversations(
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conversations = db.scalars(
        select(ChatConversation)
        .where(ChatConversation.owner_id == current_user.id)
        .order_by(ChatConversation.updated_at.desc(), ChatConversation.id)
        .offset(offset)
        .limit(limit)
    ).all()
    visible = []
    for conversation in conversations:
        try:
            conversation_scope(db, current_user, conversation)
        except HTTPException:
            continue
        visible.append(_conversation_data(conversation))
    return success_response("Conversations loaded", visible)


@router.get("/conversations/{conversation_id}", dependencies=[Depends(_enabled)])
def get_conversation(
    conversation_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return success_response(
        "Conversation loaded",
        _conversation_data(_owned(db, current_user, conversation_id)),
    )


@router.get(
    "/conversations/{conversation_id}/messages", dependencies=[Depends(_enabled)]
)
def list_messages(
    conversation_id: UUID,
    offset: int = Query(0, ge=0, le=10000),
    limit: int = Query(50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conversation = _owned(db, current_user, conversation_id)
    turns = db.scalars(
        select(ChatTurn)
        .where(ChatTurn.conversation_id == conversation.id)
        .order_by(ChatTurn.created_at.desc(), ChatTurn.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return success_response(
        "Messages loaded", [_turn_data(turn) for turn in reversed(turns)]
    )


@router.get(
    "/conversations/{conversation_id}/turns/{turn_id}", dependencies=[Depends(_enabled)]
)
def get_turn(
    conversation_id: UUID,
    turn_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conversation = _owned(db, current_user, conversation_id)
    turn = db.get(ChatTurn, str(turn_id))
    if turn is None or turn.conversation_id != conversation.id:
        raise HTTPException(404, "Turn not found")
    return success_response("Turn loaded", _turn_data(turn))


def _operational_inputs(db, project, current_user, context):
    if context.source == "ci":
        return None, resolve_ci_access(db, project, current_user)
    if context.source == "diagnosis":
        incident = collect_records(db, project, "incidents", context.record_id)
        if context.record_id is not None and incident[0]["status"] != "ok":
            raise HTTPException(404, "Operational record not found")
        return [
            incident,
            *collect_external(db, project, context.lookback_minutes),
        ], None
    if context.source in {"deployments", "incidents", "security"}:
        records = collect_records(db, project, context.source, context.record_id)
        if context.record_id is not None and records[0]["status"] != "ok":
            raise HTTPException(404, "Operational record not found")
        return [records], None
    if context.source in {"gitops", "kubernetes", "monitoring", "logs"}:
        return [collect_records(db, project, "deployments")], None
    return None, None


def _is_repeat(turn: ChatTurn, question, context_request, attachment) -> bool:
    return (
        turn.question == question
        and (turn.context_request or ContextRequest().model_dump()) == context_request
        and attachments.same_file(turn.attachment, attachment)
    )


def _recent_attachment(db: Session, conversation_id: str, source: str) -> dict | None:
    """The file of one of the last questions, which a follow-up is usually about.

    Choosing something else to look at ends that: then its records need the space.
    """
    recent = db.execute(
        select(ChatTurn.attachment, ChatTurn.context_request)
        .where(ChatTurn.conversation_id == conversation_id)
        .order_by(ChatTurn.created_at.desc(), ChatTurn.id.desc())
        # The new question itself is already the first of them.
        .limit(attachments.FOLLOW_UPS + 1)
    )
    return next(
        (
            file
            for file, context in recent
            if file and file["lines"] and context["source"] == source
        ),
        None,
    )


def _history(db: Session, conversation_id: str) -> list[dict]:
    """The last answered questions, oldest first."""
    history_rows = db.scalars(
        select(ChatTurn)
        .where(
            ChatTurn.conversation_id == conversation_id,
            ChatTurn.status.in_(["completed", "degraded"]),
        )
        .order_by(ChatTurn.created_at.desc(), ChatTurn.id.desc())
        .limit(3)
    ).all()
    return [
        {
            "question": redact(row.question)[:1000],
            "answer": redact((row.response or {}).get("answer", ""))[:1500],
        }
        for row in reversed(history_rows)
    ]


def _answer(
    db: Session,
    current_user: User,
    conversation_id: str,
    question: str,
    history: list[dict],
    context: ContextRequest,
    attachment: dict | None,
) -> dict:
    """A reply that is ready, otherwise the answer of the model. Ends the transaction."""
    conversation = _owned(db, current_user, conversation_id)
    project, file = conversation_scope(db, current_user, conversation)
    attached = attachment or _recent_attachment(db, conversation_id, context.source)
    # A file that comes with the message is there to be read, even with only a "hello".
    if attachment is None:
        ready = quick_reply(
            question,
            history,
            general=context.source == "configuration" and not (file or attached),
        )
        if ready is not None:
            db.rollback()
            return ready
    records, ci_access = _operational_inputs(db, project, current_user, context)
    here = project is not None and runs_here(db, project)
    # Eagerly load all required attributes before exiting the DB transaction.
    for obj in (project, file):
        if obj is not None:
            db.expunge(obj)
    db.rollback()
    return answer_question(
        question, project, file, history, context, records, ci_access, attached, here
    )


def _save_answer(
    db: Session, current_user: User, conversation_id: str, turn_id: str, result: dict
) -> ChatTurn:
    """Store the answer, unless access or the lease ended in the meantime."""
    conversation = _owned(db, current_user, conversation_id)
    conversation_scope(db, current_user, conversation)
    if not current_user.is_active or not current_user.is_verified:
        raise HTTPException(403, "Access revoked")
    if conversation.active_turn_id != turn_id:
        raise HTTPException(409, TURN_ENDED)
    finished = datetime.now(UTC)
    released = db.execute(
        update(ChatConversation)
        .where(
            ChatConversation.id == conversation_id,
            ChatConversation.owner_id == current_user.id,
            ChatConversation.active_turn_id == turn_id,
            ChatConversation.lease_until > finished,
        )
        .values(active_turn_id=None, lease_until=None, updated_at=finished)
        .execution_options(synchronize_session=False)
    )
    if released.rowcount != 1:
        raise HTTPException(409, TURN_ENDED)
    turn = db.get(ChatTurn, turn_id)
    if turn is None or turn.status != "running":
        raise HTTPException(409, TURN_ENDED)
    turn.status = result["status"]
    turn.response = result
    turn.completed_at = finished
    return turn


@router.post(
    "/conversations/{conversation_id}/messages",
    dependencies=[
        Depends(_enabled),
        Depends(user_rate_limit("chatbot-turn", 15, 60)),
    ],
    responses=MESSAGE_ERRORS,
)
def post_message(
    conversation_id: UUID,
    payload: MessageCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    conversation = _owned(db, current_user, conversation_id)
    conversation_key = conversation.id
    project, _ = conversation_scope(db, current_user, conversation)
    question = redact(payload.message)
    client_key = str(payload.client_message_id)
    context_request = payload.context.model_dump()
    attachment = attachments.prepare(payload.attachment, question)
    existing = db.scalar(
        select(ChatTurn).where(
            ChatTurn.conversation_id == conversation_key,
            ChatTurn.client_message_id == client_key,
        )
    )
    if existing is not None:
        if not _is_repeat(existing, question, context_request, attachment):
            raise HTTPException(409, "Message ID already used")
        return success_response("Existing turn", _turn_data(existing))
    if project is None and payload.context.source != "configuration":
        raise HTTPException(400, "Select a project for operational evidence")
    turn = ChatTurn(
        id=str(uuid4()),
        conversation_id=conversation_key,
        client_message_id=client_key,
        question=question,
        context_request=context_request,
        attachment=attachment,
        status="running",
    )
    with QUESTIONS.one_for(current_user.id):
        return _run_turn(db, request, current_user, turn, payload.context)


def _claim(db: Session, user: User, conversation_id: str, turn_id: str, now) -> None:
    """Let this turn be the only one of its conversation, and end interrupted ones."""
    claim = db.execute(
        update(ChatConversation)
        .where(
            ChatConversation.id == conversation_id,
            ChatConversation.owner_id == user.id,
            or_(
                ChatConversation.active_turn_id.is_(None),
                ChatConversation.lease_until <= now,
            ),
        )
        .values(
            active_turn_id=turn_id,
            lease_until=now
            + timedelta(
                seconds=2 * settings.CHATBOT_REQUEST_TIMEOUT_SECONDS
                + settings.CHATBOT_RUNTIME_BUDGET_SECONDS
                + 30
            ),
            updated_at=now,
        )
        .execution_options(synchronize_session=False)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "A turn is already running")
    db.execute(
        update(ChatTurn)
        .where(
            ChatTurn.conversation_id == conversation_id,
            ChatTurn.status == "running",
        )
        .values(status="interrupted", completed_at=now)
    )


def _run_turn(
    db: Session,
    request: Request,
    current_user: User,
    turn: ChatTurn,
    context: ContextRequest,
):
    conversation_key, turn_key = turn.conversation_id, turn.id
    question, attachment = turn.question, turn.attachment
    history = _history(db, conversation_key)
    now = datetime.now(UTC)
    _claim(db, current_user, conversation_key, turn_key, now)
    # SQLite's own clock counts whole seconds, too few to tell the order of questions.
    turn.created_at = now
    db.add(turn)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Message already exists") from None

    # Load fresh, scoped evidence; release the database transaction before inference.
    try:
        result = _answer(
            db,
            current_user,
            conversation_key,
            question,
            history,
            context,
            attachment,
        )
    except HTTPException:
        _release_failed_turn(db, conversation_key, turn_key)
        raise
    except Exception as exc:
        _release_failed_turn(db, conversation_key, turn_key)
        ANSWERS.labels("failed").inc()
        raise HTTPException(503, "OpsMind unavailable") from exc
    ANSWERS.labels(result["status"] if result["prompt_version"] else "ready").inc()

    # Recheck permissions and lease after the network call. A deleted/revoked
    # conversation or superseded lease cannot accept a late answer.
    try:
        turn = _save_answer(db, current_user, conversation_key, turn_key, result)
        _audit(
            db,
            request,
            current_user,
            "OpsMind turn completed",
            turn_key,
            result["status"],
        )
        db.commit()
    except HTTPException:
        _release_failed_turn(db, conversation_key, turn_key)
        raise
    return success_response("OpsMind turn completed", _turn_data(turn), 201)


def _release_failed_turn(db: Session, conversation_id: str, turn_id: str):
    db.rollback()
    now = datetime.now(UTC)
    db.execute(
        update(ChatConversation)
        .where(
            ChatConversation.id == conversation_id,
            ChatConversation.active_turn_id == turn_id,
        )
        .values(active_turn_id=None, lease_until=None, updated_at=now)
    )
    db.execute(
        update(ChatTurn)
        .where(
            ChatTurn.id == turn_id,
            ChatTurn.status == "running",
        )
        .values(status="interrupted", completed_at=now)
    )
    db.commit()


@router.delete("/conversations/{conversation_id}", dependencies=[Depends(_enabled)])
def delete_conversation(
    conversation_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Ownership alone permits deletion without disclosing old project evidence.
    conversation = db.get(ChatConversation, str(conversation_id))
    if conversation is None or conversation.owner_id != current_user.id:
        raise HTTPException(404, "Conversation not found")
    db.execute(delete(ChatTurn).where(ChatTurn.conversation_id == conversation.id))
    db.delete(conversation)
    _audit(
        db, request, current_user, "OpsMind conversation deleted", str(conversation_id)
    )
    db.commit()
    return success_response("Conversation deleted")
