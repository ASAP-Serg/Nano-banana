"""
Модели базы данных для Nano Banana Pro
"""
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, Text, JSON, Float
from sqlalchemy.orm import relationship
from nano_banana.db.session import db_service

Base = db_service.Base

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String, unique=True, index=True, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=True)  # null = Google-only
    is_active = Column(Boolean, default=True)
    is_admin = Column(Boolean, default=False)  # Переименовано из is_superuser
    is_superadmin = Column(Boolean, default=False)  # владелец: снимать админов / передача при удалении
    is_operator = Column(Boolean, default=False)  # Примерка мозаики, обычная генерация остаётся
    is_approved = Column(Boolean, default=False)  # админ открыл доступ к генерациям
    replicate_api_key = Column(String, nullable=True)  # API ключ пользователя (зашифрован)
    totp_secret = Column(String, nullable=True)  # зашифрованный секрет TOTP
    totp_enabled = Column(Boolean, default=False)
    token_version = Column(Integer, default=0, nullable=False)  # bump → все JWT этого юзера мертвы
    google_sub = Column(String, unique=True, index=True, nullable=True)
    email_verified = Column(Boolean, default=False)
    # Per-user OpenRouter system prompts / chat knobs (null = built-in defaults)
    gpt_enhance_system = Column(Text, nullable=True)
    gpt_rewrite_system = Column(Text, nullable=True)
    gpt_enhance_temperature = Column(Float, nullable=True)
    gpt_rewrite_temperature = Column(Float, nullable=True)
    gpt_enhance_max_tokens = Column(Integer, nullable=True)
    gpt_rewrite_max_tokens = Column(Integer, nullable=True)
    gpt_chat_model = Column(String, nullable=True)  # OpenRouter chat slug; null = server default
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, onupdate=datetime.utcnow)
    last_login = Column(DateTime, nullable=True)

    # Связь 1 ко многим (User → Generations)
    generations = relationship("Generation", back_populates="user", cascade="all, delete-orphan")
    trusted_devices = relationship("TrustedDevice", back_populates="user", cascade="all, delete-orphan")

class Generation(Base):
    __tablename__ = "generations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    prompt = Column(Text, nullable=False)
    enhanced_prompt = Column(Text, nullable=True)
    negative_prompt = Column(Text, nullable=True)
    generation_mode = Column(String, nullable=False)  # "text-to-image" или "image-to-image"
    model_name = Column(String, nullable=True)  # Имя модели (например, "nano-banana-pro", "nano-banana", "nano-banana-2.5")
    resolution = Column(String, default="1K")
    aspect_ratio = Column(String, default="1:1")
    guidance_scale = Column(Float, default=7.5)
    num_inference_steps = Column(Integer, default=50)
    seed = Column(Integer, nullable=True)
    output_format = Column(String, default="jpg")
    result_url = Column(String, nullable=True)
    result_path = Column(String, nullable=True)
    result_data = Column(JSON, nullable=True)  # Метаданные изображения
    generation_metadata = Column(JSON, nullable=True)  # Дополнительные метаданные (переименовано из metadata, т.к. metadata зарезервировано в SQLAlchemy)
    status = Column(String, default="pending")  # pending, running, paused, completed, failed
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, onupdate=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)

    # Связь многие к 1 (Generation → User)
    user = relationship("User", back_populates="generations")


class MosaicPrompt(Base):
    """Текст промпта мозаики, если админ заменил конфиг. Пусто в таблице — берётся файл."""

    __tablename__ = "mosaic_prompts"

    id = Column(Integer, primary_key=True, index=True)
    mode = Column(String, nullable=False)  # direct | combo
    variant = Column(String, nullable=False)  # default | 3_pro | 2.5_flash | 3.1_flash
    body = Column(Text, nullable=False)


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    actor_admin_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    target_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    action = Column(String, nullable=False, index=True)  # grant_admin / revoke_admin / etc.
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class TrustedDevice(Base):
    """Устройство, на котором можно не спрашивать TOTP N дней."""

    __tablename__ = "trusted_devices"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String, unique=True, nullable=False)
    label = Column(String, nullable=True)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="trusted_devices")


class AuthEmailToken(Base):
    """Одноразовые токены: подтверждение email / сброс пароля."""

    __tablename__ = "auth_email_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    purpose = Column(String, nullable=False, index=True)  # verify | reset
    token_hash = Column(String, unique=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    used_at = Column(DateTime, nullable=True)

