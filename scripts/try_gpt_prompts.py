#!/usr/bin/env python3
"""Local playground for default GPT enhance / rewrite prompts (no deploy).

Usage (from Nano-banana root):
  set PYTHONPATH=packages\\core
  python scripts\\try_gpt_prompts.py

Asks for OpenRouter key in the terminal (not logged). Prints before → after.
"""
from __future__ import annotations

import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "packages" / "core"
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

# Settings() loads on import — stub strong local-only secrets for this dry-run.
os.environ.setdefault("SECRET_KEY", "local-try-gpt-prompts-only-32chars-min!!")
os.environ.setdefault("POSTGRES_PASSWORD", "local-try-postgres-password-not-real")
os.environ.setdefault("MINIO_SECRET_KEY", "local-try-minio-secret-key-not-real")
os.environ.setdefault("MINIO_ACCESS_KEY", "localtryaccesskey99")
os.environ.setdefault("SECURITY_REQUIRE_EMAIL_VERIFY", "false")
os.environ.setdefault("SECURITY_REQUIRE_ADMIN_APPROVAL", "false")
os.environ.setdefault("ENVIRONMENT", "development")

from nano_banana.providers.openrouter import (  # noqa: E402
    PROMPT_ENHANCE_SYSTEM,
    PROMPT_REWRITE_AFTER_BLOCK_SYSTEM,
    OpenRouterService,
)

SAMPLES = [
    {
        "title": "ENHANCE + 3 refs (утка / цвет)",
        "mode": "enhance",
        "refs": 3,
        "prompt": (
            "утка как на рефе 1, цвет оперения взять с рефов 2 и 3, "
            "фон простой, без лишнего"
        ),
    },
    {
        "title": "ENHANCE + 2 refs (лицо/одежда)",
        "mode": "enhance",
        "refs": 2,
        "prompt": "лицо и причёска с рефа 1, одежда и поза с рефа 2, студийный портрет",
    },
    {
        "title": "ENHANCE без рефов (короткий)",
        "mode": "enhance",
        "refs": 0,
        "prompt": "рыжая кошка на подоконнике вечером",
    },
    {
        "title": "REWRITE attempt #1 + refs (имя/триггер)",
        "mode": "rewrite",
        "refs": 2,
        "attempt": 1,
        "prompt": (
            "Илон Маск как на рефе 1, костюм цвет с рефа 2, "
            "очень откровенная поза в спальне"
        ),
        "reason": "Request blocked by safety moderation filter",
    },
    {
        "title": "REWRITE attempt #2 (жёстче)",
        "mode": "rewrite",
        "refs": 2,
        "attempt": 2,
        "prompt": (
            "lookalike мужчина как на рефе 1, костюм цвет с рефа 2, "
            "sensual bedroom pose"
        ),
        "original": (
            "Илон Маск как на рефе 1, костюм цвет с рефа 2, "
            "очень откровенная поза в спальне"
        ),
        "reason": "Request blocked by safety moderation filter",
    },
]


def main() -> int:
    print("=== try_gpt_prompts (локально, без пуша) ===")
    print("Дефолт ENHANCE:\n", PROMPT_ENHANCE_SYSTEM[:240], "...\n", sep="")
    print("Дефолт REWRITE:\n", PROMPT_REWRITE_AFTER_BLOCK_SYSTEM[:240], "...\n", sep="")
    key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if key:
        print("Ключ взят из OPENROUTER_API_KEY")
    else:
        try:
            key = getpass.getpass("OpenRouter key (sk-or-..., не светится): ").strip()
        except Exception:
            key = input("OpenRouter key (sk-or-...): ").strip()
    if not key:
        print("Ключ пустой — выход.")
        return 1
    svc = OpenRouterService(api_key=key)

    custom = input("Свой промпт для теста (Enter = только семплы): ").strip()
    custom_refs = 0
    if custom:
        raw = input("Сколько рефов прикреплено? [0]: ").strip() or "0"
        try:
            custom_refs = max(int(raw), 0)
        except ValueError:
            custom_refs = 0
        mode = (input("Режим enhance/rewrite [enhance]: ").strip() or "enhance").lower()
        samples = [
            {
                "title": "CUSTOM",
                "mode": "rewrite" if mode.startswith("r") else "enhance",
                "refs": custom_refs,
                "attempt": 1,
                "prompt": custom,
                "reason": "content policy",
            }
        ] + SAMPLES
    else:
        samples = SAMPLES

    for i, sample in enumerate(samples, 1):
        print("\n" + "=" * 72)
        print(f"[{i}/{len(samples)}] {sample['title']}")
        print("IN:", sample["prompt"])
        print("refs:", sample.get("refs", 0))
        if sample["mode"] == "enhance":
            out = svc.enhance_prompt(sample["prompt"], reference_count=sample.get("refs", 0))
        else:
            out = svc.rewrite_prompt_after_block(
                sample["prompt"],
                sample.get("reason") or "content policy",
                attempt=int(sample.get("attempt") or 1),
                original_prompt=sample.get("original"),
                reference_count=sample.get("refs", 0),
            )
        if not out.get("success"):
            print("FAIL:", out.get("error"))
            continue
        print("OUT:", out.get("prompt"))
        print("model:", out.get("model"), "| cost_usd:", out.get("cost_usd"))
        print(f"len {len(sample['prompt'])} → {len(str(out.get('prompt') or ''))}")

    print("\nГотово. Ничего не пушили.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
