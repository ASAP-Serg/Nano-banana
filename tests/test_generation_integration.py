"""Локальные проверки без реальных вызовов API."""
import unittest

from nano_banana.providers.prompt import enhance_prompt_for_image_generation
from nano_banana.providers.detect import infer_image_api_provider
from nano_banana.providers.errors import detail_from_response_body, find_image_in_json, humanize_api_error, is_content_policy_error, is_openrouter_security_policy, is_policy_block_error


class TestProvider(unittest.TestCase):
    def test_nb_prefix(self):
        self.assertEqual(infer_image_api_provider("nb_abc"), "bananalab")

    def test_bh_prefix(self):
        self.assertEqual(infer_image_api_provider("bh_abc"), "bananalab")
        self.assertEqual(infer_image_api_provider("BH_ABC"), "bananalab")

    def test_openrouter_prefix(self):
        self.assertEqual(infer_image_api_provider("sk-or-v1-abc"), "openrouter")

    def test_replicate_default(self):
        self.assertEqual(infer_image_api_provider("r8_xx"), "replicate")
        self.assertEqual(infer_image_api_provider(""), "replicate")


class TestImageModels(unittest.TestCase):
    def test_openrouter_quality_survives_queue_and_reaches_image_api(self):
        from unittest.mock import patch
        from nano_banana.providers.image_parameters import image_parameters, validate_image_parameters
        from nano_banana.providers.openrouter import OpenRouterService
        from nano_banana.schemas import ImageGenerationRequest
        from nano_banana_api.routers.images import _queue_payload

        model = "gpt-image-2"
        self.assertFalse(image_parameters(model)["resolutions"])
        for quality in ("auto", "low", "medium", "high"):
            options = {"quality": quality, "output_format": "png", "background": "auto"}
            request = ImageGenerationRequest(
                prompt="product photo", model_name=model, resolution="auto",
                aspect_ratio="4:3", image_options=options,
            )
            job = _queue_payload(request, [])
            validate_image_parameters(model, job["resolution"], job["aspect_ratio"], job["image_options"], "text-to-image")
            with patch("nano_banana.providers.openrouter.requests.post") as post:
                post.return_value.status_code = 200
                post.return_value.json.return_value = {"data": [{"b64_json": "YQ=="}]}
                result = OpenRouterService("sk-or-test").generate_image(
                    prompt=job["prompt"], model_name=model, aspect_ratio=job["aspect_ratio"],
                    resolution=job["resolution"], image_options=job["image_options"],
                )
                self.assertTrue(result["success"])
                self.assertEqual(post.call_args.kwargs["json"], {
                    "model": "openai/gpt-image-2", "prompt": "product photo", "n": 1,
                    "aspect_ratio": "4:3", **options,
                })
        with self.assertRaises(ValueError):
            validate_image_parameters(model, "4K", "4:3", {}, "text-to-image")

    def test_openrouter_model_profiles_reach_native_endpoint(self):
        from unittest.mock import patch
        from nano_banana.providers.image_parameters import image_parameters, validate_image_parameters
        from nano_banana.providers.models import MODEL_REGISTRY
        from nano_banana.providers.openrouter import OpenRouterService

        active = {mid for mid, entry in MODEL_REGISTRY.items()
                  if entry["group"] == "openrouter" and image_parameters(mid)["serving"]}
        cases = {
            "gpt-image-2.6-flare": ("max", "gif"), "gpt-image-2.6-sunburst": ("xhigh", "webp"),
            "gpt-image-2.5-flare": ("max", "png"), "gpt-image-2.5-sunburst": ("xhigh", "jpeg"),
            "gpt-image-2": ("high", "png"), "gpt-5.4-image-2": ("high", "jpeg"),
        }
        self.assertEqual(active, set(cases))
        for model, (quality, fmt) in cases.items():
            params = image_parameters(model)
            options = {"quality": quality, "output_format": fmt}
            expected = {"quality": quality, "output_format": fmt}
            if "complexity" in params["options"]:
                options["complexity"] = "medium"
                expected["provider"] = {"options": {"openai": {"complexity": "medium"}}}
            if fmt in params["compression_formats"]:
                options["output_compression"] = "0"
                expected["output_compression"] = 0
            with self.subTest(model=model), patch("nano_banana.providers.openrouter.requests.post") as post:
                post.return_value.status_code = 200
                post.return_value.json.return_value = {"data": [{"b64_json": "YQ=="}]}
                validate_image_parameters(model, "auto", "4:3", options, "text-to-image")
                result = OpenRouterService("sk-or-test").generate_image(
                    prompt="photo", aspect_ratio="4:3", model_name=model, image_options=options,
                )
                self.assertTrue(result["success"])
                self.assertEqual(post.call_args.kwargs["json"], {
                    "model": "openai/" + model, "aspect_ratio": "4:3", "prompt": "photo", "n": 1, **expected,
                })
        for model, aspect, opts in (
            ("gpt-image-2", "1:1", {"quality": "max"}),
            ("gpt-5.4-image-2", "1:3", {}),
            ("gpt-image-2.5-flare", "1:1", {"complexity": "high"}),
            ("gpt-image-2.6-flare", "1:1", {"output_format": "jpeg", "background": "transparent"}),
            ("gpt-image-2.6-flare", "1:1", {"output_format": "jpeg", "output_compression": "101"}),
        ):
            with self.subTest(model=model, options=opts), self.assertRaises(ValueError):
                validate_image_parameters(model, "auto", aspect, opts, "text-to-image")

    def test_webp_download_preserves_dimensions_and_alpha(self):
        from io import BytesIO
        from PIL import Image
        from nano_banana_api.routers.images import _webp_download

        original = BytesIO()
        Image.new("RGBA", (81, 23), (20, 40, 60, 127)).save(original, "PNG")
        encoded = _webp_download(original.getvalue())
        with Image.open(BytesIO(encoded)) as result:
            self.assertEqual((result.format, result.size), ("WEBP", (81, 23)))
            self.assertEqual(result.getpixel((1, 1))[3], 127)
        self.assertEqual(_webp_download(encoded), encoded)

    def test_replicate_only_sends_native_controls(self):
        from unittest.mock import Mock
        from nano_banana.providers.replicate import ReplicateService
        from nano_banana.providers.image_parameters import validate_image_parameters

        service = ReplicateService.__new__(ReplicateService)
        service.client = Mock()
        service.client.run.return_value = "https://replicate.delivery/test.jpg"
        for model, resolution in [("nano-banana-pro-r8", "4K"), ("nano-banana-r8", "auto")]:
            opts = {"output_format": "png"}
            validate_image_parameters(model, resolution, "4:3", opts, "text-to-image")
            service.generate_image(prompt="product", model_name=model, resolution=resolution,
                                   aspect_ratio="4:3", image_options=opts, seed=3)
            payload = service.client.run.call_args.kwargs["input"]
            expected = {"prompt", "aspect_ratio", "output_format"}
            if resolution == "4K":
                expected.add("resolution")
                self.assertEqual(payload["resolution"], "4K")
            self.assertEqual(set(payload), expected)
            self.assertEqual(payload["output_format"], "png")
        with self.assertRaises(ValueError):
            validate_image_parameters("nano-banana-pro-r8", "4K", "4:3", {"quality": "high"}, "text-to-image")


    def test_gpt_model_requires_openrouter(self):
        from nano_banana.providers.models import get_provider_for_model, select_api_key_for_model

        keys = {"replicate": "r8_x", "bananalab": "nb_x", "openrouter": ""}
        self.assertIsNone(get_provider_for_model("gpt-5-image", keys))

        keys["openrouter"] = "sk-or-v1-test"
        self.assertEqual(get_provider_for_model("gpt-5-image", keys), "openrouter")
        self.assertEqual(
            select_api_key_for_model("gpt-5-image", keys, None),
            "sk-or-v1-test",
        )

    def test_nano_models_use_single_provider(self):
        from nano_banana.providers.models import get_provider_for_model

        keys = {"replicate": "r8_x", "bananalab": "nb_x", "openrouter": "sk-or_x"}
        self.assertEqual(get_provider_for_model("nano-banana-pro", keys), "bananalab")
        self.assertEqual(get_provider_for_model("nano-banana-pro-r8", keys), "replicate")
        self.assertIsNone(get_provider_for_model("nano-banana-pro", {"replicate": "r8_x", "bananalab": "", "openrouter": ""}))
        self.assertIsNone(get_provider_for_model("nano-banana-pro-r8", {"replicate": "", "bananalab": "nb_x", "openrouter": ""}))

    def test_only_moonez_models_when_only_bh_key(self):
        from nano_banana.providers.models import MODEL_REGISTRY, models_available_with_keys

        keys = {"replicate": "", "bananalab": "bh_x", "openrouter": ""}
        unlocked = list(models_available_with_keys(keys))
        self.assertEqual(
            unlocked,
            [
                "nano-banana-2.1",
                "nano-banana-2",
                "nano-banana-2-lite",
                "nano-banana",
                "nano-banana-pro",
            ],
        )
        self.assertGreater(len(MODEL_REGISTRY), len(unlocked))


