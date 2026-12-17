"""
Схемы данных для Nano Banana Pro API
"""
import re
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from typing import Optional, List
from datetime import datetime

from nano_banana.providers.image_parameters import GPT_ASPECTS, WIDE

MAX_PROMPT_LENGTH = 8000
MAX_NEGATIVE_PROMPT_LENGTH = 2000
MAX_GPT_SYSTEM_PROMPT_LENGTH = 6000
MAX_REFERENCE_IMAGES = 4
MAX_MODEL_NAME_LENGTH = 64
ALLOWED_RESOLUTIONS = frozenset({"auto", "1K", "2K", "4K"})
ALLOWED_ASPECT_RATIOS = frozenset((*GPT_ASPECTS, *WIDE))
ALLOWED_GENERATION_MODES = frozenset({"text-to-image", "image-to-image", "mosaic"})

# Discord-style: nick#1234 (nick 2–28, tag exactly 4 digits).
_NICK_RE = re.compile(r"^[\w.-]{2,28}$", re.UNICODE)
_TAG_RE = re.compile(r"^\d{4}$")
_USERNAME_RE = re.compile(r"^[\w.-]{2,28}#\d{4}$", re.UNICODE)


def normalize_nick(value: str) -> str:
    nick = (value or "").strip()
    if (
        not _NICK_RE.fullmatch(nick)
        or nick[0] in ".-_"
        or nick[-1] in ".-"
        or "<" in nick
        or ">" in nick
        or "#" in nick
    ):
        raise ValueError("Ник: 2–28 символов, буквы и цифры, внутри можно . _ -")
    return nick


def normalize_tag(value: str) -> str:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if len(digits) != 4:
        raise ValueError("Тег: ровно 4 цифры (как в Discord)")
    return digits


def compose_username(nick: str, tag: str) -> str:
    return f"{normalize_nick(nick)}#{normalize_tag(tag)}"


def split_username(value: str) -> tuple[str, str]:
    text = (value or "").strip()
    if "#" not in text:
        raise ValueError("Формат имени: ник#1234")
    nick, _, tag = text.rpartition("#")
    return normalize_nick(nick), normalize_tag(tag)


def normalize_username(value: str) -> str:
    """Full Discord-style username nick#dddd."""
    nick, tag = split_username(value)
    return f"{nick}#{tag}"


# Аутентификация
class UserCreateRequest(BaseModel):
    username: str
    email: EmailStr
    password: str

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        return normalize_username(v)
    
    @field_validator('password')
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 10:
            raise ValueError('Пароль должен быть не менее 10 символов')
        if len(v.encode('utf-8')) > 72:
            raise ValueError('Пароль слишком длинный (максимум 72 байта)')
        return v

