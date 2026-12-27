"""Authenticated, owner-scoped conversational forensic assistant API."""

from __future__ import annotations

import json
import asyncio
import importlib.util
import logging
import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.database.database import get_db
from backend.app.database.models import AssistantMemory, ChatConversation, ChatMessage, Evidence, User, utc_now
from backend.app.dependencies import get_current_user
from backend.app.services.case_access import get_accessible_case
from backend.app.services.chat_config import get_chat_settings
from backend.app.services.chat_provider import diagnose_provider
from backend.app.services.chat_service import stream_assistant_response
from backend.app.services.local_voice import LocalVoiceError, MAX_AUDIO_BYTES, local_voice_status, synthesize_local_speech, transcribe_local_wav


router = APIRouter(prefix="/api/chat", tags=["Conversational Forensic Assistant"])
logger = logging.getLogger(__name__)
MEMORY_CATEGORIES = {"preference", "project", "task", "decision"}
SECRET_LIKE_MEMORY = re.compile(
    r"(?i)(?:\b(?:api[_ -]?key|password|passphrase|access[_ -]?token|secret)\b\s*[:=]\s*\S+|-----BEGIN [A-Z ]*PRIVATE KEY-----|\bsk-[A-Za-z0-9]{20,}\b)"
)


def _validate_memory_category(value: str) -> str:
    value = value.strip().lower()
    if value not in MEMORY_CATEGORIES:
        raise ValueError("Choose preference, project, task, or decision.")
    return value


def _validate_memory_content(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Memory content cannot be blank.")
    if SECRET_LIKE_MEMORY.search(value):
        raise ValueError("Do not save passwords, API keys, tokens, or private keys as memory.")
    return value


class ConversationCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=160)
    case_id: str | None = Field(default=None, max_length=36)


class ConversationRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=160)


class ChatMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=20000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=10)
    edit_message_id: str | None = Field(default=None, max_length=36)
    client_message_id: str | None = Field(default=None, max_length=36)
    external_provider_consent: bool = False

    @field_validator("content")
    @classmethod
    def non_blank_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message content cannot be blank.")
        return value.strip()

    @field_validator("evidence_ids")
    @classmethod
    def unique_evidence_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Evidence IDs must be unique.")
        return value


class ConversationSummary(BaseModel):
    id: str
    title: str
    case_id: str | None
    created_at: datetime
    updated_at: datetime
    message_count: int


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]
    count: int


