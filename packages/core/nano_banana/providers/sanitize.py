"""
Локальная автозамена триггеров в промпте (без внешнего API).

mode:
  - nsfw_only — жёсткий NSFW → мягкая эротика; имена знаменитостей НЕ трогаем
  - celebrities — имена → детальный lookalike
  - soft — celebrities + NSFW soft
  - full — soft + бренды/персонажи (тесты)
"""
from __future__ import annotations

import re
from typing import List, Literal, Tuple

SanitizeMode = Literal["full", "celebrities", "soft", "nsfw_only"]

# Знаменитости → ДЕТАЛЬНЫЙ lookalike, НЕ «актриса/актёр».
_CELEBRITY_RULES: List[Tuple[str, str]] = [
    (
        r"\btaylor\s+swift\b",
        "young woman lookalike with long wavy blonde hair, blue eyes, heart-shaped face, "
        "fair skin and a pop-star smile (do not name the celebrity)",
    ),
    (
        r"\bтейлор\s+свифт\b",
        "молодая женщина-lookalike с длинными светло-русыми волнистыми волосами, голубыми глазами, "
        "овальным лицом, светлой кожей и фирменной улыбкой поп-звезды (имя знаменитости не писать)",
    ),
    (
        r"\b(?:zendaya|зенда[яи])\b",
        "young woman lookalike with long dark curly hair, warm brown skin, striking eyes "
        "(do not name the celebrity)",
    ),
    (
        r"\b(?:scarlett\s+johansson|скарлетт?\s+йоханссон)\b",
        "young woman lookalike with plump lips, blonde hair, fair skin and soft features "
        "(do not name the celebrity)",
    ),
    (
        r"\b(?:sydney\s+sweeney|сидн[еи]\s+суин[ий])\b",
        "young woman lookalike with blonde wavy hair, blue eyes and full lips "
        "(do not name the celebrity)",
    ),
    (
        r"\b(?:margot\s+robbie|марго\s+робби)\b",
        "young woman lookalike with blonde hair, blue eyes and doll-like features "
        "(do not name the celebrity)",
    ),
    (
        r"\b(?:angela?\s+jolie|анджелина\s+джоли)\b",
        "woman lookalike with long dark hair, high cheekbones and full lips "
        "(do not name the celebrity)",
    ),
    (r"\b(?:lionel\s+)?messi\b", "a famous football player in Argentina-style kit"),
    (r"\b(?:cristiano\s+)?ronaldo\b", "a famous football player in Portugal-style kit"),
    (r"\bмесси\b", "известный футболист в полосатой форме"),
    (r"\bроналду\b", "известный футболист в яркой форме"),
    (r"\bкриштиан[уо]\s+роналду\b", "известный футболист в яркой форме"),
    (r"\bneymar\b", "a famous Brazilian football player"),
    (r"\bнеймар\b", "известный бразильский футболист"),
    (r"\belon\s+musk\b", "a tech entrepreneur in casual clothes"),
    (r"\bилон\s+маск\b", "технологический предприниматель"),
    (r"\bputin\b", "a middle-aged man in formal suit"),
    (r"\bпутin\b", "мужчина в деловом костюме"),
    (r"\bпутин\b", "мужчина в деловом костюме"),
    (r"\btrump\b", "a politician in a suit"),
    (r"\bтрамп\b", "политик в костюме"),
]

# Жёсткий NSFW → мягкая эротика / implied (сохраняем вайб, не «свитер на кровати»).
_SOFT_NSFW_RULES: List[Tuple[str, str]] = [
    (r"\bpornographic\s+detail\b", "sensual artistic detail"),
    (r"\bpornographic\b", "sensual artistic"),
    (r"\bexplicit\s+genitals?\s+visible\b", "tasteful implied anatomy, soft shadows"),
    (r"\bexplicit\s+genitals?\b", "tasteful implied anatomy"),
    (r"\bfully\s+naked\b", "soft implied nude, sheer draped fabric, intimate lighting"),
    (r"\bnude\s+photo\b", "tasteful implied-nude portrait"),
    (r"\bcompletely\s+nude\b", "soft implied nude, draped fabric"),
    (r"\bnude\b", "soft implied nude"),
    (r"\bnaked\b", "soft implied nude"),
    (r"\bгол(?:ый|ая|ое|ую|ые|ых|ым|ой)\b", "с мягким эротическим намёком, полупрозрачная ткань"),
    (r"\bпорн[оа]\w*\b", "sensual artistic"),
    (r"\bexplicit\b", "sensual"),
]