class UserLoginRequest(BaseModel):
    username_or_email: str
    password: str
    totp_code: Optional[str] = None
    remember_device: bool = False

    @field_validator("totp_code")
    @classmethod
    def validate_login_totp(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        digits = "".join(ch for ch in str(v) if ch.isdigit())
        if not digits:
            return None
        if len(digits) != 6:
            raise ValueError("Код: 6 цифр")
        return digits


class TotpCompleteRequest(BaseModel):
    code: str
    remember_device: bool = False

    @field_validator("code")
    @classmethod
    def validate_complete_code(cls, v: str) -> str:
        digits = "".join(ch for ch in str(v) if ch.isdigit())
        if len(digits) != 6:
            raise ValueError("Код: 6 цифр")
        return digits


class UserResponse(BaseModel):
    id: int
    username: str
    email: str
    is_active: bool
    is_admin: bool
    is_superadmin: bool = False
    is_operator: bool = False
    is_approved: bool = False
    totp_enabled: bool = False
    has_password: bool = True
    google_linked: bool = False
    email_verified: bool = False
    created_at: datetime
    
    class Config:
        from_attributes = True


class UpdateEmailRequest(BaseModel):
    email: EmailStr
    current_password: str = ""


class DeleteAccountRequest(BaseModel):
    """Self-delete. Always requires confirm=УДАЛИТЬ; password users also need current_password."""

    current_password: str = ""
    confirm: str = ""
    transfer_superadmin_to: Optional[int] = None

    @field_validator("confirm")
    @classmethod
    def validate_delete_confirm(cls, v: str) -> str:
        text = (v or "").strip()
        if text != "УДАЛИТЬ":
            raise ValueError("Для удаления введите слово УДАЛИТЬ")
        return text


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str

    @field_validator("token")
    @classmethod
    def validate_reset_token(cls, v: str) -> str:
        text = (v or "").strip()
        if len(text) < 20:
            raise ValueError("Некорректный токен")
        return text

    @field_validator("new_password")
    @classmethod
    def validate_reset_password(cls, v: str) -> str:
        if len(v or "") < 10:
            raise ValueError("Новый пароль: не меньше 10 символов")
        if len((v or "").encode("utf-8")) > 72:
            raise ValueError("Пароль слишком длинный (максимум 72 байта)")
        return v


class VerifyEmailRequest(BaseModel):
    token: str

    @field_validator("token")
    @classmethod
    def validate_verify_token(cls, v: str) -> str:
        text = (v or "").strip()
        if len(text) < 20:
            raise ValueError("Некорректный токен")
        return text


class VerifyEmailCodeRequest(BaseModel):
    email: EmailStr
    code: str

    @field_validator("code")
    @classmethod
    def validate_verify_code(cls, v: str) -> str:
        digits = "".join(ch for ch in str(v or "") if ch.isdigit())
        if len(digits) != 8:
            raise ValueError("Введите 8-значный код из письма")
        return digits


class ResendVerifyRequest(BaseModel):
    email: EmailStr


class CompleteProfileRequest(BaseModel):
    username: str

    @field_validator("username")
    @classmethod
    def validate_profile_username(cls, v: str) -> str:
        return normalize_username(v)

class AdminPasswordRequest(BaseModel):
    password: str

    @field_validator("password")
    @classmethod
    def validate_admin_password(cls, v: str) -> str:
        text = v or ""
        if not text.strip():
            raise ValueError("Нужен ваш пароль")
        if len(text) > 72:
            raise ValueError("Пароль слишком длинный")
        return text


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("current_password")
    @classmethod
    def validate_current_password(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("Нужен текущий пароль")
        return v

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, v: str) -> str:
        if len(v or "") < 10:
            raise ValueError("Новый пароль: не меньше 10 символов")
        if len((v or "").encode("utf-8")) > 72:
            raise ValueError("Пароль слишком длинный (максимум 72 байта)")
        return v


class UsernameChangeRequest(BaseModel):
    current_password: str = ""
    username: str

    @field_validator("current_password")
    @classmethod
    def validate_current_password(cls, v: str) -> str:
        # Пустой допустим для Google-only (проверка в роутере).
        return (v or "").strip()

    @field_validator("username")
    @classmethod
    def validate_new_username(cls, v: str) -> str:
        return normalize_username(v)


class MosaicPromptUpdate(AdminPasswordRequest):
    mode: str
    variant: str
    body: str

    @field_validator("body")
    @classmethod
    def validate_mosaic_body(cls, v: str) -> str:
        text = (v or "").strip()
        if len(text) < 20:
            raise ValueError("Промпт слишком короткий")
        if len(text) > 20000:
            raise ValueError("Промпт слишком длинный")
        return text


class TotpConfirmRequest(BaseModel):
    code: str

    @field_validator("code")
    @classmethod
    def validate_totp_code(cls, v: str) -> str:
        digits = "".join(ch for ch in (v or "") if ch.isdigit())
        if len(digits) != 6:
            raise ValueError("Код: 6 цифр")
        return digits


class ReplicateApiKeyRequest(BaseModel):
    api_key: str
    provider: Optional[str] = None

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, v: str) -> str:
        key = (v or "").strip()
        if not key or len(key) > 512:
            raise ValueError("Некорректный API ключ")
        return key

class ReplicateApiKeyResponse(BaseModel):
    message: str
    has_key: bool
    has_replicate_key: Optional[bool] = None
    has_bananalab_key: Optional[bool] = None
    has_openrouter_key: Optional[bool] = None
    selected_provider: Optional[str] = None