class ChatMessageResponse(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    status: str
    client_message_id: str | None = None
    reply_to_message_id: str | None = None
    external_provider_consent: bool = False
    attachments: list[dict[str, Any]]
    tool_calls: list[dict[str, Any]]
    created_at: datetime
    updated_at: datetime


class ConversationResponse(ConversationSummary):
    messages: list[ChatMessageResponse] = Field(default_factory=list)


class ProviderDiagnosticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    test_generation: bool = False


class RegenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_provider_consent: bool = False


class MemoryCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(default="preference", min_length=1, max_length=24)
    content: str = Field(min_length=1, max_length=1200)

    @field_validator("category")
    @classmethod
    def valid_category(cls, value: str) -> str:
        return _validate_memory_category(value)

    @field_validator("content")
    @classmethod
    def safe_memory_content(cls, value: str) -> str:
        return _validate_memory_content(value)


class MemoryUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str | None = Field(default=None, min_length=1, max_length=24)
    content: str | None = Field(default=None, min_length=1, max_length=1200)

    @field_validator("category")
    @classmethod
    def valid_optional_category(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_memory_category(value)

    @field_validator("content")
    @classmethod
    def safe_optional_content(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_memory_content(value)

    @model_validator(mode="after")
    def require_change(self):
        if self.category is None and self.content is None:
            raise ValueError("Provide a memory category or content to update.")
        return self


class LocalSpeechRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def non_blank_speech(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Speech text cannot be blank.")
        return value


def _owned_conversation(db: Session, conversation_id: str, user: User) -> ChatConversation:
    conversation = (
        db.query(ChatConversation)
        .filter(ChatConversation.id == conversation_id, ChatConversation.owner_id == user.id)
        .first()
    )
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    if conversation.case_id and get_accessible_case(db, case_id=conversation.case_id, user=user) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conversation


def _json_list(value: str | None) -> list[dict[str, Any]]:
    try:
        result = json.loads(value or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return [item for item in result if isinstance(item, dict)] if isinstance(result, list) else []


def _serialize_message(message: ChatMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "role": message.role,
        "content": message.content,
        "status": message.status,
        "client_message_id": message.client_message_id,
        "reply_to_message_id": message.reply_to_message_id,
        "external_provider_consent": bool(message.provider_consent),
        "attachments": _json_list(message.attachments_json),
        "tool_calls": _json_list(message.tool_calls_json),
        "created_at": message.created_at,
        "updated_at": message.updated_at,
    }


def _serialize_conversation(conversation: ChatConversation, *, include_messages: bool = False) -> dict[str, Any]:
    messages = sorted(conversation.messages, key=lambda row: (row.created_at, row.id)) if include_messages else []
    return {
        "id": conversation.id,
        "title": conversation.title,
        "case_id": conversation.case_id,
        "created_at": conversation.created_at,
        "updated_at": conversation.updated_at,
        "message_count": len(conversation.messages),
        **({"messages": [_serialize_message(item) for item in messages]} if include_messages else {}),
    }


def _safe_title(value: str | None) -> str:
    title = re.sub(r"[\r\n\t\x00-\x1f]+", " ", (value or "")).strip()
    return title[:160] or "New conversation"


def _validated_attachments(db: Session, *, conversation: ChatConversation, user: User, evidence_ids: list[str]) -> list[dict[str, Any]]:
    if not evidence_ids:
        return []
    if conversation.case_id and get_accessible_case(db, case_id=conversation.case_id, user=user) is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    attachments: list[dict[str, Any]] = []
    for evidence_id in evidence_ids:
        evidence = db.query(Evidence).filter(Evidence.evidence_id == evidence_id).first()
        if evidence is None:
            raise HTTPException(status_code=404, detail="Evidence record not found.")
        if conversation.case_id and evidence.case_id != conversation.case_id:
            raise HTTPException(status_code=404, detail="Evidence record not found.")
        if evidence.case_id:
            if get_accessible_case(db, case_id=evidence.case_id, user=user) is None:
                raise HTTPException(status_code=404, detail="Evidence record not found.")
        elif evidence.uploader_id != user.id:
            raise HTTPException(status_code=404, detail="Evidence record not found.")
        attachments.append({
            "evidence_id": evidence.evidence_id,
            "modality": evidence.modality,
            "filename": evidence.original_filename,
            "sha256": evidence.sha256,
            "status": evidence.status,
        })
    return attachments


def _begin_generation(
    db: Session,
    *,
    conversation: ChatConversation,
    user: User,
    request: ChatMessageRequest | None = None,
    regenerate: bool = False,
    external_provider_consent: bool = False,
) -> tuple[ChatMessage, ChatMessage]:
    existing = sorted(conversation.messages, key=lambda row: (row.created_at, row.id))
    if any(message.status == "generating" for message in existing):
        raise HTTPException(status_code=409, detail="A response is already being generated for this conversation.")

    if regenerate:
        user_message = next((message for message in reversed(existing) if message.role == "user"), None)
        if user_message is None:
            raise HTTPException(status_code=409, detail="There is no user message to regenerate.")
        config = get_chat_settings()
        if config.configured and config.external_provider and not external_provider_consent:
            raise HTTPException(status_code=428, detail="Confirm external AI processing before regenerating this message.")
        user_message.provider_consent = bool(external_provider_consent)
        later = False
        for item in existing:
            if item.id == user_message.id:
                later = True
                continue
            if later:
                db.delete(item)
        content = user_message.content
        attachments_json = user_message.attachments_json or "[]"
    else:
        assert request is not None
        config = get_chat_settings()
        if len(request.content) > config.max_message_chars:
            raise HTTPException(status_code=422, detail=f"Message exceeds the {config.max_message_chars}-character limit.")
        if config.configured and config.external_provider and not request.external_provider_consent:
            raise HTTPException(status_code=428, detail="Confirm external AI processing before sending this message.")
        attachments = _validated_attachments(
            db,
            conversation=conversation,
            user=user,
            evidence_ids=request.evidence_ids,
        )
        if request.edit_message_id:
            user_message = next((message for message in existing if message.id == request.edit_message_id), None)
            if user_message is None or user_message.role != "user":
                raise HTTPException(status_code=404, detail="User message not found.")
            later = False
            for item in existing:
                if item.id == user_message.id:
                    later = True
                    continue
                if later:
                    db.delete(item)
            user_message.content = request.content
            user_message.attachments_json = json.dumps(attachments, ensure_ascii=False, separators=(",", ":"))
            user_message.provider_consent = bool(request.external_provider_consent)
            user_message.updated_at = utc_now()
            content = user_message.content
            attachments_json = user_message.attachments_json
        else:
            user_message = ChatMessage(
                id=str(uuid4()),
                conversation_id=conversation.id,
                role="user",
                content=request.content,
                status="complete",
                client_message_id=request.client_message_id,
                provider_consent=bool(request.external_provider_consent),
                attachments_json=json.dumps(attachments, ensure_ascii=False, separators=(",", ":")),
                created_at=utc_now(),
                updated_at=utc_now(),
            )
            db.add(user_message)
            content = request.content
            attachments_json = user_message.attachments_json
        if conversation.title == "New conversation":
            conversation.title = _safe_title(content.splitlines()[0])

    assistant_message = ChatMessage(
        id=str(uuid4()),
        conversation_id=conversation.id,
        role="assistant",
        content="",
        status="generating",
        reply_to_message_id=user_message.id,
        attachments_json="[]",
        tool_calls_json="[]",
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    conversation.updated_at = utc_now()
    db.add(assistant_message)
    db.commit()
    db.refresh(user_message)
    db.refresh(assistant_message)
    return user_message, assistant_message


def _sse(event_name: str, payload: dict[str, Any]) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {event_name}\ndata: {data}\n\n".encode("utf-8")


def _generation_response(
    db: Session,
    *,
    conversation: ChatConversation,
    user: User,
    assistant_message: ChatMessage,
) -> StreamingResponse:
    async def events():
        yield _sse("meta", {"conversation_id": conversation.id, "message_id": assistant_message.id})
        async for event in stream_assistant_response(
            db,
            conversation=conversation,
            user=user,
            assistant_message=assistant_message,
        ):
            event_type = str(event.get("type", "status"))
            yield _sse(event_type, event)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


def _replay_generation(conversation: ChatConversation, assistant_message: ChatMessage | None):
    if assistant_message is not None and assistant_message.status == "generating":
        raise HTTPException(status_code=409, detail="This message is already being processed.")

    async def events():
        assistant_id = assistant_message.id if assistant_message else None
        yield _sse("meta", {"conversation_id": conversation.id, "message_id": assistant_id, "replayed": True})
        if assistant_message and assistant_message.content:
            yield _sse("delta", {"type": "delta", "text": assistant_message.content})
        if assistant_message and assistant_message.status == "complete":
            yield _sse("done", {"type": "done", "message_id": assistant_message.id, "status": "complete", "replayed": True})
        else:
            yield _sse("error", {"type": "error", "code": "previous_generation_failed", "message": "This message was already saved, but its response did not complete. Use Regenerate to retry it."})

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


def _idempotent_message(db: Session, conversation: ChatConversation, client_message_id: str):
    existing_user = (
        db.query(ChatMessage)
        .filter(
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.role == "user",
            ChatMessage.client_message_id == client_message_id,
        )
        .first()
    )
    if existing_user is None:
        return None
    assistant = (
        db.query(ChatMessage)
        .filter(
            ChatMessage.conversation_id == conversation.id,
            ChatMessage.role == "assistant",
            ChatMessage.reply_to_message_id == existing_user.id,
        )
        .first()
    )
    return existing_user, assistant


def _ensure_same_idempotent_request(existing_user: ChatMessage, request: ChatMessageRequest) -> None:
    saved_evidence_ids = {
        str(item.get("evidence_id"))
        for item in _json_list(existing_user.attachments_json)
        if item.get("evidence_id")
    }
    if existing_user.content != request.content or saved_evidence_ids != set(request.evidence_ids):
        raise HTTPException(status_code=409, detail="This client message ID was already used for different content.")


def _static_provider_diagnostics() -> dict[str, Any]:
    settings = get_chat_settings()
    sdk_installed = importlib.util.find_spec("openai") is not None
    if not settings.configured:
        code = settings.config_error or "not_configured"
        messages = {
            "missing_credentials": "Provider credentials are missing. Set DEEPGUARD_AI_API_KEY in the backend environment or private .env file.",
            "missing_endpoint": "Set DEEPGUARD_AI_BASE_URL for the compatible provider.",
            "invalid_local_endpoint": "The Ollama provider is restricted to a loopback endpoint on this machine.",
            "missing_model": "Set DEEPGUARD_AI_MODEL to a model name available from the configured provider.",
            "unsupported_provider": "The configured AI provider is not supported.",
        }
        message = messages.get(code, "Provider settings are incomplete.")
    elif settings.provider == "ollama":
        code = None
        message = "Local Ollama is selected. Connectivity has not been checked."
    elif not sdk_installed:
        code = "sdk_missing"
        message = "The OpenAI Python SDK is not installed in the backend environment."
    else:
        code = None
        message = "Configured; provider connectivity has not been checked."
    return {
        "provider": settings.provider,
        "model": settings.model,
        "configured": settings.configured,
        "external_provider": settings.external_provider,
        "sdk_installed": sdk_installed,
        "connectivity_checked": False,
        "connectivity": "not_checked" if code is None else code,
        "model_available": None,
        "test_generation": "not_requested",
        "error_code": code,
        "message": message,
    }


@router.get("/diagnostics", summary="Read safe provider configuration status")
def provider_diagnostics(
    current_user: User = Depends(get_current_user),
):
    del current_user
    return _static_provider_diagnostics()


@router.post("/diagnostics/check", summary="Check provider connectivity and optionally generate a test response")
async def check_provider_diagnostics(
    request: ProviderDiagnosticRequest,
    current_user: User = Depends(get_current_user),
):
    result = await diagnose_provider(get_chat_settings(), test_generation=request.test_generation)
    logger.info(
        "Chat provider diagnostic user_id=%s provider=%s connectivity=%s error_code=%s test_generation=%s",
        current_user.id,
        result["provider"],
        result["connectivity"],
        result["error_code"],
        result["test_generation"],
    )
    return result


@router.get("/voice/status", summary="Read local-only speech component readiness")
def voice_status(current_user: User = Depends(get_current_user)):
    del current_user
    return local_voice_status()


@router.post("/voice/transcribe", summary="Transcribe a short PCM recording using local whisper.cpp")
async def voice_transcribe(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    del current_user
    if file.content_type not in {"audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Upload a local PCM WAV recording.")
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Audio must be smaller than 8 MB.")
    try:
        transcript = await asyncio.to_thread(transcribe_local_wav, data)
    except LocalVoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return {"transcript": transcript, "provider": "local-whisper.cpp", "audio_retained": False}


@router.post("/voice/speak", summary="Synthesize a response with the local Windows speech engine")
async def voice_speak(
    request: LocalSpeechRequest,
    current_user: User = Depends(get_current_user),
):
    del current_user
    try:
        audio = await asyncio.to_thread(synthesize_local_speech, request.text)
    except LocalVoiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/memories", summary="List the current user's approved personal memories")
def list_memories(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(AssistantMemory)
        .filter(AssistantMemory.owner_id == current_user.id)
        .order_by(AssistantMemory.updated_at.desc(), AssistantMemory.id.asc())
        .limit(200)
        .all()
    )
    return {"memories": [
        {"id": row.id, "category": row.category, "content": row.content,
         "created_at": row.created_at, "updated_at": row.updated_at}
        for row in rows
    ], "count": len(rows)}


@router.post("/memories", status_code=status.HTTP_201_CREATED, summary="Save an explicitly approved personal memory")
def create_memory(
    request: MemoryCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = AssistantMemory(owner_id=current_user.id, category=request.category, content=request.content)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "category": row.category, "content": row.content,
            "created_at": row.created_at, "updated_at": row.updated_at}


@router.patch("/memories/{memory_id}", summary="Correct an approved personal memory")
def update_memory(
    memory_id: str,
    request: MemoryUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AssistantMemory).filter(
        AssistantMemory.id == memory_id, AssistantMemory.owner_id == current_user.id
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Memory not found.")
    if request.category is not None:
        row.category = request.category
    if request.content is not None:
        row.content = request.content
    row.updated_at = utc_now()
    db.commit()
    db.refresh(row)
    return {"id": row.id, "category": row.category, "content": row.content,
            "created_at": row.created_at, "updated_at": row.updated_at}


@router.delete("/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Forget an approved personal memory")
def delete_memory(
    memory_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = db.query(AssistantMemory).filter(
        AssistantMemory.id == memory_id, AssistantMemory.owner_id == current_user.id
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Memory not found.")
    db.delete(row)
    db.commit()
    return None


@router.post("/conversations", response_model=ConversationSummary, status_code=status.HTTP_201_CREATED)
def create_conversation(
    request: ConversationCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if request.case_id and get_accessible_case(db, case_id=request.case_id, user=current_user) is None:
        raise HTTPException(status_code=404, detail="Case not found.")
    now = utc_now()
    conversation = ChatConversation(
        id=str(uuid4()),
        owner_id=current_user.id,
        case_id=request.case_id,
        title=_safe_title(request.title),
        created_at=now,
        updated_at=now,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return _serialize_conversation(conversation)


@router.get("/conversations", response_model=ConversationListResponse)
def list_conversations(
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(ChatConversation).filter(ChatConversation.owner_id == current_user.id)
    if q and q.strip():
        query = query.filter(ChatConversation.title.ilike(f"%{q.strip()}%"))
    conversations = query.order_by(ChatConversation.updated_at.desc()).limit(limit).all()
    return {"conversations": [_serialize_conversation(item) for item in conversations], "count": len(conversations)}


@router.get("/conversations/{conversation_id}", response_model=ConversationResponse)
def get_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    return _serialize_conversation(conversation, include_messages=True)


@router.get("/conversations/{conversation_id}/messages", response_model=list[ChatMessageResponse])
def get_conversation_messages(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    return [_serialize_message(item) for item in sorted(conversation.messages, key=lambda row: (row.created_at, row.id))]


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename_conversation(
    conversation_id: str,
    request: ConversationRenameRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    conversation.title = _safe_title(request.title)
    conversation.updated_at = utc_now()
    db.commit()
    db.refresh(conversation)
    return _serialize_conversation(conversation)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    db.query(ChatMessage).filter(ChatMessage.conversation_id == conversation.id).delete(synchronize_session=False)
    db.delete(conversation)
    db.commit()
    return None


@router.post(
    "/conversations/{conversation_id}/messages",
    summary="Submit a message and stream the assistant response",
    description=(
        "Persists a user message and streams named SSE events: `meta`, `status`, `delta`, `tool_status`, `done`, and `error`. "
        "The authenticated conversation owner is checked before the stream starts."
    ),
    responses={200: {"description": "Server-Sent Events stream", "content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def send_message(
    conversation_id: str,
    request: ChatMessageRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    if request.client_message_id:
        existing = _idempotent_message(db, conversation, request.client_message_id)
        if existing is not None:
            existing_user, assistant = existing
            _ensure_same_idempotent_request(existing_user, request)
            return _replay_generation(conversation, assistant)
    try:
        _user_message, assistant_message = _begin_generation(
            db,
            conversation=conversation,
            user=current_user,
            request=request,
        )
    except IntegrityError:
        db.rollback()
        if request.client_message_id:
            existing = _idempotent_message(db, conversation, request.client_message_id)
            if existing is not None:
                existing_user, assistant = existing
                _ensure_same_idempotent_request(existing_user, request)
                return _replay_generation(conversation, assistant)
        raise HTTPException(status_code=409, detail="This message could not be stored safely. Refresh the conversation and retry.")
    return _generation_response(
        db,
        conversation=conversation,
        user=current_user,
        assistant_message=assistant_message,
    )


@router.post(
    "/conversations/{conversation_id}/regenerate",
    summary="Regenerate the response to the latest user message",
    responses={200: {"description": "Server-Sent Events stream", "content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
def regenerate_response(
    conversation_id: str,
    request: RegenerateRequest = Body(default=RegenerateRequest()),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversation = _owned_conversation(db, conversation_id, current_user)
    _user_message, assistant_message = _begin_generation(
        db,
        conversation=conversation,
        user=current_user,
        regenerate=True,
        external_provider_consent=request.external_provider_consent,
    )
    return _generation_response(
        db,
        conversation=conversation,
        user=current_user,
        assistant_message=assistant_message,
    )

