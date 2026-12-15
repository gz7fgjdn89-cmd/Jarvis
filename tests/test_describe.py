from jarvis.routing.describe import (
    DESCRIBE_MAX_CHARS,
    DESCRIBE_PROMPT,
    truncate_screen_describe,
)


def test_describe_prompt_asks_for_short_bullets_and_skips_hud():
    assert "400" in DESCRIBE_PROMPT
    assert "bullet" in DESCRIBE_PROMPT.lower()
    assert "JARVIS" in DESCRIBE_PROMPT or "Jarvis" in DESCRIBE_PROMPT


def test_truncate_screen_describe_caps_bullets_and_chars():
    long = "\n".join(
        [
            f"- Line {i} repeats the same window and the same toolbar and the same panel again."
            for i in range(20)
        ]
    )
    out = truncate_screen_describe(long)
    assert len(out) <= DESCRIBE_MAX_CHARS
    assert out.count("\n") <= 5  # at most 6 lines
    assert out.startswith("- ")


def test_truncate_drops_jarvis_hud_self_narration():
    text = (
        "- Chrome is open on docs\n"
        "- JARVIS cyan HUD chat overlay is visible in the corner\n"
        "- Notepad shows notes"
    )
    out = truncate_screen_describe(text)
    assert "Chrome" in out
    assert "Notepad" in out
    assert "overlay" not in out.lower()
    assert "jarvis" not in out.lower()


def test_truncate_splits_verbose_paragraph():
    para = (
        "There is a browser window showing GitHub. "
        "A terminal is open behind it. "
        "The desktop wallpaper is dark blue. "
        "Several icons are along the taskbar."
    )
    out = truncate_screen_describe(para)
    assert out.startswith("- ")
    assert len(out) <= DESCRIBE_MAX_CHARS
