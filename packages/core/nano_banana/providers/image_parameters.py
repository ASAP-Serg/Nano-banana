"""Generation controls exposed by the upstream image endpoints used by this app."""
from nano_banana.providers.models import get_model_entry

STANDARD = ("1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9")
WIDE = ("4:1", "1:4", "8:1", "1:8")
GPT_ASPECTS = (*STANDARD, "2:1", "1:2", "3:1", "1:3", "auto")
RESOLUTIONS = ("1K", "2K", "4K")
GPT_OPTIONS = {
    "quality": ("auto", "low", "medium", "high"),
    "output_format": ("png", "jpeg", "webp"),
    "background": ("auto", "opaque"),
}
REPLICATE_OPTIONS = {"output_format": ("jpg", "png")}
# Keep historical model IDs readable even after their serving endpoint disappears.
UNAVAILABLE = {
    "gpt-image-1-mini", "gpt-5-image", "gpt-5-image-mini",
    "imagen-4", "imagen-4-fast", "imagen-4-ultra",
}


def image_parameters(model: str) -> dict:
    entry = get_model_entry(model) or {}
    provider = entry.get("group")
    aspects = STANDARD
    resolutions = ()
    options = {}
    references = True
    if provider == "bananalab":
        aspects = (*STANDARD, "auto") if model == "nano-banana" else (*STANDARD, *WIDE, "auto")
        resolutions = ("1K",) if model in {"nano-banana", "nano-banana-2-lite"} else RESOLUTIONS
    elif provider == "openrouter":
        aspects = GPT_ASPECTS
        profile = entry["openrouter_profile"]
        if profile == "5.4":
            aspects = (*STANDARD, "auto")
        options = dict(GPT_OPTIONS)
        if profile in {"2.5", "2.6"}:
            options["quality"] = (*options["quality"], "xhigh", "max")
            options["background"] = ("auto", "opaque", "transparent")
        if profile == "2.6":
            options["output_format"] = (*options["output_format"], "gif")
            options["complexity"] = ("high", "medium", "low")
    elif provider == "replicate":
        options = REPLICATE_OPTIONS
        if model.startswith("imagen-4"):
            aspects = ("1:1", "16:9", "9:16", "4:3", "3:4")
            references = False
        elif model in {"nano-banana-2-r8", "nano-banana-pro-r8"}:
            resolutions = RESOLUTIONS
            if model == "nano-banana-2-r8":
                aspects = (*STANDARD, *WIDE)
    return {
        "resolutions": resolutions, "aspects": aspects, "options": options,
        "compression_formats": ("jpeg", "webp") if provider == "openrouter" else (),
        "references": references, "serving": bool(entry) and model not in UNAVAILABLE,
    }


def validate_image_parameters(model, resolution, aspect, options, mode):
    params = image_parameters(model)
    if not params["serving"]:
        raise ValueError("Эта модель сейчас недоступна у провайдера")
    if mode != "text-to-image" and not params["references"]:
        raise ValueError("Эта модель поддерживает только генерацию по тексту")
    if aspect not in params["aspects"]:
        raise ValueError(f"Модель {model} не поддерживает кадр {aspect}")
    supported = params["resolutions"]
    if supported and resolution not in supported:
        raise ValueError(f"Для {model} доступны разрешения: {', '.join(supported)}")
    if not supported and resolution not in (None, "auto"):
        raise ValueError("У модели нет выбора разрешения. Обновите форму генерации.")
    validate_image_options(model, params, options)


def validate_image_options(model, params, options):
    output_format = options.get("output_format", "png")
    if options.get("background") == "transparent" and output_format not in {"png", "webp"}:
        raise ValueError("Для прозрачного фона выберите PNG или WebP")
    for name, value in options.items():
        if name == "output_compression":
            if output_format not in params["compression_formats"]:
                raise ValueError("Сжатие доступно для JPEG и WebP этой модели")
            if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 3 or int(value) > 100:
                raise ValueError("Укажите сжатие от 0 до 100")
            continue
        if value not in params["options"].get(name, ()):
            raise ValueError(f"Модель {model} не поддерживает выбранный параметр {name}")
