"""Ключи провайдеров и персональные GPT-промпты пользователя."""
from typing import Annotated, Optional
import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from nano_banana.access import require_sensitive_access
from nano_banana.auth import auth_service
from nano_banana.db.models import User
from nano_banana.db.session import db_service
from nano_banana.generation.keys import dump_user_api_keys, parse_stored_keys
from nano_banana.providers.detect import infer_image_api_provider
from nano_banana.providers.gpt_prompt_safety import (
    DEFAULT_ENHANCE_MAX_TOKENS,
    DEFAULT_ENHANCE_TEMPERATURE,
    DEFAULT_REWRITE_MAX_TOKENS,
    DEFAULT_REWRITE_TEMPERATURE,
    effective_chat_knobs,
    normalize_max_tokens_for_store,
    normalize_temperature_for_store,
    sanitize_gpt_system_prompt,
)
from nano_banana.providers.openrouter import (
    GPT_CHAT_MODEL_CHOICES,
    PROMPT_ENHANCE_SYSTEM,
    PROMPT_REWRITE_AFTER_BLOCK_SYSTEM,
)
from nano_banana.config import settings
from nano_banana.rate_limit import check_rate_limit, client_ip_from_request
from nano_banana.schemas import (
    ReplicateApiKeyRequest,
    ReplicateApiKeyResponse,
    UserGptPromptsResponse,
    UserGptPromptsUpdate,
)
from nano_banana.tokens import TokenPayload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/users", tags=["users"])
_EMPTY = {"replicate": "", "bananalab": "", "openrouter": ""}


def _default_chat_model() -> str:
    return (settings.OPENROUTER_PROMPT_REWRITE_MODEL or "openai/gpt-4o-mini").strip()


def _normalize_chat_model(raw: Optional[str]) -> Optional[str]:
    mid = (raw or "").strip()
    if not mid:
        return None
    if mid not in GPT_CHAT_MODEL_CHOICES:
        raise ValueError("Неизвестная chat-модель GPT")
    if mid == _default_chat_model():
        return None
    return mid


def _gpt_prompts_response(db_user: User) -> UserGptPromptsResponse:
    enhance = (db_user.gpt_enhance_system or "").strip() or None
    rewrite = (db_user.gpt_rewrite_system or "").strip() or None
    enh_t, rew_t, enh_m, rew_m = effective_chat_knobs(
        enhance_temperature=getattr(db_user, "gpt_enhance_temperature", None),
        rewrite_temperature=getattr(db_user, "gpt_rewrite_temperature", None),
        enhance_max_tokens=getattr(db_user, "gpt_enhance_max_tokens", None),
        rewrite_max_tokens=getattr(db_user, "gpt_rewrite_max_tokens", None),
    )
    stored_model = (getattr(db_user, "gpt_chat_model", None) or "").strip() or None
    if stored_model and stored_model not in GPT_CHAT_MODEL_CHOICES:
        stored_model = None
    default_model = _default_chat_model()
    return UserGptPromptsResponse(
        enhance_system=enhance,
        rewrite_system=rewrite,
        enhance_default=PROMPT_ENHANCE_SYSTEM,
        rewrite_default=PROMPT_REWRITE_AFTER_BLOCK_SYSTEM,
        enhance_is_custom=bool(enhance),
        rewrite_is_custom=bool(rewrite),
        enhance_temperature=enh_t,
        rewrite_temperature=rew_t,
        enhance_max_tokens=enh_m,
        rewrite_max_tokens=rew_m,
        enhance_temperature_default=DEFAULT_ENHANCE_TEMPERATURE,
        rewrite_temperature_default=DEFAULT_REWRITE_TEMPERATURE,
        enhance_max_tokens_default=DEFAULT_ENHANCE_MAX_TOKENS,
        rewrite_max_tokens_default=DEFAULT_REWRITE_MAX_TOKENS,
        chat_model=stored_model or default_model,
        chat_model_default=default_model,
        chat_model_choices=list(GPT_CHAT_MODEL_CHOICES),
    )


def _store_or_default(raw: Optional[str], default: str) -> Optional[str]:
    """Sanitize; None/empty → default (stored as NULL). Equal to default → NULL."""
    cleaned = sanitize_gpt_system_prompt(raw)
    if cleaned is None:
        return None
    if cleaned == default.strip():
        return None
    return cleaned


def _selected_provider(keys: dict) -> str:
    if keys.get("bananalab"):
        return "bananalab"
    if keys.get("openrouter"):
        return "openrouter"
    if keys.get("replicate"):
        return "replicate"
    return "unknown"


def _key_response(message: str, keys: dict) -> ReplicateApiKeyResponse:
    has_replicate_key = bool(keys.get("replicate"))
    has_bananalab_key = bool(keys.get("bananalab"))
    has_openrouter_key = bool(keys.get("openrouter"))
    return ReplicateApiKeyResponse(
        message=message,
        has_key=has_replicate_key or has_bananalab_key or has_openrouter_key,
        has_replicate_key=has_replicate_key,
        has_bananalab_key=has_bananalab_key,
        has_openrouter_key=has_openrouter_key,
        selected_provider=_selected_provider(keys),
    )


