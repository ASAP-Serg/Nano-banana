"""
Сервис генерации изображений через OpenRouter Image API.
"""
from __future__ import annotations

import base64
import logging
from typing import Any, Dict, List, Optional

import requests

from nano_banana.config import settings
from nano_banana.generation.cost import extract_openrouter_chat_cost_usd
from nano_banana.providers.gpt_prompt_safety import (
    DEFAULT_ENHANCE_MAX_TOKENS,
    DEFAULT_ENHANCE_TEMPERATURE,
    DEFAULT_REWRITE_MAX_TOKENS,
    DEFAULT_REWRITE_TEMPERATURE,
    clamp_max_tokens,
    clamp_temperature,
    resolve_system_prompt,
)
from nano_banana.providers.models import get_model_entry, openrouter_slug

logger = logging.getLogger(__name__)

OPENROUTER_IMAGES_URL = "https://openrouter.ai/api/v1/images"
OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_ALLOWED_ASPECTS = frozenset({"1:1", "3:2", "2:3", "auto"})

PROMPT_REWRITE_AFTER_BLOCK_SYSTEM = (
    "Фильтр контента отклонил генерацию. Ты делаешь МИНИМАЛЬНУЮ правку промпта, "
    "чтобы запрос прошёл, а картинка осталась той же по смыслу.\n"
    "Приоритет: сохранить почти дословно структуру и все указания пользователя.\n"
    "Обязательно сохрани без искажения:\n"
    "- ссылки на референсы (реф 1 / ref 1 / reference #2 / «с 2-го и 3-го» и т.п.) и что именно с них брать "
    "(поза, лицо, одежда, цвет, фон, стиль);\n"
    "- объекты, роли, число персонажей, композицию, ракурс;\n"
    "- язык исходного текста.\n"
    "Имена знаменитостей: НЕ пиши имя и НЕ заменяй на голое «актриса/актёр/девушка/женщина/мужчина». "
    "Нужен УЗНАВАЕМЫЙ анонимный lookalike: возрастная группа + волосы (длина/цвет/фактура) + глаза + "
    "форма лица + кожа + 1–2 фирменные черты внешности этой конкретной персоны "
    "(пример: Taylor Swift → длинные светло-русые волны, голубые глаза, овальное лицо, улыбка поп-звезды). "
    "Цель — визуально та же знаменитость, без имени в тексте.\n"
    "Жёсткий NSFW/gore → мягкий художественный намёк (tasteful, implied, soft light, draped fabric), "
    "но того же персонажа-lookalike не выкидывай и не подменяй другой внешностью. "
    "Бренды/copyrighted characters → нейтральное описание.\n"
    "Запрещено: придумывать новый свет/стиль/локацию, раздувать текст, переставлять роли рефов, "
    "убирать нумерацию рефов. Верни ТОЛЬКО один новый промпт."
)

PROMPT_ENHANCE_SYSTEM = (
    "Ты редактор image-промптов. Цель — СЛЕГКА прояснить черновик, сохранив его смысл и неоднозначности. "
    "НЕ переписывай сцену и НЕ конкурируй с референс-изображениями.\n"
    "Жёсткие правила:\n"
    "1) Правь минимум: грамматика, явные опечатки, чуть яснее те же слова. Длина ≈ черновик (±25%).\n"
    "2) Рефы: если пользователь УЖЕ написал «реф 1 / refs 2-3 / с 2 и 3» — сохрани номера и роли как есть. "
    "Если номеров НЕТ («эта утка», «цвета которые есть») — НЕ придумывай «duck from reference 1» "
    "и НЕ назначай сам «цвета с рефов 2 и 3». Оставь его формулировку.\n"
    "3) Недосказанность оставляй: «надо подумать какого тона», «примерно», «или» — не решай за пользователя "
    "и не привязывай «тон/цвет/стиль» к последнему упомянутому предмету (например розовый), "
    "если он явно не сказал «тон розового». Чаще «тон» относится ко всему объекту/персонажу (утка целиком).\n"
    "4) Не добавляй от себя свет, камеру, стиль, атмосферу, одежду, фон, эмоции.\n"
    "5) Не добавляй NSFW, имена знаменитостей, бренды, copyrighted characters.\n"
    "Верни ТОЛЬКО итоговый промпт, без пояснений."
)

# Allowlist for per-user chat model (OpenRouter slugs). Unknown → server default.
GPT_CHAT_MODEL_CHOICES: tuple[str, ...] = (
    "openai/gpt-4o-mini",
    "openai/gpt-4o",
    "openai/gpt-4.1-mini",
    "openai/gpt-4.1",
    "google/gemini-2.0-flash-001",
    "google/gemini-2.5-flash",
    "anthropic/claude-3.5-sonnet",
    "anthropic/claude-sonnet-4",
)


