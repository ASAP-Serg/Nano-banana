"""
Админ-роутер: управление пользователями, обзор генераций и метрики.
"""

from datetime import datetime, timedelta
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_, func

from nano_banana.db.models import Generation, User, AdminAuditLog, MosaicPrompt
from nano_banana.tokens import TokenPayload
from nano_banana.auth import auth_service
from nano_banana.db.session import db_service
from nano_banana.config import settings
from nano_banana.rate_limit import check_rate_limit
from nano_banana.mosaic.prompts import MODES, VARIANTS, bundled_prompts, list_prompt_slots
from nano_banana.schemas import AdminPasswordRequest, MosaicPromptUpdate
from nano_banana.generation.cleanup import delete_generation_assets
from nano_banana.generation.cost import estimate_cost_usd
from nano_banana.idle import IDLE_GENERATION_DAYS, is_generation_idle
from nano_banana.storage.media import client_reference_urls, client_result_url
from nano_banana.storage.s3 import MinioService
from nano_banana.trusted_device import revoke_all_trusted_devices

router = APIRouter(prefix="/admin", tags=["admin"])
_minio: Optional[MinioService] = None


def _generation_stats_subquery(session):
    return (
        session.query(
            Generation.user_id.label("user_id"),
            func.max(Generation.created_at).label("last_generated_at"),
            func.count(Generation.id).label("generation_count"),
        )
        .group_by(Generation.user_id)
        .subquery()
    )


def _storage() -> MinioService:
    global _minio
    if _minio is None:
        _minio = MinioService()
    return _minio


def _require_admin(user: TokenPayload):
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Доступ только для админов")
    if not user.totp_enabled:
        raise HTTPException(status_code=403, detail="Включите двухфакторную аутентификацию")


def _require_superadmin(user: TokenPayload):
    _require_admin(user)
    if not bool(getattr(user, "is_superadmin", False)):
        raise HTTPException(status_code=403, detail="Только суперадмин")


def _rate_limit_admin_read(user_id: int, scope: str):
    check_rate_limit(
        f"admin-read:{scope}",
        str(user_id),
        settings.SECURITY_ADMIN_READ_MAX_REQUESTS,
        settings.SECURITY_ADMIN_READ_WINDOW_SECONDS,
        "Слишком много админ-запросов. Повторите позже.",
    )


def _rate_limit_admin_write(user_id: int):
    check_rate_limit(
        "admin-write",
        str(user_id),
        settings.SECURITY_ADMIN_WRITE_MAX_REQUESTS,
        settings.SECURITY_ADMIN_WRITE_WINDOW_SECONDS,
        "Слишком много админ-действий. Повторите позже.",
    )


def _verify_admin_password(actor: TokenPayload, password: str):
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == actor.user_id).first()
        if not db_user or not auth_service.verify_password(password, db_user.hashed_password):
            raise HTTPException(status_code=401, detail="Неверный пароль")

def _audit_admin_action(session, actor_admin_id: int, action: str, target_user_id: Optional[int], details: Optional[dict] = None):
    log_row = AdminAuditLog(
        actor_admin_id=actor_admin_id,
        target_user_id=target_user_id,
        action=action,
        details=details or {},
    )
    session.add(log_row)


def _infer_provider(gen: Generation) -> str:
    metadata = gen.generation_metadata or {}
    provider = (metadata.get("provider") or "").strip().lower()
    if provider in ("replicate", "bananalab", "openrouter"):
        return provider
    model_name = (gen.model_name or "").lower()
    if model_name.startswith("gpt-"):
        return "openrouter"
    if model_name.startswith("imagen") or "gemini" in model_name:
        return "replicate"
    if "nano-banana" in model_name:
        return "hybrid"
    return "unknown"