@router.put("/api-key", response_model=ReplicateApiKeyResponse)
async def set_api_key(
    request: ReplicateApiKeyRequest,
    http_request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "api-key-put",
        f"{client_ip_from_request(http_request)}:{user.user_id}",
        20,
        3600,
        "Слишком много изменений ключей. Попробуйте позже.",
    )
    api_key = (request.api_key or "").strip()
    if not api_key:
        raise HTTPException(status_code=400, detail="API ключ пустой")
    if len(api_key) > 512:
        raise HTTPException(status_code=400, detail="API ключ слишком длинный")
    provider = (request.provider or "").strip().lower()
    if provider not in ("replicate", "bananalab", "openrouter"):
        provider = infer_image_api_provider(api_key)
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_sensitive_access(db_user)
        keys = parse_stored_keys(db_user.replicate_api_key)
        keys[provider] = api_key
        db_user.replicate_api_key = dump_user_api_keys(keys)
        session.commit()
    logger.info("[USER] API ключ (%s) сохранён для пользователя %s", provider, user.user_id)
    return _key_response(f"API ключ {provider} сохранен в зашифрованном виде", keys)


@router.get("/api-key", response_model=ReplicateApiKeyResponse)
async def get_api_key_status(user: Annotated[TokenPayload, Depends(auth_service.get_current_user)]):
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_sensitive_access(db_user)
        keys = parse_stored_keys(db_user.replicate_api_key)
    message = "Ключи сохранены на сервере (зашифрованы)" if any(keys.values()) else "Ключи на сервере не сохранены"
    return _key_response(message, keys)


@router.delete("/api-key")
async def delete_api_key(
    http_request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "api-key-del",
        f"{client_ip_from_request(http_request)}:{user.user_id}",
        20,
        3600,
        "Слишком много запросов. Попробуйте позже.",
    )
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_sensitive_access(db_user)
        db_user.replicate_api_key = None
        session.commit()
    logger.info("[USER] Все API ключи удалены для пользователя %s", user.user_id)
    return {"message": "Все API ключи удалены с сервера"}


@router.get("/gpt-prompts", response_model=UserGptPromptsResponse)
async def get_gpt_prompts(user: Annotated[TokenPayload, Depends(auth_service.get_current_user)]):
    """Personal system prompts for GPT enhance / rewrite-after-block (only this user)."""
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_sensitive_access(db_user)
        return _gpt_prompts_response(db_user)


@router.put("/gpt-prompts", response_model=UserGptPromptsResponse)
async def update_gpt_prompts(
    body: UserGptPromptsUpdate,
    http_request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    """Save personal GPT system prompts. Empty / reset_* → built-in default for that user only."""
    check_rate_limit(
        "gpt-prompts-put",
        f"{client_ip_from_request(http_request)}:{user.user_id}",
        30,
        3600,
        "Слишком много правок GPT-промптов. Попробуйте позже.",
    )
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_sensitive_access(db_user)
        try:
            if body.reset_enhance or body.enhance_system is not None:
                if body.reset_enhance or body.enhance_system == "":
                    db_user.gpt_enhance_system = None
                else:
                    db_user.gpt_enhance_system = _store_or_default(
                        body.enhance_system, PROMPT_ENHANCE_SYSTEM
                    )
            if body.reset_rewrite or body.rewrite_system is not None:
                if body.reset_rewrite or body.rewrite_system == "":
                    db_user.gpt_rewrite_system = None
                else:
                    db_user.gpt_rewrite_system = _store_or_default(
                        body.rewrite_system, PROMPT_REWRITE_AFTER_BLOCK_SYSTEM
                    )
            if body.reset_knobs:
                db_user.gpt_enhance_temperature = None
                db_user.gpt_rewrite_temperature = None
                db_user.gpt_enhance_max_tokens = None
                db_user.gpt_rewrite_max_tokens = None
            else:
                if body.enhance_temperature is not None:
                    db_user.gpt_enhance_temperature = normalize_temperature_for_store(
                        body.enhance_temperature, DEFAULT_ENHANCE_TEMPERATURE
                    )
                if body.rewrite_temperature is not None:
                    db_user.gpt_rewrite_temperature = normalize_temperature_for_store(
                        body.rewrite_temperature, DEFAULT_REWRITE_TEMPERATURE
                    )
                if body.enhance_max_tokens is not None:
                    db_user.gpt_enhance_max_tokens = normalize_max_tokens_for_store(
                        body.enhance_max_tokens, DEFAULT_ENHANCE_MAX_TOKENS
                    )
                if body.rewrite_max_tokens is not None:
                    db_user.gpt_rewrite_max_tokens = normalize_max_tokens_for_store(
                        body.rewrite_max_tokens, DEFAULT_REWRITE_MAX_TOKENS
                    )
            if body.reset_model:
                db_user.gpt_chat_model = None
            elif body.chat_model is not None:
                db_user.gpt_chat_model = _normalize_chat_model(body.chat_model)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        session.commit()
        session.refresh(db_user)
        logger.info(
            "[USER] GPT prompts updated user=%s enhance_custom=%s rewrite_custom=%s",
            user.user_id,
            bool(db_user.gpt_enhance_system),
            bool(db_user.gpt_rewrite_system),
        )
        return _gpt_prompts_response(db_user)