class UserGptPromptsResponse(BaseModel):
    """Personal GPT system prompts + chat knobs; null custom = built-in default."""

    enhance_system: Optional[str] = None
    rewrite_system: Optional[str] = None
    enhance_default: str
    rewrite_default: str
    enhance_is_custom: bool = False
    rewrite_is_custom: bool = False
    enhance_temperature: float
    rewrite_temperature: float
    enhance_max_tokens: int
    rewrite_max_tokens: int
    enhance_temperature_default: float
    rewrite_temperature_default: float
    enhance_max_tokens_default: int
    rewrite_max_tokens_default: int
    chat_model: Optional[str] = None
    chat_model_default: str
    chat_model_choices: List[str] = []


class UserGptPromptsUpdate(BaseModel):
    """Omit a field to leave it unchanged; empty string / reset_* clears that slot to default."""

    enhance_system: Optional[str] = None
    rewrite_system: Optional[str] = None
    enhance_temperature: Optional[float] = None
    rewrite_temperature: Optional[float] = None
    enhance_max_tokens: Optional[int] = None
    rewrite_max_tokens: Optional[int] = None
    chat_model: Optional[str] = None
    reset_enhance: bool = False
    reset_rewrite: bool = False
    reset_knobs: bool = False
    reset_model: bool = False

    @field_validator("enhance_system", "rewrite_system")
    @classmethod
    def validate_system_prompt(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        # Empty string = explicit reset; non-empty goes through sanitize on the router.
        text = str(v).replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(text) > MAX_GPT_SYSTEM_PROMPT_LENGTH:
            raise ValueError(f"Промпт слишком длинный (макс. {MAX_GPT_SYSTEM_PROMPT_LENGTH})")
        return text

    @field_validator("enhance_temperature", "rewrite_temperature")
    @classmethod
    def validate_temperature(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        num = float(v)
        if num < 0.0 or num > 1.5:
            raise ValueError("temperature: 0.0–1.5")
        return num

    @field_validator("enhance_max_tokens", "rewrite_max_tokens")
    @classmethod
    def validate_max_tokens(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        num = int(v)
        if num < 64 or num > 2000:
            raise ValueError("max_tokens: 64–2000")
        return num


# Генерация изображений
class ImageGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    prompt: str
    negative_prompt: Optional[str] = None
    generation_mode: str = "text-to-image"
    resolution: str = "1K"
    image_options: dict[str, str] = Field(default_factory=dict, max_length=4)
    aspect_ratio: str = "1:1"
    guidance_scale: float = 7.5
    num_inference_steps: int = 50
    seed: Optional[int] = None
    reference_images: Optional[List[str]] = None
    model_name: Optional[str] = None
    rewrite_prompt: Optional[bool] = False  # GPT rewrite after content-policy block
    enhance_prompt: Optional[bool] = False  # GPT expand/improve prompt before generation
    mosaic_kind: Optional[str] = None
    mosaic_variant: Optional[str] = None  # 3_pro | 2.5_flash | 3.1_flash

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, v: str) -> str:
        text = (v or "").strip()
        if not text:
            raise ValueError("Нужно описание")
        if len(text) > MAX_PROMPT_LENGTH:
            raise ValueError(f"Описание слишком длинное (максимум {MAX_PROMPT_LENGTH} символов)")
        return text

    @field_validator("negative_prompt")
    @classmethod
    def validate_negative(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        text = v.strip()
        if not text:
            return None
        if len(text) > MAX_NEGATIVE_PROMPT_LENGTH:
            raise ValueError(
                f"Негативный промпт слишком длинный (максимум {MAX_NEGATIVE_PROMPT_LENGTH} символов)"
            )
        return text

    @field_validator("generation_mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        mode = (v or "").strip()
        if mode not in ALLOWED_GENERATION_MODES:
            raise ValueError("Некорректный режим генерации")
        return mode

    @field_validator("resolution")
    @classmethod
    def validate_resolution(cls, v: str) -> str:
        res = (v or "").strip()
        if res not in ALLOWED_RESOLUTIONS:
            raise ValueError("Разрешение: 1K, 2K или 4K")
        return res

    @field_validator("aspect_ratio")
    @classmethod
    def validate_aspect(cls, v: str) -> str:
        aspect = (v or "").strip()
        if aspect not in ALLOWED_ASPECT_RATIOS:
            raise ValueError("Некорректное соотношение сторон")
        return aspect

    @field_validator("guidance_scale")
    @classmethod
    def validate_guidance(cls, v: float) -> float:
        if v < 1 or v > 30:
            raise ValueError("Guidance должен быть от 1 до 30")
        return v

    @field_validator("num_inference_steps")
    @classmethod
    def validate_steps(cls, v: int) -> int:
        if v < 1 or v > 100:
            raise ValueError("Шаги: от 1 до 100")
        return v

    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        name = v.strip()
        if not name:
            return None
        if len(name) > MAX_MODEL_NAME_LENGTH or "<" in name or ">" in name:
            raise ValueError("Некорректное имя модели")
        from nano_banana.providers.models import get_model_entry

        key = name.lower()
        if get_model_entry(key) is None:
            raise ValueError("Неизвестная модель")
        return key

    @field_validator("mosaic_kind")
    @classmethod
    def validate_mosaic_kind(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        kind = v.strip().lower()
        if kind not in {"direct", "combo", "synthetic", "synthetic_combo"}:
            raise ValueError("Режим мозаики: примерка или синтетика")
        return kind

    @field_validator("mosaic_variant")
    @classmethod
    def validate_mosaic_variant(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        variant = v.strip()
        if variant not in {"3_pro", "2.5_flash", "3.1_flash"}:
            raise ValueError("Промпт мозаики: 3 pro, 2.5 flash или 3.1 flash")
        return variant

    @field_validator("reference_images")
    @classmethod
    def validate_references(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if not v:
            return None
        if len(v) > MAX_REFERENCE_IMAGES:
            raise ValueError(f"Максимум {MAX_REFERENCE_IMAGES} референса")
        return v

class ImageGenerationResponse(BaseModel):
    status: str
    image_id: Optional[int] = None
    image_url: Optional[str] = None
    message: Optional[str] = None

class ImageResponse(BaseModel):
    image_options: dict[str, str] = Field(default_factory=dict)
    id: int
    user_id: int
    prompt: str
    negative_prompt: Optional[str]
    generation_mode: str
    resolution: str
    aspect_ratio: str
    result_url: Optional[str]
    status: str
    created_at: datetime
    completed_at: Optional[datetime] = None
    # Seconds from create (click) until downloadable on the site.
    site_ready_seconds: Optional[float] = None
    error_message: Optional[str] = None
    model_name: Optional[str] = None  # Модель, использованная для генерации
    retry_count: Optional[int] = 0  # Количество уже выполненных ретраев
    max_retries: Optional[int] = 5  # Максимум ретраев для текущей генерации
    fallback_model: Optional[str] = None  # Рекомендуемая fallback-модель для быстрого перезапуска
    provider: Optional[str] = None
    original_prompt: Optional[str] = None
    sanitized_prompt: Optional[str] = None
    sanitize_replacements: Optional[List[str]] = None
    sanitize_stage: Optional[str] = None  # nsfw_only | soft_lookalike
    policy_retry_stage: Optional[str] = None  # nsfw_only | gpt_rewrite | soft_lookalike
    rewritten_prompt: Optional[str] = None
    rewrite_model: Optional[str] = None
    rewrite_error: Optional[str] = None
    rewrite_requested: Optional[bool] = None
    enhance_requested: Optional[bool] = None
    policy_gpt_attempts: Optional[List[dict]] = None
    provider_job_id: Optional[str] = None
    provider_model: Optional[str] = None
    provider_cost_usd: Optional[float] = None
    gpt_rewrite_cost_usd: Optional[float] = None
    estimated_cost_usd: Optional[float] = None
    provider_phase: Optional[str] = None
    status_detail: Optional[str] = None
    persist_pending: bool = False
    mosaic: bool = False
    mosaic_kind: Optional[str] = None
    
    class Config:
        from_attributes = True