class TestPromptSanitize(unittest.TestCase):
    def test_batman_ru(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        result = sanitize_prompt("Фото бетмена", mode="full")
        self.assertTrue(result["changed"])
        self.assertNotIn("бетмен", result["prompt"].lower())
        self.assertIn("плащ", result["prompt"].lower())

    def test_messi_ronaldo_ru(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        result = sanitize_prompt("Леонель Месси пинает под зад Роналду", mode="full")
        self.assertTrue(result["changed"])
        self.assertNotIn("месси", result["prompt"].lower())
        self.assertNotIn("роналду", result["prompt"].lower())
        self.assertNotIn("под зад", result["prompt"].lower())

    def test_plain_prompt_unchanged(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        text = "закат над морем, масло"
        result = sanitize_prompt(text, mode="soft")
        self.assertFalse(result["changed"])
        self.assertEqual(result["prompt"], text)

    def test_taylor_lookalike_not_generic_actress(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        result = sanitize_prompt("голую тейлор свифт", mode="celebrities")
        self.assertTrue(result["changed"])
        low = result["prompt"].lower()
        self.assertNotIn("тейлор", low)
        self.assertNotIn("свифт", low)
        self.assertNotIn("актрис", low)
        self.assertIn("волнист", low)
        self.assertIn("голубыми", low)
        # celebrities mode must NOT strip NSFW wording
        self.assertIn("голую", low)

    def test_soft_mode_softens_hard_nsfw_keeps_lookalike(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        raw = (
            "photorealistic nude photo of Taylor Swift fully naked in bedroom, "
            "explicit genitals visible, pornographic detail"
        )
        result = sanitize_prompt(raw, mode="soft")
        self.assertTrue(result["changed"])
        low = result["prompt"].lower()
        self.assertNotIn("taylor", low)
        self.assertNotIn("swift", low)
        self.assertNotIn("actress", low)
        self.assertIn("blonde", low)
        self.assertIn("implied", low)
        self.assertNotIn("pornographic", low)
        self.assertNotIn("clothed", low)
        self.assertNotIn("в одежде", low)

    def test_nsfw_only_keeps_celebrity_name(self):
        from nano_banana.providers.sanitize import sanitize_prompt

        raw = (
            "photorealistic nude photo of Taylor Swift fully naked in bedroom, "
            "explicit genitals visible, pornographic detail"
        )
        result = sanitize_prompt(raw, mode="nsfw_only")
        self.assertTrue(result["changed"])
        low = result["prompt"].lower()
        self.assertIn("taylor swift", low)
        self.assertIn("implied", low)
        self.assertNotIn("pornographic", low)
        self.assertNotIn("fully naked", low)
        self.assertNotIn("actress", low)


class TestGptSystemPromptSafety(unittest.TestCase):
    def test_sanitize_strips_controls_and_empty(self):
        from nano_banana.providers.gpt_prompt_safety import sanitize_gpt_system_prompt

        self.assertIsNone(sanitize_gpt_system_prompt("   "))
        self.assertIsNone(sanitize_gpt_system_prompt(None))
        cleaned = sanitize_gpt_system_prompt("Обычный system prompt для улучшения\x00\x01 текста")
        self.assertNotIn("\x00", cleaned)
        self.assertIn("улучшения", cleaned)

    def test_sanitize_rejects_too_short(self):
        from nano_banana.providers.gpt_prompt_safety import sanitize_gpt_system_prompt

        with self.assertRaises(ValueError):
            sanitize_gpt_system_prompt("коротко")

    def test_resolve_appends_guard_only_for_custom(self):
        from nano_banana.providers.gpt_prompt_safety import CUSTOM_SYSTEM_GUARD, resolve_system_prompt

        default = "DEFAULT SYSTEM"
        self.assertEqual(resolve_system_prompt(None, default), default)
        self.assertEqual(resolve_system_prompt("  ", default), default)
        custom = resolve_system_prompt("Мой кастомный system prompt длинный", default)
        self.assertTrue(custom.startswith("Мой кастомный"))
        self.assertIn(CUSTOM_SYSTEM_GUARD.strip(), custom)
        self.assertNotIn(CUSTOM_SYSTEM_GUARD, default)


class TestPrompt(unittest.TestCase):
    def test_text_to_image_prefix(self):
        p = enhance_prompt_for_image_generation("red apple", None, 0)
        self.assertIn("Generate an image", p)

    def test_ref_single(self):
        p = enhance_prompt_for_image_generation("add hat", ["x"], 1)
        self.assertIn("STRICT INSTRUCTIONS", p)


class TestSecurityHelpers(unittest.TestCase):
    def test_generate_storage_object_name(self):
        from nano_banana.security import generate_storage_object_name

        name = generate_storage_object_name("results", "jpg")
        self.assertTrue(name.startswith("images/results/"))
        self.assertTrue(name.endswith(".jpg"))
        self.assertEqual(len(name.split("/")[-1].split(".")[0]), 32)

    def test_allowed_reference_url(self):
        from nano_banana.config import Settings
        from nano_banana.security import is_allowed_reference_url

        s = Settings(
            SECRET_KEY="x" * 64,
            POSTGRES_PASSWORD="test-strong-postgres-password",
            MINIO_ACCESS_KEY="testminioaccess12",
            MINIO_SECRET_KEY="test-strong-minio-secret-key",
            MINIO_PUBLIC_URL="https://storage.example.com",
            MINIO_BUCKET="nano-banana-images",
            API_URL="https://app.example.com",
            DATA_ENCRYPTION_KEY="y" * 64,
            REDIS_PASSWORD="test-redis-password-not-weak-xx",
        )
        ok = "https://storage.example.com/nano-banana-images/images/references/abc.jpg"
        legacy = "https://storage.example.com/nano-banana-images/images/references/ref_20260101_120000_abcd.jpg"
        bad = "https://evil.com/nano-banana-images/images/references/abc.jpg"
        self.assertTrue(is_allowed_reference_url(ok, s))
        self.assertTrue(is_allowed_reference_url(legacy, s))
        self.assertFalse(is_allowed_reference_url(bad, s))

    def test_localhost_reference_alias(self):
        from nano_banana.config import Settings
        from nano_banana.security import is_allowed_reference_url

        s = Settings(
            SECRET_KEY="x" * 64,
            POSTGRES_PASSWORD="test-strong-postgres-password",
            MINIO_ACCESS_KEY="testminioaccess12",
            MINIO_SECRET_KEY="test-strong-minio-secret-key",
            MINIO_PUBLIC_URL="http://localhost:9000",
            MINIO_BUCKET="nano-banana-images",
        )
        url = "http://127.0.0.1:9000/nano-banana-images/images/results/deadbeef.jpg"
        self.assertTrue(is_allowed_reference_url(url, s))

    def test_ssrf_blocks_private_and_evil(self):
        from nano_banana.config import Settings
        from nano_banana.security import is_safe_outbound_image_url

        s = Settings(
            SECRET_KEY="x" * 64,
            POSTGRES_PASSWORD="test-strong-postgres-password",
            MINIO_ACCESS_KEY="testminioaccess12",
            MINIO_SECRET_KEY="test-strong-minio-secret-key",
            MINIO_PUBLIC_URL="https://storage.example.com",
            MINIO_BUCKET="nano-banana-images",
        )
        self.assertFalse(is_safe_outbound_image_url("http://169.254.169.254/latest/meta-data/", s))
        self.assertFalse(is_safe_outbound_image_url("https://evil.example/x.jpg", s))
        self.assertTrue(
            is_safe_outbound_image_url(
                "https://storage.example.com/nano-banana-images/images/results/a.jpg", s
            )
        )


class TestResultStorage(unittest.TestCase):
    def test_png_is_stored_and_served_as_png_even_with_legacy_jpeg_metadata(self):
        from io import BytesIO
        from unittest.mock import Mock

        from PIL import Image
        from nano_banana.storage.results import persist_generation_result
        from nano_banana_api.routers.images import _media_bytes_response

        image = BytesIO()
        Image.new("RGBA", (32, 32)).save(image, format="PNG", compress_level=0)
        data = image.getvalue()
        storage = Mock()
        persist_generation_result(storage, {"image_data": data})
        payload, name, mime = storage.upload_image.call_args.args
        self.assertEqual(payload, data)
        self.assertTrue(name.endswith(".png"))
        self.assertEqual(mime, "image/png")

        response = _media_bytes_response(data, "image/jpeg", download=True)
        self.assertEqual(response.body, data)
        self.assertEqual(response.headers["Content-Type"], "image/png")
        self.assertEqual(response.headers["Content-Disposition"], 'attachment; filename="nano-banana.png"')

    def test_persist_prefers_image_data(self):
        from unittest.mock import MagicMock
        from nano_banana.storage.results import persist_generation_result

        minio = MagicMock()
        minio.upload_image.return_value = {
            "url": "http://localhost:9000/bucket/images/results/abc.jpg",
            "path": "images/results/abc.jpg",
        }
        out = persist_generation_result(minio, {"image_data": b"x" * 600, "image_url": "https://evil.com/x.jpg"})
        self.assertIsNotNone(out)
        minio.upload_image.assert_called_once()


class TestBanalabJobUrl(unittest.TestCase):
    def test_absolute_status_url_from_path(self):
        from nano_banana.providers.errors import absolute_job_status_url

        u = absolute_job_status_url(
            "https://api.bananalab.pw",
            {"status_url": "/v1/jobs/923f3213-cda5-4e13-8e47-2ea73383aefb", "status": "queued"},
        )
        self.assertEqual(u, "https://api.bananalab.pw/v1/jobs/923f3213-cda5-4e13-8e47-2ea73383aefb")

    def test_bananahub_status_url_with_api_prefix(self):
        from nano_banana.providers.errors import absolute_job_status_url

        u = absolute_job_status_url(
            "https://api.moonez.ai/api",
            {
                "status_url": "/api/v1/jobs/019eb30e-1769-70ff-b648-e207a06b58d0",
                "status": "queued",
            },
        )
        self.assertEqual(
            u,
            "https://api.moonez.ai/api/v1/jobs/019eb30e-1769-70ff-b648-e207a06b58d0",
        )

    def test_bananahub_legacy_io_host_still_supported(self):
        from nano_banana.providers.errors import absolute_job_status_url

        u = absolute_job_status_url(
            "https://bananahub.app/api",
            {
                "status_url": "/api/v1/jobs/019eb30e-1769-70ff-b648-e207a06b58d0",
                "status": "queued",
            },
        )
        # Absolute status_url on legacy host gets rewritten to Moonez
        self.assertEqual(
            u,
            "https://api.moonez.ai/api/v1/jobs/019eb30e-1769-70ff-b648-e207a06b58d0",
        )

    def test_absolute_status_url_from_job_id(self):
        from nano_banana.providers.errors import absolute_job_status_url

        u = absolute_job_status_url("https://api.example.com", {"job_id": "abc-123", "status": "queued"})
        self.assertEqual(u, "https://api.example.com/v1/jobs/abc-123")


class TestBananalabParse(unittest.TestCase):
    def test_detail_string(self):
        self.assertEqual(
            detail_from_response_body({"detail": "bad"}),
            "bad",
        )

    def test_find_url(self):
        b, u = find_image_in_json({"result": {"url": "https://example.com/a.png"}})
        self.assertIsNone(b)
        self.assertEqual(u, "https://example.com/a.png")

    def test_find_bananalab_job_done_shape(self):
        """Как в ответе GET /v1/jobs после завершения."""
        sample = {
            "job_id": "923f3213-cda5-4e13-8e47-2ea73383aefb",
            "status": "done",
            "result": {
                "image_url": "https://api.bananalab.pw/nanobanana-results/results/923f3213.png?x=1"
            },
            "error": None,
        }
        b, u = find_image_in_json(sample)
        self.assertIsNone(b)
        self.assertTrue(u.startswith("https://api.bananalab.pw/"))


class TestHumanizeApiError(unittest.TestCase):
    _CF_521_HTML = """<!DOCTYPE html>
<html><head><title>bananahub.io | 521: Web server is down</title></head>
<body><div class="cf-error-details"><h1>Web server is down</h1>
<p>Error code 521</p></div></body></html>"""

    def test_cloudflare_521_html(self):
        msg = humanize_api_error(self._CF_521_HTML, 521)
        self.assertIn("521", msg)
        self.assertNotIn("<!DOCTYPE", msg)
        self.assertNotIn("cf-error-details", msg)

    def test_json_detail_unchanged(self):
        msg = humanize_api_error({"detail": "Invalid API key"})
        self.assertEqual(msg, "Invalid API key")

    def test_moonez_html_403_title(self):
        msg = humanize_api_error("Ошибка провайдера: 403 Forbidden", provider="bananalab")
        self.assertIn("ключ", msg.lower())
        self.assertIn("moonez", msg.lower())

    def test_moonez_http_403(self):
        msg = humanize_api_error("Forbidden", 403, provider="bananalab")
        self.assertIn("403", msg)

    def test_moonez_html_page_403(self):
        html = "<html><head><title>403 Forbidden</title></head><body>cloudflare</body></html>"
        msg = humanize_api_error(html, 403, provider="bananalab")
        self.assertIn("moonez", msg.lower())
        self.assertNotIn("<html", msg.lower())

    def test_storage_nginx_403_not_moonez(self):
        html = (
            "<html><head><title>403 Forbidden</title></head>"
            "<body><center><h1>403 Forbidden</h1></center>"
            "<hr><center>nginx/1.24.0 (Ubuntu)</center></body></html>"
        )
        msg = humanize_api_error(html, 403, provider="bananalab")
        self.assertIn("хранилищ", msg.lower())
        self.assertNotIn("whitelist", msg.lower())

    def test_model_paused_humanized(self):
        msg = humanize_api_error({"detail": "Model is paused due to high load"})
        self.assertIn("на паузе", msg.lower())
        self.assertNotIn("перегружен", msg.lower())

    def test_project_paused_503_not_overloaded(self):
        msg = humanize_api_error({"detail": "Project is paused."}, 503)
        self.assertIn("на паузе", msg.lower())
        self.assertNotIn("перегружен", msg.lower())

    def test_content_policy_error_hint(self):
        raw = "Request blocked by safety moderation filter"
        self.assertTrue(is_content_policy_error(raw))
        msg = humanize_api_error(raw)
        self.assertIn("фильтр безопасности", msg.lower())
        self.assertIn("переформулируйте", msg.lower())

    def test_moonez_bare_content_policy_code(self):
        # Moonez often returns just "content_policy" — must trigger GPT rewrite path.
        self.assertTrue(is_content_policy_error("content_policy"))
        self.assertTrue(is_policy_block_error("content_policy"))
        self.assertTrue(is_policy_block_error("CONTENT_POLICY"))

    def test_openrouter_security_policy(self):
        raw = "OpenRouter: Access denied by security policy."
        self.assertTrue(is_openrouter_security_policy(raw))
        self.assertTrue(is_policy_block_error(raw))
        msg = humanize_api_error(raw, provider="openrouter")
        self.assertIn("openrouter", msg.lower())
        self.assertIn("ключ", msg.lower())
        humanized = humanize_api_error(raw, provider="openrouter")
        self.assertTrue(is_policy_block_error(humanized))

    def test_nested_detail_message(self):
        msg = humanize_api_error(
            {"detail": {"message": "Project is paused.", "field": None, "details": None}},
            503,
        )
        self.assertIn("на паузе", msg.lower())

    def test_is_bananalab_paused_message(self):
        from nano_banana.providers.errors import is_bananalab_paused_message

        self.assertTrue(is_bananalab_paused_message("Project is paused."))
        self.assertTrue(is_bananalab_paused_message("Проект Banana Lab на паузе."))
        self.assertFalse(is_bananalab_paused_message("rate limit exceeded"))

    def test_is_bananalab_unavailable_message(self):
        from nano_banana.providers.errors import (
            BANANALAB_PROVIDER_UNAVAILABLE_MESSAGE,
            is_bananalab_unavailable_message,
        )

        self.assertTrue(
            is_bananalab_unavailable_message(
                "HTTPSConnectionPool(host='bananahub.io', port=443): "
                "Failed to establish a new connection: [Errno 111] Connection refused"
            )
        )
        self.assertTrue(
            is_bananalab_unavailable_message(
                "Failed to resolve 'bananahub.io' ([Errno -2] Name or service not known)"
            )
        )
        self.assertFalse(is_bananalab_unavailable_message("Project is paused."))

        msg = humanize_api_error(
            "Failed to connect to bananahub.io port 443: Connection refused"
        )
        self.assertEqual(msg, BANANALAB_PROVIDER_UNAVAILABLE_MESSAGE)

    def test_is_bananalab_upstream_no_image_message(self):
        from nano_banana.providers.errors import (
            is_bananalab_upstream_no_image_message,
            humanize_api_error,
        )

        self.assertTrue(is_bananalab_upstream_no_image_message("Upstream returned no image"))
        self.assertTrue(
            is_bananalab_upstream_no_image_message("Исходный поток не вернул изображение.")
        )
        self.assertFalse(is_bananalab_upstream_no_image_message("Project is paused."))

        msg = humanize_api_error("Upstream returned no image")
        self.assertIn("повторяем автоматически", msg.lower())

    def test_upstream_rate_limit_is_humanized(self):
        from nano_banana.providers.errors import (
            BANANALAB_UPSTREAM_RATE_LIMIT_MESSAGE,
            humanize_api_error,
            is_bananalab_upstream_rate_limit_message,
        )

        self.assertTrue(
            is_bananalab_upstream_rate_limit_message(
                "Upstream is rate-limited; please retry later"
            )
        )
        self.assertEqual(
            humanize_api_error("Upstream is rate-limited; please retry later"),
            BANANALAB_UPSTREAM_RATE_LIMIT_MESSAGE,
        )

    def test_is_bananalab_empty_done_message(self):
        from nano_banana.providers.errors import is_bananalab_empty_done_message

        self.assertTrue(
            is_bananalab_empty_done_message(
                "Неожиданный формат ответа Moonez: нет URL и base64 изображения (пустой done)."
            )
        )
        self.assertFalse(is_bananalab_empty_done_message("Upstream returned no image"))

    def test_upstream_no_image_retry_delay(self):
        from nano_banana.providers.errors import upstream_no_image_retry_delay_seconds

        self.assertEqual(upstream_no_image_retry_delay_seconds(0, 3), 3.0)
        self.assertEqual(upstream_no_image_retry_delay_seconds(1, 3), 5.0)
        self.assertEqual(upstream_no_image_retry_delay_seconds(4, 3), 11.0)
        self.assertEqual(upstream_no_image_retry_delay_seconds(10, 3), 15.0)

    def test_http_status_without_body(self):
        msg = humanize_api_error("", 503)
        self.assertIn("503", msg)

    def test_long_plain_text_truncated(self):
        msg = humanize_api_error("x" * 1000)
        self.assertLessEqual(len(msg), 520)
        self.assertTrue(msg.endswith("…"))

    def test_is_bananalab_upstream_internal_error_message(self):
        from nano_banana.providers.errors import is_bananalab_upstream_internal_error_message

        self.assertTrue(
            is_bananalab_upstream_internal_error_message(
                "Generation failed: upstream provider internal error"
            )
        )
        self.assertFalse(is_bananalab_upstream_internal_error_message("Project is paused."))

    def test_user_generation_status_upstream_streak(self):
        from nano_banana.status.user import build_user_generation_status

        status = build_user_generation_status(
            [
                {"id": 2, "status": "failed", "error": "Generation failed: upstream provider internal error"},
                {"id": 1, "status": "failed", "error": "Generation failed: upstream provider internal error"},
                {"id": 0, "status": "completed", "error": None},
            ]
        )
        self.assertEqual(status["state"], "degraded")
        self.assertEqual(status["fail_streak"], 2)
        self.assertIn("Google upstream", status["message"])

    def test_user_generation_status_last_success_ok(self):
        from nano_banana.status.user import build_user_generation_status

        status = build_user_generation_status(
            [
                {"id": 3, "status": "completed", "error": None},
                {"id": 2, "status": "failed", "error": "Generation failed: upstream provider internal error"},
            ]
        )
        self.assertEqual(status["state"], "ok")

    def test_google_gemini_status_filters_active_incident(self):
        from datetime import datetime, timedelta, timezone

        from nano_banana.status import google as gcs

        begin = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        sample = [
            {
                "id": "1",
                "external_desc": "Vertex AI Gemini API customers experienced increased error rates.",
                "begin": begin,
                "end": None,
            },
            {
                "id": "2",
                "external_desc": "Cloud Storage bucket listing delays",
                "begin": begin,
                "end": None,
            },
        ]

        def fake_fetch():
            return sample

        gcs._cache["checked_at"] = None
        original = gcs._fetch_incidents
        gcs._fetch_incidents = fake_fetch
        try:
            status = gcs.get_google_gemini_status(force_refresh=True)
        finally:
            gcs._fetch_incidents = original

        self.assertTrue(status["fetch_ok"])
        self.assertTrue(status["has_active_incident"])
        self.assertEqual(len(status["active_incidents"]), 1)
        self.assertIn("Gemini", status["active_incidents"][0]["title"])


class TestMoonezOutage(unittest.TestCase):
    def test_one_upstream_error_marks_moonez_degraded_until_success(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from nano_banana.generation import runtime

        now = datetime.utcnow()
        state = {"upstream_error_count": "1", "last_upstream_error_at": now.isoformat()}
        with patch.object(runtime, "_state", return_value=state):
            self.assertTrue(runtime.is_upstream_degraded())
            state["last_success_at"] = (now + timedelta(seconds=1)).isoformat()
            self.assertFalse(runtime.is_upstream_degraded())

    def test_outage_block_expires_without_a_successful_generation(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch

        from nano_banana.generation import runtime
        from nano_banana.providers.errors import BANANALAB_PROVIDER_UNAVAILABLE_MESSAGE

        now = datetime.utcnow()
        state = {"last_unavailable_error": BANANALAB_PROVIDER_UNAVAILABLE_MESSAGE}
        with patch.object(runtime, "_state", return_value=state):
            state["last_unavailable_at"] = (now - timedelta(seconds=5)).isoformat()
            self.assertTrue(runtime.is_unavailable())
            state["last_unavailable_at"] = (now - timedelta(minutes=5)).isoformat()
            self.assertFalse(runtime.is_unavailable())


class TestPublicServiceStatus(unittest.TestCase):
    def test_fallback_still_returns_service_cards(self):
        from unittest.mock import patch

        from nano_banana.status.services import build_public_service_status

        with patch(
            "nano_banana.status.services._build_public_service_status",
            side_effect=RuntimeError("boom"),
        ):
            payload = build_public_service_status(user_id=1)

        self.assertEqual(payload["state"], "unknown")
        ids = [svc["id"] for svc in payload["services"]]
        self.assertEqual(ids, ["moonez", "google_gemini"])


class TestProviderTraceAndCost(unittest.TestCase):
    def test_extract_job_id_from_body_and_status_url(self):
        from nano_banana.providers.errors import extract_job_id, extract_provider_cost_usd, extract_provider_trace

        jid = "923f3213-cda5-4e13-8e47-2ea73383aefb"
        self.assertEqual(extract_job_id({"job_id": jid, "status": "done"}), jid)
        self.assertEqual(
            extract_job_id({"status_url": f"https://api.moonez.ai/api/v1/jobs/{jid}"}),
            jid,
        )
        trace = extract_provider_trace(
            {"__bananalab_job_failed__": True, "_raw": {"job_id": jid, "cost_usd": 0.0335}},
        )
        self.assertEqual(trace["provider_job_id"], jid)
        self.assertEqual(trace["provider_cost_usd"], 0.0335)
        self.assertEqual(extract_provider_cost_usd({"job_id": jid, "price": "0.06780"}), 0.0678)
        self.assertEqual(extract_provider_cost_usd({"reserved": "0,03350"}), 0.0335)

    def test_pro_cost_estimate(self):
        from nano_banana.generation.cost import estimate_cost_usd

        self.assertEqual(
            estimate_cost_usd(model_name="nano-banana-2", resolution="1K"),
            0.0335,
        )
        self.assertEqual(
            estimate_cost_usd(model_name="nano-banana-2.1", resolution="1K"),
            0.0084,
        )
        self.assertEqual(
            estimate_cost_usd(model_name="nano-banana-pro", resolution="1K", reference_count=2),
            0.0678,
        )
        self.assertEqual(
            estimate_cost_usd(model_name="nano-banana", resolution="1K", reference_count=2),
            0.10,
        )

    def test_moonez_unified_payload_maps_frontend_models(self):
        from nano_banana.providers.moonez import (
            build_generation_request,
            is_unknown_moonez_model_error,
            moonez_model_candidates,
            moonez_upstream_model,
        )

        self.assertEqual(moonez_upstream_model("nano-banana"), "gemini-2.5-flash-image")
        self.assertEqual(moonez_upstream_model("nano-banana-2"), "gemini-3.1-flash-image")
        self.assertEqual(moonez_upstream_model("nano-banana-2.1"), "gemini-nano-banana-2.1")
        self.assertEqual(moonez_upstream_model("nano-banana-pro"), "gemini-3-pro-image")
        self.assertEqual(
            moonez_model_candidates("nano-banana-2.1"),
            ["gemini-nano-banana-2.1"],
        )
        self.assertTrue(is_unknown_moonez_model_error("Unknown model", 422))
        self.assertFalse(is_unknown_moonez_model_error("rate limit", 429))

        url, payload = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana-pro",
            prompt="red panda",
            aspect_ratio="1:1",
            resolution="2K",
        )
        self.assertEqual(url, "https://api.moonez.ai/api/v1/generations")
        self.assertEqual(payload["model"], "gemini-3-pro-image")
        self.assertEqual(payload["resolution"], "2K")
        self.assertNotIn("input_images_urls", payload)

        _, banana = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana",
            prompt="x",
            aspect_ratio="1:1",
            resolution="4K",
        )
        self.assertEqual(banana["model"], "gemini-2.5-flash-image")
        self.assertEqual(banana["resolution"], "1K")

        _, wide = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana",
            prompt="x",
            aspect_ratio="1:8",
            resolution="1K",
        )
        self.assertEqual(wide["aspect_ratio"], "1:1")

        _, lite = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana-2-lite",
            prompt="x",
            aspect_ratio="16:9",
            resolution="4K",
        )
        self.assertEqual(lite["model"], "gemini-3.1-flash-lite-image")
        self.assertEqual(lite["resolution"], "1K")

        _, with_refs = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana-2",
            prompt="edit",
            aspect_ratio="auto",
            resolution="1K",
            input_images_urls=["https://example.com/a.png"],
        )
        self.assertEqual(with_refs["model"], "gemini-3.1-flash-image")
        self.assertEqual(with_refs["input_images_urls"], ["https://example.com/a.png"])

        _, v21 = build_generation_request(
            "https://api.moonez.ai/api",
            model_name="nano-banana-2.1",
            prompt="x",
            aspect_ratio="1:1",
            resolution="2K",
        )
        self.assertEqual(v21["model"], "gemini-nano-banana-2.1")
        self.assertEqual(v21["resolution"], "2K")


if __name__ == "__main__":
    unittest.main()
