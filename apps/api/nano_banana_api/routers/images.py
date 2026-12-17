"""HTTP: создать задачу генерации, список, статус. Сама генерация — в worker."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import logging
from typing import Annotated, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from PIL import Image, ImageOps
from sqlalchemy.orm.attributes import flag_modified

from nano_banana.access import require_gallery_access, require_sensitive_access
from nano_banana.auth import auth_service
from nano_banana.config import settings
from nano_banana.db.models import Generation, MosaicPrompt, User
from nano_banana.db.session import db_service
from nano_banana.generation.cleanup import cleanup_old_generations, delete_generation_assets
from nano_banana.generation.keys import load_user_api_keys, select_key_for_model
from nano_banana.generation.cost import estimate_cost_usd
from nano_banana.generation.processor import MAX_GENERATION_RETRIES, get_fallback_model, rewrite_metadata_fields
from nano_banana.generation.references import store_reference_images
from nano_banana.mosaic.prompts import MODE_IMAGE_COUNT, resolve_mosaic_prompt
from nano_banana.providers.image_parameters import image_parameters, validate_image_parameters
from nano_banana.providers.models import DEFAULT_MODEL_ID, MODEL_REGISTRY, get_model_entry, get_provider_for_model, models_available_with_keys
from nano_banana.queue.jobs import get_job_queue
from nano_banana.rate_limit import check_rate_limit, client_ip_from_request
from nano_banana.schemas import ImageGenerationRequest, ImageGenerationResponse, ImageResponse
from nano_banana.status.services import build_provider_status, build_public_service_status
from nano_banana.storage.media import client_reference_urls, client_result_url, image_file_type
from nano_banana.storage.s3 import MinioService
from nano_banana.tokens import TokenPayload

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/images", tags=["images"])
_minio: Optional[MinioService] = None


def _mosaic_label(kind: Optional[str]) -> str:
    return {
        "combo": "Мозаика · верх и низ",
        "synthetic": "Мозаика · синтетика",
        "synthetic_combo": "Мозаика · синтетика, верх и низ",
    }.get(kind or "", "Мозаика · комплект")


def _is_mosaic_record(generation_mode: Optional[str], metadata: Optional[dict]) -> bool:
    meta = metadata or {}
    return generation_mode == "mosaic" or bool(meta.get("mosaic")) or bool(meta.get("mosaic_kind"))


def _hide_mosaic_prompt(data: dict, metadata: dict, user: TokenPayload) -> dict:
    if not _is_mosaic_record(data.get("generation_mode"), metadata):
        return data
    data["generation_mode"] = "mosaic"
    data["mosaic"] = True
    data["mosaic_kind"] = metadata.get("mosaic_kind") or data.get("mosaic_kind")
    if user.is_admin:
        return data
    data["prompt"] = _mosaic_label(data.get("mosaic_kind"))
    data["negative_prompt"] = None
    for key in (
        "original_prompt",
        "sanitized_prompt",
        "sanitize_replacements",
        "sanitize_stage",
        "policy_retry_stage",
        "rewritten_prompt",
    ):
        data[key] = None
    return data


def _storage() -> MinioService:
    global _minio
    if _minio is None:
        _minio = MinioService()
    return _minio


def _queue_payload(body: ImageGenerationRequest, reference_image_urls: List[str]) -> dict:
    return {
        "prompt": body.prompt,
        "negative_prompt": body.negative_prompt,
        "generation_mode": body.generation_mode,
        "resolution": body.resolution,
        "image_options": body.image_options,
        "aspect_ratio": body.aspect_ratio,
        "guidance_scale": body.guidance_scale,
        "num_inference_steps": body.num_inference_steps,
        "seed": body.seed,
        "model_name": body.model_name or DEFAULT_MODEL_ID,
        "rewrite_prompt": bool(body.rewrite_prompt),
        "enhance_prompt": bool(body.enhance_prompt),
        "reference_images": reference_image_urls,
    }


@router.post("/generate", response_model=ImageGenerationResponse)
async def generate_image(
    http_request: Request,
    body: ImageGenerationRequest,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    with db_service.get_session() as _sess:
        _u = _sess.query(User).filter(User.id == user.user_id).first()
        if not _u or not _u.is_active:
            raise HTTPException(status_code=403, detail="Аккаунт отключён.")
        require_sensitive_access(_u)
    check_rate_limit(
        "generate-user",
        str(user.user_id),
        settings.SECURITY_GENERATE_MAX_REQUESTS,
        settings.SECURITY_GENERATE_WINDOW_SECONDS,
        "Слишком много генераций. Подождите и попробуйте позже.",
    )
    check_rate_limit(
        "generate-ip",
        client_ip_from_request(http_request),
        settings.SECURITY_GENERATE_IP_MAX_REQUESTS,
        settings.SECURITY_GENERATE_IP_WINDOW_SECONDS,
        "Слишком много генераций с этого адреса. Подождите и попробуйте позже.",
    )
    try:
        selected_model = body.model_name if body.model_name else DEFAULT_MODEL_ID
        if not get_model_entry(selected_model):
            raise HTTPException(status_code=400, detail="Неизвестная модель")
        keys = load_user_api_keys(user.user_id)
        model_provider = get_provider_for_model(selected_model, keys)
        if not model_provider:
            raise HTTPException(
                status_code=400,
                detail=f"Для модели «{selected_model}» нет подходящего API ключа. Добавьте ключ в настройках.",
            )
        select_key_for_model(user.user_id, selected_model)

        if body.generation_mode == "mosaic":
            if not user.is_operator and not user.is_admin:
                raise HTTPException(status_code=403, detail="Режим мозаики только для операторов")
            if not user.totp_enabled:
                raise HTTPException(
                    status_code=403,
                    detail="Для мозаики нужна двухфакторная аутентификация",
                )
            if body.mosaic_kind not in MODE_IMAGE_COUNT:
                raise HTTPException(status_code=400, detail="Выберите режим мозаики")
            expected = MODE_IMAGE_COUNT[body.mosaic_kind]
            refs = body.reference_images or []
            if len(refs) != expected:
                detail = {
                    "combo": "Нужны фото человека, верха и низа",
                    "synthetic": "Нужны фото лица, позы и одежды",
                    "synthetic_combo": "Нужны фото лица, позы, верха и низа",
                }.get(body.mosaic_kind, "Нужны фото человека и комплекта")
                raise HTTPException(status_code=400, detail=detail)
            with db_service.get_session() as session:
                overrides = {
                    row.variant: row.body
                    for row in session.query(MosaicPrompt).filter(MosaicPrompt.mode == body.mosaic_kind).all()
                    if row.body and str(row.body).strip()
                }
            prompt_text, variant = resolve_mosaic_prompt(body.mosaic_kind, overrides)
            slot_map = {
                "direct": "Image 1 is <person>. Image 2 is <clothing>.",
                "combo": "Image 1 is <person>. Image 2 is the top clothing. Image 3 is the bottom clothing.",
                "synthetic": "Image 1 is <person>. Image 2 is <body shape>. Image 3 is <clothing>.",
                "synthetic_combo": (
                    "Image 1 is <person>. Image 2 is <body shape>. "
                    "Image 3 is the top <clothing>. Image 4 is the bottom <clothing>."
                ),
            }.get(body.mosaic_kind, "")
            if slot_map:
                prompt_text = slot_map + "\n" + prompt_text
            body = body.model_copy(
                update={
                    "negative_prompt": None,
                    "resolution": "1K",
                    "aspect_ratio": "9:16",
                    "rewrite_prompt": False,
                    "enhance_prompt": False,
                    "reference_images": refs,
                }
            )
            job_prompt = prompt_text
            mosaic_meta = {"mosaic": True, "mosaic_kind": body.mosaic_kind, "mosaic_variant": variant}
        else:
            job_prompt = body.prompt
            mosaic_meta = {}

        capabilities = image_parameters(selected_model)
        if not capabilities["resolutions"] and (
            "resolution" not in body.model_fields_set or body.generation_mode == "mosaic"
        ):
            body = body.model_copy(update={"resolution": "auto"})
        try:
            validate_image_parameters(
                selected_model, body.resolution, body.aspect_ratio, body.image_options, body.generation_mode
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        with db_service.get_session() as session:
            active_count = (
                session.query(Generation)
                .filter(
                    Generation.user_id == user.user_id,
                    Generation.status.in_(["pending", "running", "paused"]),
                )
                .count()
            )
            if active_count >= settings.MAX_CONCURRENT_GENERATIONS:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Достигнут лимит одновременных генераций "
                        f"({settings.MAX_CONCURRENT_GENERATIONS}). Дождитесь завершения текущих."
                    ),
                )

        reference_image_urls: List[str] = []
        generation_id = None
        with db_service.get_session() as session:
            generation_metadata = {
                "model_name": selected_model,
                "provider": model_provider,
                "retry_count": 0,
                "max_retries": MAX_GENERATION_RETRIES,
                "status_detail": "В нашей очереди…",
                "provider_phase": "local_queue",
                **mosaic_meta,
                "image_options": body.image_options,
            }
            generation = Generation(
                user_id=user.user_id,
                prompt=job_prompt,
                negative_prompt=body.negative_prompt,
                generation_mode=body.generation_mode,
                model_name=selected_model,
                resolution=body.resolution,
                aspect_ratio=body.aspect_ratio,
                guidance_scale=body.guidance_scale,
                num_inference_steps=body.num_inference_steps,
                seed=body.seed,
                status="pending",
                generation_metadata=generation_metadata,
            )
            session.add(generation)
            session.commit()
            session.refresh(generation)
            generation_id = generation.id

            # Text-to-image must never keep stale refs from the UI.
            refs_in = body.reference_images if body.generation_mode != "text-to-image" else []
            if refs_in:
                try:
                    reference_image_urls = store_reference_images(
                        _storage(),
                        refs_in,
                        user.user_id,
                        allow_any_owner=bool(user.is_admin and user.totp_enabled),
                    )
                except Exception:
                    session.delete(generation)
                    session.commit()
                    raise
                generation.generation_metadata["reference_images_count"] = len(reference_image_urls)
                generation.generation_metadata["reference_image_urls"] = reference_image_urls
                flag_modified(generation, "generation_metadata")
                session.commit()

        queued = _queue_payload(body, reference_image_urls)
        if body.generation_mode == "text-to-image":
            queued["reference_images"] = []
            queued["generation_mode"] = "text-to-image"
        queued["prompt"] = job_prompt
        get_job_queue().enqueue(generation_id, user.user_id, queued)
        return ImageGenerationResponse(
            status="pending",
            image_id=generation_id,
            message="Генерация добавлена в очередь",
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:
        logger.error("[GENERATION] create failed", exc_info=True)
        raise HTTPException(status_code=500, detail="Не удалось создать задачу генерации") from None


@router.get("/list")
async def list_generations(
    request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "images-list",
        f"{client_ip_from_request(request)}:{user.user_id}",
        120,
        60,
        "Слишком много запросов к галерее. Подождите.",
    )
    query_params = request.query_params
    try:
        limit_val = int(query_params.get("limit") or 50)
        if limit_val < 1 or limit_val > 100:
            limit_val = 50
    except (ValueError, TypeError):
        limit_val = 50
    try:
        offset_val = int(query_params.get("offset") or 0)
        if offset_val < 0:
            offset_val = 0
    except (ValueError, TypeError):
        offset_val = 0

    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user:
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        require_gallery_access(db_user)
        total_count = session.query(Generation).filter(Generation.user_id == user.user_id).count()
        generations = (
            session.query(Generation)
            .filter(Generation.user_id == user.user_id)
            .order_by(Generation.created_at.desc())
            .offset(offset_val)
            .limit(limit_val)
            .all()
        )
        result = []
        for gen in generations:
            meta = gen.generation_metadata or {}
            model_name = gen.model_name or meta.get("model_name") or "nano-banana-pro"
            site_ready = None
            if gen.completed_at and gen.created_at:
                try:
                    site_ready = round((gen.completed_at - gen.created_at).total_seconds(), 1)
                except Exception:
                    site_ready = None
            result_url = client_result_url(gen)
            extra = rewrite_metadata_fields(meta)
            # Don't show "Монез готов, сохраняем…" when we already expose /file.
            if result_url and extra.get("persist_pending"):
                extra["status_detail"] = None
            if gen.status == "completed":
                extra["status_detail"] = None
                extra["provider_phase"] = None
            estimated = estimate_cost_usd(
                model_name=model_name,
                resolution=gen.resolution,
                reference_count=int(meta.get("reference_images_count") or 0),
            )
            item = ImageResponse(
                id=gen.id,
                user_id=gen.user_id,
                prompt=gen.prompt,
                negative_prompt=gen.negative_prompt,
                generation_mode=gen.generation_mode,
                resolution=gen.resolution,
                aspect_ratio=gen.aspect_ratio,
                result_url=result_url,
                status=gen.status,
                created_at=gen.created_at,
                completed_at=gen.completed_at,
                site_ready_seconds=site_ready,
                error_message=meta.get("error"),
                model_name=model_name,
                retry_count=int(meta.get("retry_count", 0) or 0),
                max_retries=int(meta.get("max_retries", MAX_GENERATION_RETRIES) or MAX_GENERATION_RETRIES),
                fallback_model=get_fallback_model(model_name),
                **extra,
                estimated_cost_usd=estimated,
            )
            data = item.model_dump() if hasattr(item, "model_dump") else item.dict()
            if data.get("created_at"):
                data["created_at"] = data["created_at"].isoformat()
            if data.get("completed_at"):
                data["completed_at"] = data["completed_at"].isoformat()
            result.append(_hide_mosaic_prompt(data, meta, user))
        return JSONResponse(
            content={
                "generations": result,
                "meta": {
                    "total": total_count,
                    "shown": len(result),
                    "limit": limit_val,
                    "offset": offset_val,
                    "storage_info": {
                        "retention_days": 7,
                        "message": "Изображения хранятся 7 дней, затем автоматически удаляются",
                    },
                },
            }
        )


@router.get("/models")
async def get_available_models(user: Annotated[TokenPayload, Depends(auth_service.get_current_user)]):
    keys = load_user_api_keys(user.user_id)
    unlocked = [key for key in models_available_with_keys(keys) if image_parameters(key)["serving"]]
    models = {}
    for key, entry in MODEL_REGISTRY.items():
        models[key] = {
            "display_name": entry["display_name"],
            "description": entry["description"],
            "name": entry.get("replicate_slug") or entry.get("openrouter_slug") or key,
            "providers": entry.get("providers", []),
            "color": entry.get("color", "replicate"),
            "parameters": image_parameters(key),
            "params_profile": entry.get("params_profile", "nano"),
            "group": entry.get("group") or entry.get("color", "replicate"),
            "available": key in unlocked,
            "moonez_model": entry.get("moonez_model"),
        }
    default_model = DEFAULT_MODEL_ID if DEFAULT_MODEL_ID in unlocked else next(iter(unlocked), DEFAULT_MODEL_ID)
    return {
        "models": models,
        "default_model": default_model,
        "bananalab_key_prefix": "bh_",
        "bananalab_key_prefix_legacy": "nb_",
        "replicate_key_prefix_hint": "r8_",
        "openrouter_key_prefix_hint": "sk-or",
        "provider_colors": {
            "bananalab": "#f59e0b",
            "replicate": "#3b82f6",
            "openrouter": "#10b981",
        },
    }


@router.get("/service-status")
@router.get("/bananahub-health")
async def get_service_status(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    # Только для авторизованных — без публичного recon-баннера.
    return build_public_service_status(
        user_id=user.user_id,
        include_internals=False,
    )


@router.get("/provider-status")
async def get_provider_status(
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
    model_name: Optional[str] = None,
):
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user or not db_user.is_active:
            raise HTTPException(status_code=403, detail="Аккаунт отключён.")
        require_sensitive_access(db_user)
    return build_provider_status(user.user_id, model_name)


def _load_accessible_generation(session, generation_id: int, user: TokenPayload) -> Generation:
    generation = session.query(Generation).filter(Generation.id == generation_id).first()
    if not generation:
        raise HTTPException(status_code=404, detail="Генерация не найдена")
    if generation.user_id == user.user_id:
        return generation
    if user.is_admin and user.totp_enabled:
        return generation
    raise HTTPException(status_code=404, detail="Генерация не найдена")


def _media_bytes_response(data: bytes, content_type: str, *, download: bool = False) -> Response:
    content_type, extension = image_file_type(data, content_type)
    disposition = "attachment" if download else "inline"
    filename = f'; filename="nano-banana.{extension}"' if download else ""
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "Cache-Control": "private, max-age=60",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"{disposition}{filename}",
        },
    )


def _minio_bytes(source: Optional[str]):
    if not source or not isinstance(source, str):
        return None
    # Client-facing /api/.../file URLs are not MinIO keys.
    if source.startswith(("/api/", "http://", "https://")):
        return None
    try:
        return _storage().get_object_bytes(source)
    except (FileNotFoundError, ValueError):
        return None


@lru_cache(maxsize=128)
def _gallery_preview(source: str) -> bytes:
    original = _minio_bytes(source)
    if not original:
        raise FileNotFoundError(source)
    with Image.open(BytesIO(original[0])) as image:
        image.draft("RGB", (640, 640))
        preview = ImageOps.exif_transpose(image)
        preview.thumbnail((640, 640))
        with BytesIO() as output:
            preview.convert("RGB").save(output, format="JPEG", quality=78)
            return output.getvalue()


def _webp_download(data: bytes) -> bytes:
    if image_file_type(data)[0] == "image/webp":
        return data
    with Image.open(BytesIO(data)) as image:
        if image.width * image.height > 32_000_000:
            raise ValueError("Изображение слишком велико для конвертации")
        with BytesIO() as output:
            ImageOps.exif_transpose(image).convert("RGBA").save(output, "WEBP", quality=95, method=2)
            return output.getvalue()


@router.get("/{generation_id}/file")
def get_generation_file(
    generation_id: int,
    request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
    download: bool = False,
    preview: bool = False,
    webp: bool = False,
):
    check_rate_limit(
        "media-file",
        str(user.user_id),
        settings.SECURITY_MEDIA_MAX_REQUESTS,
        settings.SECURITY_MEDIA_WINDOW_SECONDS,
        "Слишком много загрузок изображений. Подождите.",
    )
    with db_service.get_session() as session:
        generation = _load_accessible_generation(session, generation_id, user)
        if generation.user_id == user.user_id:
            db_user = session.query(User).filter(User.id == user.user_id).first()
            if not db_user:
                raise HTTPException(status_code=404, detail="Генерация не найдена")
            require_gallery_access(db_user)
        source = getattr(generation, "result_path", None) or generation.result_url
        if not source or (
            isinstance(source, str) and source.startswith(("https://", "http://"))
        ):
            raise HTTPException(status_code=404, detail="Генерация не найдена")

    preview = preview and not download
    variant = "preview-640-v1" if preview else "download-v2" if download else "inline-v2"
    if download and webp:
        variant = "download-webp-v1"
    # Result objects use unique storage keys. Renew authorization before serving a cached copy.
    etag = '"' + sha256(f"{variant}:{source}".encode()).hexdigest() + '"'
    cache_headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if any(tag.strip().removeprefix("W/") == etag for tag in request.headers.get("if-none-match", "").split(",")):
        return Response(status_code=304, headers=cache_headers)

    if preview:
        try:
            response = _media_bytes_response(_gallery_preview(source), "image/jpeg")
        except (OSError, Image.DecompressionBombError):
            raise HTTPException(status_code=404, detail="Превью недоступно") from None
        response.headers.update(cache_headers)
        return response

    got = _minio_bytes(source)
    if got:
        data, content_type = got
        if download and webp:
            try:
                data, content_type = _webp_download(data), "image/webp"
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                raise HTTPException(status_code=422, detail="Не удалось сохранить в WebP") from exc
        response = _media_bytes_response(data, content_type, download=download)
        response.headers.update(cache_headers)
        return response

    raise HTTPException(status_code=404, detail="Генерация не найдена")


@router.get("/{generation_id}/reference/{index}")
async def get_generation_reference(
    generation_id: int,
    index: int,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "media-ref",
        str(user.user_id),
        settings.SECURITY_MEDIA_MAX_REQUESTS,
        settings.SECURITY_MEDIA_WINDOW_SECONDS,
        "Слишком много загрузок изображений. Подождите.",
    )
    with db_service.get_session() as session:
        generation = _load_accessible_generation(session, generation_id, user)
        if generation.user_id == user.user_id:
            db_user = session.query(User).filter(User.id == user.user_id).first()
            if not db_user:
                raise HTTPException(status_code=404, detail="Генерация не найдена")
            require_gallery_access(db_user)
        stored = (generation.generation_metadata or {}).get("reference_image_urls") or []
        if index < 0 or index >= len(stored) or not stored[index]:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        source = stored[index]
    try:
        data, content_type = _storage().get_object_bytes(source)
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="Генерация не найдена") from None
    return _media_bytes_response(data, content_type)


@router.get("/{generation_id}")
async def get_generation_full(
    generation_id: int,
    http_request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "images-get",
        f"{client_ip_from_request(http_request)}:{user.user_id}",
        180,
        60,
        "Слишком много запросов. Подождите.",
    )
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        require_gallery_access(db_user)
        generation = session.query(Generation).filter(
            Generation.id == generation_id,
            Generation.user_id == user.user_id,
        ).first()
        if not generation:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        metadata = generation.generation_metadata or {}
        model_name = generation.model_name or metadata.get("model_name", "nano-banana-pro")
        payload = {
            "id": generation.id,
            "prompt": generation.prompt,
            "negative_prompt": generation.negative_prompt,
            "generation_mode": generation.generation_mode,
            "resolution": generation.resolution,
            "aspect_ratio": generation.aspect_ratio,
            "guidance_scale": generation.guidance_scale,
            "num_inference_steps": generation.num_inference_steps,
            "seed": generation.seed,
            "model_name": model_name,
            "reference_images": client_reference_urls(generation),
            "result_url": client_result_url(generation),
            "status": generation.status,
            "error_message": metadata.get("error"),
            **rewrite_metadata_fields(metadata),
            "estimated_cost_usd": estimate_cost_usd(
                model_name=model_name,
                resolution=generation.resolution,
                reference_count=int(metadata.get("reference_images_count") or 0),
            ),
        }
        if generation.status == "completed":
            payload["status_detail"] = None
            payload["provider_phase"] = None
        return _hide_mosaic_prompt(payload, metadata, user)


@router.delete("/{generation_id}")
async def delete_generation(
    generation_id: int,
    http_request: Request,
    user: Annotated[TokenPayload, Depends(auth_service.get_current_user)],
):
    check_rate_limit(
        "gen-delete",
        f"{client_ip_from_request(http_request)}:{user.user_id}",
        60,
        3600,
        "Слишком много удалений. Подождите.",
    )
    with db_service.get_session() as session:
        db_user = session.query(User).filter(User.id == user.user_id).first()
        if not db_user:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        require_gallery_access(db_user)
        generation = session.query(Generation).filter(
            Generation.id == generation_id,
            Generation.user_id == user.user_id,
        ).first()
        if not generation:
            raise HTTPException(status_code=404, detail="Генерация не найдена")
        delete_generation_assets(_storage(), generation)
        session.delete(generation)
        session.commit()
        return {"message": "Генерация удалена"}


@router.post("/cleanup")
async def cleanup_endpoint(user: Annotated[TokenPayload, Depends(auth_service.get_current_user)]):
    if not user.is_admin or not user.totp_enabled:
        raise HTTPException(status_code=403, detail="Доступ запрещен")
    return cleanup_old_generations(_storage())