def _map_aspect_ratio(aspect_ratio: str) -> str:
    ratio = (aspect_ratio or "1:1").strip()
    if ratio in OPENROUTER_ALLOWED_ASPECTS:
        return ratio
    if ratio in {"16:9", "4:3", "21:9", "5:4"}:
        return "3:2"
    if ratio in {"9:16", "3:4", "2:3"}:
        return "2:3"
    return "auto"


def _build_input_references(reference_images: Optional[List[Any]]) -> List[dict]:
    """Only data: URLs — never forward raw http(s) (SSRF / SSRF-via-provider)."""
    refs: List[dict] = []
    for img in reference_images or []:
        if not img:
            continue
        if isinstance(img, str):
            url = img.strip()
            if url.startswith("data:image"):
                refs.append({"type": "image_url", "image_url": {"url": url}})
        elif isinstance(img, dict):
            nested = ((img.get("image_url") or {}) if isinstance(img.get("image_url"), dict) else {})
            nested_url = str(nested.get("url") or img.get("url") or "").strip()
            if nested_url.startswith("data:image"):
                refs.append({"type": "image_url", "image_url": {"url": nested_url}})
    return refs[:16]


class OpenRouterService:
    TIMEOUT = 900
    MAX_RETRIES = 3
    RETRY_DELAY_SECONDS = 5

    def __init__(self, api_key: str):
        key = (api_key or "").strip()
        if not key:
            raise ValueError("OpenRouter API ключ не указан")
        if not key.startswith("sk-or"):
            raise ValueError("OpenRouter API ключ должен начинаться с sk-or")
        self.api_key = key

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        referer = (settings.OPENROUTER_HTTP_REFERER or "").strip()
        title = (settings.OPENROUTER_X_TITLE or "").strip()
        if referer:
            headers["HTTP-Referer"] = referer
        if title:
            headers["X-Title"] = title
        return headers

    def generate_image(
        self,
        prompt: str,
        negative_prompt: Optional[str] = None,
        resolution: str = "1K",
        aspect_ratio: str = "1:1",
        guidance_scale: float = 7.5,
        num_inference_steps: int = 50,
        seed: Optional[int] = None,
        reference_images: Optional[List] = None,
        model_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        _ = (negative_prompt, resolution, guidance_scale, num_inference_steps, seed)
        entry = get_model_entry(model_name)
        slug = openrouter_slug(model_name)
        if not slug:
            return {
                "success": False,
                "error": f"Модель '{model_name}' недоступна через OpenRouter",
            }

        payload: Dict[str, Any] = {
            "model": slug,
            "prompt": prompt,
            "aspect_ratio": _map_aspect_ratio(aspect_ratio),
            "n": 1,
        }
        refs = _build_input_references(reference_images)
        if refs:
            payload["input_references"] = refs

        logger.info(
            "[OPENROUTER] Генерация model=%s (%s), prompt_chars=%s",
            model_name,
            slug,
            len(prompt or ""),
        )

        last_error = "Неизвестная ошибка OpenRouter"
        for attempt in range(1, self.MAX_RETRIES + 1):
            try:
                response = requests.post(
                    OPENROUTER_IMAGES_URL,
                    headers=self._headers(),
                    json=payload,
                    timeout=self.TIMEOUT,
                )
                if response.status_code >= 400:
                    last_error = self._extract_error(response)
                    retryable = response.status_code in (408, 429, 500, 502, 503, 504)
                    logger.warning(
                        "[OPENROUTER] HTTP %s attempt=%s: %s",
                        response.status_code,
                        attempt,
                        last_error,
                    )
                    if retryable and attempt < self.MAX_RETRIES:
                        continue
                    return {"success": False, "error": last_error, "retryable": retryable}

                body = response.json()
                image_data = self._extract_image_bytes(body)
                if not image_data:
                    last_error = "OpenRouter не вернул изображение"
                    logger.warning("[OPENROUTER] Пустой ответ attempt=%s", attempt)
                    if attempt < self.MAX_RETRIES:
                        continue
                    return {"success": False, "error": last_error, "retryable": True}

                display = entry.get("display_name") if entry else model_name
                logger.info("[OPENROUTER] Успех model=%s (%s)", model_name, display)
                return {"success": True, "image_data": image_data, "image_url": None}
            except requests.RequestException as exc:
                last_error = f"OpenRouter: ошибка сети — {exc}"
                logger.warning("[OPENROUTER] RequestException attempt=%s: %s", attempt, exc)
                if attempt < self.MAX_RETRIES:
                    continue
                return {"success": False, "error": last_error, "retryable": True}

        return {"success": False, "error": last_error, "retryable": True}

    def _rewrite_model_ids(self, preferred: Optional[str] = None) -> List[str]:
        models: List[str] = []
        seen = set()
        pref = (preferred or "").strip()
        if pref and pref in GPT_CHAT_MODEL_CHOICES:
            models.append(pref)
            seen.add(pref)
        primary = (settings.OPENROUTER_PROMPT_REWRITE_MODEL or "openai/gpt-4o-mini").strip()
        fallbacks = (settings.OPENROUTER_PROMPT_REWRITE_MODEL_FALLBACKS or "").split(",")
        for mid in [primary, *[f.strip() for f in fallbacks if f.strip()]]:
            if mid and mid not in seen:
                seen.add(mid)
                models.append(mid)
        return models or ["openai/gpt-4o-mini"]

    def _chat_rewrite(
        self,
        system: str,
        user: str,
        model: str,
        *,
        temperature: float = 0.4,
        max_tokens: int = 600,
    ) -> Dict[str, Any]:
        try:
            temp = float(temperature)
        except (TypeError, ValueError):
            temp = 0.4
        temp = max(0.0, min(1.5, temp))
        try:
            tokens = int(max_tokens)
        except (TypeError, ValueError):
            tokens = 600
        tokens = max(64, min(2000, tokens))
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": tokens,
            "temperature": temp,
        }
        try:
            response = requests.post(
                OPENROUTER_CHAT_URL,
                headers=self._headers(),
                json=payload,
                timeout=60,
            )
            if response.status_code >= 400:
                return {"success": False, "error": self._extract_error(response), "model": model}

            body = response.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            if not isinstance(choices, list) or not choices:
                return {"success": False, "error": "OpenRouter не вернул переформулированный промпт", "model": model}

            message = choices[0].get("message") if isinstance(choices[0], dict) else None
            rewritten = (message or {}).get("content") if isinstance(message, dict) else None
            rewritten = str(rewritten or "").strip().strip('"').strip("'")
            if not rewritten:
                return {"success": False, "error": "OpenRouter вернул пустой промпт", "model": model}

            cost = extract_openrouter_chat_cost_usd(body if isinstance(body, dict) else None, model)
            out = {"success": True, "prompt": rewritten, "model": model}
            if cost is not None:
                out["cost_usd"] = cost
            return out
        except requests.RequestException as exc:
            return {"success": False, "error": f"OpenRouter: ошибка сети — {exc}", "model": model}

    @staticmethod
    def _ref_context_line(reference_count: int = 0) -> str:
        n = max(int(reference_count or 0), 0)
        if n <= 0:
            return "Референс-изображения к запросу не прикреплены."
        return (
            f"К запросу прикреплено референсов: {n} (модель генерации их видит сама). "
            "Если в тексте УЖЕ есть номера/роли рефов — сохрани их. "
            "Если номеров нет — НЕ выдумывай «реф 1/2/3» и не назначай роли сам."
        )

    def rewrite_prompt_after_block(
        self,
        prompt: str,
        block_reason: str,
        *,
        attempt: int = 1,
        original_prompt: Optional[str] = None,
        system_prompt: Optional[str] = None,
        reference_count: int = 0,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """GPT-переписывание после отказа фильтра; пробует несколько chat-моделей.

        attempt=1 — минимальная замена триггеров; attempt>=2 — сильнее смягчить
        (предыдущая версия всё ещё не прошла фильтр).
        """
        text = (prompt or "").strip()
        reason = (block_reason or "").strip()
        if not text:
            return {"success": False, "error": "Пустой промпт"}

        system = resolve_system_prompt(system_prompt, PROMPT_REWRITE_AFTER_BLOCK_SYSTEM)
        n = max(int(attempt or 1), 1)
        orig = (original_prompt or "").strip()
        if n <= 1:
            extra = (
                "Попытка #1 — МИНИМАЛЬНАЯ правка: замени только рискованные слова. "
                "Имя знаменитости → детальный lookalike (волосы/глаза/лицо/фирменные черты), "
                "НЕ «актриса/девушка». NSFW смягчи намёком, но внешность той же персоны сохрани. "
                "Остальной текст и рефы не трогай."
            )
        else:
            extra = (
                f"Это попытка #{n}: предыдущая мягкая версия ВСЁ ЕЩЁ отклонена фильтром. "
                "Смягчи сильнее триггерные места (NSFW/имена/бренды), но по-прежнему сохрани "
                "объекты, роли рефов и композицию. Не выдумывай новую локацию вместо исходной."
            )
            if orig and orig != text:
                extra = f"Исходный замысел пользователя:\n{orig}\n\n{extra}"

        user_message = (
            f"{self._ref_context_line(reference_count)}\n\n"
            f"Отклонённый промпт:\n{text}\n\n"
            f"Причина отказа провайдера:\n{reason or 'content policy'}\n\n"
            f"{extra} Один image prompt, без пояснений."
        )
        temp = clamp_temperature(temperature, DEFAULT_REWRITE_TEMPERATURE)
        tokens = clamp_max_tokens(max_tokens, DEFAULT_REWRITE_MAX_TOKENS)
        last_error = "Не удалось переписать промпт"
        for mid in self._rewrite_model_ids(model):
            result = self._chat_rewrite(
                system, user_message, mid, temperature=temp, max_tokens=tokens
            )
            if result.get("success") and result.get("prompt"):
                logger.info(
                    "[OPENROUTER] policy rewrite attempt=%s model=%s | in_chars=%s out_chars=%s",
                    n,
                    mid,
                    len(text),
                    len(str(result.get("prompt") or "")),
                )
                return {**result, "original": text, "block_reason": reason, "attempt": n}
            last_error = result.get("error") or last_error
            logger.warning("[OPENROUTER] policy rewrite failed model=%s: %s", mid, last_error)

        return {"success": False, "error": last_error}

    def enhance_prompt(
        self,
        prompt: str,
        *,
        system_prompt: Optional[str] = None,
        reference_count: int = 0,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Слегка проясняет черновик; с рефами — не раздувать и не перебивать refs."""
        text = (prompt or "").strip()
        if not text:
            return {"success": False, "error": "Пустой промпт"}

        system = resolve_system_prompt(system_prompt, PROMPT_ENHANCE_SYSTEM)
        refs = max(int(reference_count or 0), 0)
        if refs > 0:
            task = (
                "Минимально проясни текст. Не придумывай номера рефов, если их нет в черновике. "
                "Недосказанности («какого тона») оставь как есть — не решай за пользователя. "
                "Не добавляй свет/стиль/атмосферу. Длина ≈ черновик (±25%)."
            )
        else:
            task = (
                "Если черновик короткий — можно чуть уточнить объекты и композицию, "
                "но без длинного essay и без выдуманных деталей, которых не было в тексте."
            )
        user_message = (
            f"{self._ref_context_line(refs)}\n\n"
            f"Черновик промпта пользователя:\n{text}\n\n"
            f"{task}"
        )
        temp = clamp_temperature(temperature, DEFAULT_ENHANCE_TEMPERATURE)
        tokens = clamp_max_tokens(max_tokens, DEFAULT_ENHANCE_MAX_TOKENS)
        last_error = "Не удалось улучшить промпт"
        for mid in self._rewrite_model_ids(model):
            result = self._chat_rewrite(
                system, user_message, mid, temperature=temp, max_tokens=tokens
            )
            if result.get("success") and result.get("prompt"):
                logger.info(
                    "[OPENROUTER] enhance model=%s refs=%s | original_chars=%s enhanced_chars=%s",
                    mid,
                    refs,
                    len(text),
                    len(str(result.get("prompt") or "")),
                )
                return {**result, "original": text}
            last_error = result.get("error") or last_error
            logger.warning("[OPENROUTER] enhance failed model=%s: %s", mid, last_error)

        return {"success": False, "error": last_error}

    def rewrite_prompt(
        self,
        prompt: str,
        *,
        system_prompt: Optional[str] = None,
        reference_count: int = 0,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Alias: upfront enhance (совместимость)."""
        return self.enhance_prompt(
            prompt,
            system_prompt=system_prompt,
            reference_count=reference_count,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )

    @staticmethod
    def _extract_error(response: requests.Response) -> str:
        try:
            body = response.json()
        except Exception:
            text = (response.text or "").strip()
            return text or f"OpenRouter HTTP {response.status_code}"

        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                msg = err.get("message") or err.get("code")
                if msg:
                    return f"OpenRouter: {msg}"
            if isinstance(err, str) and err.strip():
                return f"OpenRouter: {err.strip()}"
            if body.get("success") is False and isinstance(body.get("error"), str):
                return f"OpenRouter: {body['error'].strip()}"
            detail = body.get("detail") or body.get("message")
            if detail:
                return f"OpenRouter: {detail}"
        return f"OpenRouter HTTP {response.status_code}"

    @staticmethod
    def _extract_image_bytes(body: Any) -> Optional[bytes]:
        if not isinstance(body, dict):
            return None
        data = body.get("data")
        if not isinstance(data, list) or not data:
            return None
        first = data[0]
        if not isinstance(first, dict):
            return None
        b64 = first.get("b64_json")
        if not b64:
            return None
        try:
            return base64.b64decode(b64)
        except Exception:
            return None