def _generation_full_payload(gen: Generation, username: Optional[str] = None) -> dict:
    metadata = gen.generation_metadata or {}
    model_name = gen.model_name or metadata.get("model_name") or "nano-banana-pro"
    return {
        "id": gen.id,
        "user_id": gen.user_id,
        "username": username,
        "prompt": gen.prompt,
        "negative_prompt": gen.negative_prompt,
        "generation_mode": gen.generation_mode,
        "resolution": gen.resolution,
        "image_options": metadata.get("image_options") or {},
        "aspect_ratio": gen.aspect_ratio,
        "guidance_scale": gen.guidance_scale,
        "num_inference_steps": gen.num_inference_steps,
        "seed": gen.seed,
        "model_name": model_name,
        "reference_images": client_reference_urls(gen),
        "result_url": client_result_url(gen),
        "mosaic": gen.generation_mode == "mosaic" or bool(metadata.get("mosaic")),
        "mosaic_kind": metadata.get("mosaic_kind"),
        "status": gen.status,
        "error_message": metadata.get("error"),
        "status_detail": metadata.get("status_detail"),
        "provider_phase": metadata.get("provider_phase"),
        "provider": _infer_provider(gen),
        "created_at": gen.created_at.isoformat() if gen.created_at else None,
        "provider_job_id": metadata.get("provider_job_id"),
        "provider_model": metadata.get("provider_model"),
        "provider_cost_usd": metadata.get("provider_cost_usd"),
        "gpt_rewrite_cost_usd": metadata.get("gpt_rewrite_cost_usd"),
        "estimated_cost_usd": _estimate_cost_usd(gen),
    }


def _estimate_cost_usd(gen: Generation) -> float:
    metadata = gen.generation_metadata or {}
    return estimate_cost_usd(
        model_name=gen.model_name,
        resolution=gen.resolution,
        reference_count=int(metadata.get("reference_images_count") or 0),
    )


@router.get("/users")
async def admin_list_users(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
    search: Optional[str] = None,
    idle_only: bool = Query(False),
    pending_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "users")
    now = datetime.utcnow()
    idle_cutoff = now - timedelta(days=IDLE_GENERATION_DAYS)
    with db_service.get_session() as session:
        stats = _generation_stats_subquery(session)
        query = (
            session.query(User, stats.c.last_generated_at, stats.c.generation_count)
            .outerjoin(stats, User.id == stats.c.user_id)
        )
        # Unverified regs are invisible until email confirm (stubs before code entry).
        query = query.filter(or_(User.is_admin.is_(True), User.email_verified.is_(True)))
        if search:
            needle = f"%{search.strip()}%"
            query = query.filter(or_(User.username.ilike(needle), User.email.ilike(needle)))
        if pending_only:
            # Only after email verify — unverified regs stay out of the approval queue.
            query = (
                query.filter(User.is_admin.is_(False))
                .filter(User.is_active.is_(True))
                .filter(User.email_verified.is_(True))
                .filter(User.is_approved.is_(False))
            )
        if idle_only:
            query = query.filter(User.is_admin.is_(False)).filter(
                or_(
                    and_(stats.c.last_generated_at.is_(None), User.created_at <= idle_cutoff),
                    stats.c.last_generated_at <= idle_cutoff,
                )
            )
        total = query.count()
        rows = query.order_by(User.created_at.desc()).offset(offset).limit(limit).all()

        return {
            "users": [
                {
                    "id": u.id,
                    "username": u.username,
                    "email": u.email,
                    "is_admin": bool(u.is_admin),
                    "is_superadmin": bool(getattr(u, "is_superadmin", False)),
                    "is_operator": bool(getattr(u, "is_operator", False)),
                    "is_approved": bool(getattr(u, "is_approved", False)) or bool(u.is_admin),
                    "email_verified": bool(getattr(u, "email_verified", False)),
                    "is_active": bool(u.is_active),
                    "totp_enabled": bool(getattr(u, "totp_enabled", False)),
                    "created_at": u.created_at.isoformat() if u.created_at else None,
                    "last_login": u.last_login.isoformat() if u.last_login else None,
                    "last_generated_at": last_generated_at.isoformat() if last_generated_at else None,
                    "generation_count": int(generation_count or 0),
                    "is_idle": (not bool(u.is_admin))
                    and is_generation_idle(u.created_at, last_generated_at, now=now),
                }
                for u, last_generated_at, generation_count in rows
            ],
            "meta": {
                "total": total,
                "limit": limit,
                "offset": offset,
                "idle_days": IDLE_GENERATION_DAYS,
            },
        }