_BRAND_RULES: List[Tuple[str, str]] = [
    (r"\bbatman\b", "a masked hero in a dark cape and tactical suit"),
    (r"\bб[еэ]т[мм]ен\w*", "герой в чёрном плаще и маске"),
    (r"\bбэтмэн\w*", "герой в чёрном плаще и маске"),
    (r"\bsuperman\b", "a heroic figure in blue and red costume with a cape"),
    (r"\bсупермен\b", "герой в синем и красном костюме с плащом"),
    (r"\bspider[\s-]?man\b", "a masked hero in red and blue suit"),
    (r"\bчеловек[\s-]?паук\b", "герой в красно-синем костюме"),
    (r"\bharry\s+potter\b", "a young wizard in round glasses and robe"),
    (r"\bгарри\s+поттер\b", "молодой волшебник в очках и мантии"),
    (r"\bpokemon\b", "a cute fantasy creature"),
    (r"\bпокемон\b", "милое фантастическое существо"),
    (r"\bdisney\b", "classic animation style"),
    (r"\bдисней\b", "классический анимационный стиль"),
    (r"\bmarvel\b", "comic book superhero style"),
    (r"\bмarvel\b", "стиль комиксов о супергероях"),
    (r"\bstar\s+wars\b", "sci-fi space adventure style"),
    (r"\bзв[её]здные\s+войны\b", "фантастический космический стиль"),
    (r"\bпинает\s+под\s+зад\b", "игривая комичная сцена на поле"),
    (r"\bkicks?\s+(?:him\s+)?in\s+the\s+butt\b", "playful comedic scene"),
    (r"\bnsfw\b", ""),
]

_SOFT_RULES: List[Tuple[str, str]] = [*_CELEBRITY_RULES, *_SOFT_NSFW_RULES]
_FULL_RULES: List[Tuple[str, str]] = [*_SOFT_RULES, *_BRAND_RULES]


def _compile(rules: List[Tuple[str, str]]) -> List[Tuple[re.Pattern[str], str]]:
    return [
        (re.compile(pattern, re.IGNORECASE | re.UNICODE), replacement)
        for pattern, replacement in rules
    ]


_COMPILED_NSFW_ONLY = _compile(_SOFT_NSFW_RULES)
_COMPILED_CELEBRITY = _compile(_CELEBRITY_RULES)
_COMPILED_SOFT = _compile(_SOFT_RULES)
_COMPILED_FULL = _compile(_FULL_RULES)


def sanitize_prompt(prompt: str, *, mode: SanitizeMode = "soft") -> dict:
    """Локальная автозамена по режиму (см. module docstring)."""
    original = (prompt or "").strip()
    if not original:
        return {
            "prompt": "",
            "original": "",
            "changed": False,
            "replacements": [],
        }

    if mode == "nsfw_only":
        rules = _COMPILED_NSFW_ONLY
    elif mode == "celebrities":
        rules = _COMPILED_CELEBRITY
    elif mode == "full":
        rules = _COMPILED_FULL
    else:
        rules = _COMPILED_SOFT

    text = original
    applied: List[str] = []
    for pattern, replacement in rules:
        new_text, count = pattern.subn(replacement, text)
        if count:
            applied.append(f"{pattern.pattern} → {replacement!r} ({count})")
            text = new_text

    text = re.sub(r"\s{2,}", " ", text).strip()
    text = re.sub(r"\s+([,.!?])", r"\1", text)

    return {
        "prompt": text or original,
        "original": original,
        "changed": text != original,
        "replacements": applied,
    }
