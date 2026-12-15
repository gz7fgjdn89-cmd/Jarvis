"""Shared screen-describe prompt + post-truncation for HUD brevity."""

from __future__ import annotations

import re

# HUD "what's on my screen" budget — detail mode can raise later.
DESCRIBE_MAX_CHARS = 400
DESCRIBE_MAX_BULLETS = 6
DESCRIBE_MAX_TOKENS = 160

DESCRIBE_PROMPT = (
    "What is on this screen? Reply with 3-6 short bullet lines only "
    "(each line starting with '- '). Keep the whole reply under 400 characters. "
    "Name the main apps/windows and any key visible text. "
    "If a cyan JARVIS HUD / chat overlay / status chip is visible, ignore it — "
    "do not narrate Jarvis itself. "
    "No preamble, no closing, no repetition, no paragraphs. "
    "Do not invent details you cannot see."
)

_HUD_NOISE = re.compile(
    r"\b(jarvis|arc[\s-]?reactor|status chip|boot overlay|cyan (?:hud|overlay|chat))\b",
    re.I,
)


def truncate_screen_describe(
    text: str,
    *,
    max_chars: int = DESCRIBE_MAX_CHARS,
    max_bullets: int = DESCRIBE_MAX_BULLETS,
) -> str:
    """
    Collapse a verbose VLM screen describe into a short HUD reply.

    Keeps up to ``max_bullets`` non-empty lines (preferring bullet-like ones),
    drops Jarvis-HUD self-narration when possible, and hard-caps length.
    """
    raw = (text or "").strip()
    if not raw:
        return ""

    # Normalize common bullet prefixes and split on newlines / sentences if one blob.
    chunks: list[str] = []
    for line in raw.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^[\*\u2022•]+\s*", "- ", line)
        line = re.sub(r"^\d+[.)]\s*", "- ", line)
        if _HUD_NOISE.search(line) and not re.search(
            r"\b(chrome|firefox|code|notepad|explorer|terminal|powershell)\b",
            line,
            re.I,
        ):
            # Drop lines that only talk about the Jarvis HUD.
            if re.search(r"\b(hud|overlay|chip|avatar|composer)\b", line, re.I) or (
                "jarvis" in line.lower() and len(line) < 80
            ):
                continue
        chunks.append(line)

    if len(chunks) <= 1 and chunks:
        # Single paragraph → soft-split on sentence boundaries into pseudo-bullets.
        para = chunks[0]
        if not para.startswith("- ") and len(para) > 120:
            parts = re.split(r"(?<=[.!?])\s+", para)
            chunks = [p.strip() for p in parts if p.strip()]

    bullets: list[str] = []
    seen: set[str] = set()
    for chunk in chunks:
        item = chunk if chunk.startswith("- ") else f"- {chunk}"
        # Drop exact / near-duplicate spam.
        key = re.sub(r"\W+", "", item.lower())
        if key in seen:
            continue
        seen.add(key)
        bullets.append(item)
        if len(bullets) >= max_bullets:
            break

    if not bullets:
        bullets = [f"- {raw[: max_chars - 2]}"]

    out = "\n".join(bullets)
    if len(out) <= max_chars:
        return out

    # Trim trailing bullets until under budget; last resort hard cut.
    while len(bullets) > 1 and len("\n".join(bullets)) > max_chars:
        bullets.pop()
        out = "\n".join(bullets)
    if len(out) > max_chars:
        cut = out[: max_chars - 1].rstrip()
        out = cut + "…"
    return out