@router.get("/filters")
async def admin_filters(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "filters")
    with db_service.get_session() as session:
        users = session.query(User).order_by(User.username.asc()).all()
        models = (
            session.query(func.distinct(Generation.model_name))
            .filter(Generation.model_name.isnot(None))
            .all()
        )
        provider_rows = session.query(Generation).order_by(Generation.created_at.desc()).limit(3000).all()
        providers = sorted({p for p in (_infer_provider(g) for g in provider_rows) if p and p != "unknown"})
        return {
            "users": [{"id": u.id, "username": u.username} for u in users],
            "models": sorted([m[0] for m in models if m and m[0]]),
            "providers": providers,
            "statuses": ["pending", "running", "paused", "completed", "failed"],
        }


@router.post("/users/{target_user_id}/grant-admin")
async def admin_grant_role(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_superadmin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = session.query(User).filter(User.id == target_user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        if target.id == user.user_id:
            raise HTTPException(status_code=400, detail="Нельзя назначить админом самого себя")
        target.is_admin = True
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="grant_admin",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Пользователь {target.username} назначен админом"}


@router.post("/users/{target_user_id}/grant-operator")
async def admin_grant_operator(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = session.query(User).filter(User.id == target_user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        target.is_operator = True
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="grant_operator",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"{target.username} теперь оператор мозаики"}


@router.post("/users/{target_user_id}/revoke-operator")
async def admin_revoke_operator(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = session.query(User).filter(User.id == target_user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        target.is_operator = False
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="revoke_operator",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"У {target.username} снята роль оператора"}


def _mosaic_prompt_rows(session) -> list:
    saved = {
        (row.mode, row.variant): row.body
        for row in session.query(MosaicPrompt).all()
    }
    slots = []
    for slot in list_prompt_slots():
        key = (slot["mode"], slot["variant"])
        custom = key in saved and bool(str(saved[key] or "").strip())
        slots.append(
            {
                "mode": slot["mode"],
                "variant": slot["variant"],
                "body": saved[key] if custom else slot["body"],
                "custom": custom,
            }
        )
    return slots


@router.get("/mosaic-prompts")
async def admin_mosaic_prompts(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "mosaic-prompts")
    with db_service.get_session() as session:
        return {"prompts": _mosaic_prompt_rows(session)}


@router.put("/mosaic-prompts")
async def admin_save_mosaic_prompt(
    body: MosaicPromptUpdate,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    mode = body.mode.strip().lower()
    variant = body.variant.strip()
    if mode not in MODES or variant not in VARIANTS:
        raise HTTPException(status_code=400, detail="Неизвестный слот промпта")
    if variant not in bundled_prompts(mode) and variant != "prompt":
        raise HTTPException(status_code=400, detail="В этом режиме нет такого варианта промпта")
    with db_service.get_session() as session:
        row = (
            session.query(MosaicPrompt)
            .filter(MosaicPrompt.mode == mode, MosaicPrompt.variant == variant)
            .first()
        )
        if row is None:
            row = MosaicPrompt(mode=mode, variant=variant, body=body.body)
            session.add(row)
        else:
            row.body = body.body
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="update_mosaic_prompt",
            target_user_id=None,
            details={"mode": mode, "variant": variant},
        )
        session.commit()
        return {"ok": True}


@router.post("/users/{target_user_id}/revoke-admin")
async def admin_revoke_role(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = session.query(User).filter(User.id == target_user_id).first()
        if not target:
            raise HTTPException(status_code=404, detail="Пользователь не найден")

        if target.id == user.user_id:
            raise HTTPException(status_code=400, detail="Нельзя снять права у самого себя")

        actor = session.query(User).filter(User.id == user.user_id).first()
        if bool(getattr(target, "is_superadmin", False)):
            raise HTTPException(status_code=403, detail="Нельзя снять суперадмина")
        if target.is_admin and not bool(getattr(actor, "is_superadmin", False)):
            raise HTTPException(status_code=403, detail="Снимать админов может только суперадмин")

        admins_count = session.query(User).filter(User.is_admin.is_(True)).count()
        if admins_count <= 1 and target.is_admin:
            raise HTTPException(status_code=400, detail="Нельзя снять права у последнего админа")

        target.is_admin = False
        target.is_superadmin = False
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="revoke_admin",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Права админа сняты у пользователя {target.username}"}


def _target_user(session, target_user_id: int) -> User:
    target = session.query(User).filter(User.id == target_user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return target


def _forbid_self(actor: TokenPayload, target: User):
    if target.id == actor.user_id:
        raise HTTPException(status_code=400, detail="Нельзя изменить свою учётную запись")


def _forbid_last_active_admin(session, target: User):
    if not target.is_admin:
        return
    active_admins = (
        session.query(User)
        .filter(User.is_admin.is_(True), User.is_active.is_(True))
        .count()
    )
    if active_admins <= 1:
        raise HTTPException(status_code=400, detail="Нельзя трогать последнего активного админа")


def _purge_user_files(session, user_id: int):
    storage = _storage()
    gens = session.query(Generation).filter(Generation.user_id == user_id).all()
    for gen in gens:
        delete_generation_assets(storage, gen)


@router.post("/users/{target_user_id}/approve")
async def admin_approve_user(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = _target_user(session, target_user_id)
        _forbid_self(user, target)
        if not bool(getattr(target, "email_verified", False)):
            raise HTTPException(
                status_code=400,
                detail="Сначала пользователь должен подтвердить email",
            )
        target.is_approved = True
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="approve_user",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Доступ открыт для {target.username}"}


@router.post("/users/{target_user_id}/revoke-approval")
async def admin_revoke_approval(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = _target_user(session, target_user_id)
        _forbid_self(user, target)
        if target.is_admin:
            raise HTTPException(status_code=400, detail="Админу approval не снимают")
        target.is_approved = False
        target.token_version = int(getattr(target, "token_version", 0) or 0) + 1
        revoke_all_trusted_devices(session, target.id)
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="revoke_approval",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Доступ к генерациям закрыт у {target.username}"}


@router.post("/users/{target_user_id}/deactivate")
async def admin_deactivate_user(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = _target_user(session, target_user_id)
        _forbid_self(user, target)
        _forbid_last_active_admin(session, target)
        target.is_active = False
        target.token_version = int(getattr(target, "token_version", 0) or 0) + 1
        revoke_all_trusted_devices(session, target.id)
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="deactivate_user",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Пользователь {target.username} выключен"}


@router.post("/users/{target_user_id}/activate")
async def admin_activate_user(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = _target_user(session, target_user_id)
        _forbid_self(user, target)
        if not bool(getattr(target, "email_verified", False)) and not bool(
            getattr(target, "google_sub", None)
        ):
            raise HTTPException(
                status_code=400,
                detail="Сначала пользователь должен подтвердить email",
            )
        target.is_active = True
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="activate_user",
            target_user_id=target.id,
            details={"target_username": target.username},
        )
        session.commit()
        return {"message": f"Пользователь {target.username} включён"}


@router.delete("/users/{target_user_id}")
async def admin_delete_user(
    target_user_id: int,
    body: AdminPasswordRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    _require_admin(user)
    _rate_limit_admin_write(user.user_id)
    _verify_admin_password(user, body.password)
    with db_service.get_session() as session:
        target = _target_user(session, target_user_id)
        _forbid_self(user, target)
        actor = session.query(User).filter(User.id == user.user_id).first()
        if bool(getattr(target, "is_superadmin", False)):
            raise HTTPException(status_code=403, detail="Нельзя удалить суперадмина")
        if target.is_admin and not bool(getattr(actor, "is_superadmin", False)):
            raise HTTPException(status_code=403, detail="Удалять админов может только суперадмин")
        _forbid_last_active_admin(session, target)
        username = target.username
        _purge_user_files(session, target.id)
        session.query(AdminAuditLog).filter(
            or_(
                AdminAuditLog.actor_admin_id == target.id,
                AdminAuditLog.target_user_id == target.id,
            )
        ).delete(synchronize_session=False)
        session.query(Generation).filter(Generation.user_id == target.id).delete(synchronize_session=False)
        session.delete(target)
        session.flush()
        _audit_admin_action(
            session=session,
            actor_admin_id=user.user_id,
            action="delete_user",
            target_user_id=None,
            details={"deleted_user_id": target_user_id, "target_username": username},
        )
        session.commit()
        return {"message": f"Пользователь {username} удалён"}


@router.get("/generations")
async def admin_list_generations(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
    user_id: Optional[int] = None,
    status: Optional[str] = None,
    model: Optional[str] = None,
    provider: Optional[str] = None,
    search: Optional[str] = None,
    error_only: bool = False,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "generations")
    with db_service.get_session() as session:
        query = session.query(Generation)
        if user_id is not None:
            query = query.filter(Generation.user_id == user_id)
        if status:
            query = query.filter(Generation.status == status)
        if model:
            query = query.filter(Generation.model_name == model)
        if search:
            needle = f"%{search.strip()}%"
            query = query.filter(Generation.prompt.ilike(needle))
        if error_only:
            query = query.filter(Generation.status == "failed")
        if date_from:
            dt_from = datetime.fromisoformat(date_from)
            query = query.filter(Generation.created_at >= dt_from)
        if date_to:
            dt_to = datetime.fromisoformat(date_to)
            query = query.filter(Generation.created_at <= dt_to)

        rows = query.order_by(Generation.created_at.desc()).offset(offset).limit(limit).all()
        total = query.count()

        user_ids = {g.user_id for g in rows}
        users_map = {}
        if user_ids:
            for u in session.query(User).filter(User.id.in_(user_ids)).all():
                users_map[u.id] = u.username

        payload = []
        for gen in rows:
            inferred_provider = _infer_provider(gen)
            if provider and inferred_provider != provider:
                continue
            metadata = gen.generation_metadata or {}
            payload.append(
                {
                    "id": gen.id,
                    "user_id": gen.user_id,
                    "username": users_map.get(gen.user_id),
                    "prompt": gen.prompt,
                    "status": gen.status,
                    "model_name": gen.model_name,
                    "resolution": gen.resolution,
                    "image_options": metadata.get("image_options") or {},
                    "aspect_ratio": gen.aspect_ratio,
                    "result_url": client_result_url(gen),
                    "error": metadata.get("error"),
                    "error_message": metadata.get("error"),
                    "created_at": gen.created_at.isoformat() if gen.created_at else None,
                    "provider": inferred_provider,
                }
            )

        return {"generations": payload, "meta": {"total": total, "limit": limit, "offset": offset}}


@router.get("/generations/{generation_id}")
async def admin_get_generation(
    generation_id: int,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    """Полные параметры генерации любого пользователя — для вставки в форму админом."""
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "generation_detail")
    with db_service.get_session() as session:
        gen = session.query(Generation).filter(Generation.id == generation_id).first()
        if not gen:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        owner = session.query(User).filter(User.id == gen.user_id).first()
        username = owner.username if owner else None
        return _generation_full_payload(gen, username=username)


@router.get("/overview")
async def admin_overview(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
    period_days: int = Query(30, ge=1, le=365),
    user_id: Optional[int] = None,
):
    _require_admin(user)
    _rate_limit_admin_read(user.user_id, "overview")
    cutoff = datetime.utcnow() - timedelta(days=period_days)

    with db_service.get_session() as session:
        users_total = session.query(User).count()
        active_users = (
            session.query(User)
            .filter(User.last_login.isnot(None))
            .filter(User.last_login >= cutoff)
            .count()
        )
        idle_cutoff = datetime.utcnow() - timedelta(days=IDLE_GENERATION_DAYS)
        stats = _generation_stats_subquery(session)
        idle_users = (
            session.query(User)
            .outerjoin(stats, User.id == stats.c.user_id)
            .filter(User.is_admin.is_(False))
            .filter(
                or_(
                    and_(stats.c.last_generated_at.is_(None), User.created_at <= idle_cutoff),
                    stats.c.last_generated_at <= idle_cutoff,
                )
            )
            .count()
        )

        gens_query = session.query(Generation).filter(Generation.created_at >= cutoff)
        if user_id is not None:
            gens_query = gens_query.filter(Generation.user_id == user_id)
        gens = gens_query.all()
        generations_total = len(gens)
        failed_total = sum(1 for g in gens if g.status == "failed")
        completed_total = sum(1 for g in gens if g.status == "completed")
        running_total = sum(1 for g in gens if g.status in ("pending", "running", "paused"))
        model_breakdown = {}

        spend_by_user = {}
        for g in gens:
            amount = 0.0
            source = "estimated"
            metadata = g.generation_metadata or {}
            gpt_cost = float(metadata.get("gpt_rewrite_cost_usd") or 0)
            if metadata.get("provider_cost_usd") is not None:
                amount = float(metadata.get("provider_cost_usd") or 0) + gpt_cost
                source = "fact"
            elif g.status in ("completed", "failed"):
                amount = _estimate_cost_usd(g) + gpt_cost
            else:
                amount = gpt_cost
            if g.user_id not in spend_by_user:
                spend_by_user[g.user_id] = {"amount": 0.0, "fact": 0, "estimated": 0}
            spend_by_user[g.user_id]["amount"] += amount
            spend_by_user[g.user_id][source] += 1
            model_key = g.model_name or "unknown"
            if model_key not in model_breakdown:
                model_breakdown[model_key] = {"count": 0, "amount_usd": 0.0}
            model_breakdown[model_key]["count"] += 1
            model_breakdown[model_key]["amount_usd"] += amount

        top_users = []
        if spend_by_user:
            users = session.query(User).filter(User.id.in_(list(spend_by_user.keys()))).all()
            users_map = {u.id: u for u in users}
            for uid, spend in spend_by_user.items():
                u = users_map.get(uid)
                top_users.append(
                    {
                        "user_id": uid,
                        "username": u.username if u else f"user-{uid}",
                        "email": u.email if u else None,
                        "amount_usd": round(spend["amount"], 4),
                        "fact_points": spend["fact"],
                        "estimated_points": spend["estimated"],
                    }
                )
            top_users.sort(key=lambda x: x["amount_usd"], reverse=True)
            top_users = top_users[:20]

        total_spend = round(sum(v["amount"] for v in spend_by_user.values()), 4)
        pending_approval = (
            session.query(User)
            .filter(User.is_admin.is_(False))
            .filter(User.is_active.is_(True))
            .filter(User.email_verified.is_(True))
            .filter(User.is_approved.is_(False))
            .count()
        )

        return {
            "period_days": period_days,
            "user_id": user_id,
            "users_total": users_total,
            "active_users": active_users,
            "idle_users": idle_users,
            "idle_days": IDLE_GENERATION_DAYS,
            "pending_approval": pending_approval,
            "generations_total": generations_total,
            "completed_total": completed_total,
            "failed_total": failed_total,
            "running_total": running_total,
            "spend_total_usd": total_spend,
            "spend_source": "hybrid",
            "top_users": top_users,
            "model_breakdown": [
                {
                    "model_name": k,
                    "count": v["count"],
                    "amount_usd": round(v["amount_usd"], 4),
                }
                for k, v in sorted(model_breakdown.items(), key=lambda item: item[1]["amount_usd"], reverse=True)
            ],
        }

