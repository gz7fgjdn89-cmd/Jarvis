"""Guardrails for HUD window flags that broke clicks under .vbs launch."""

from pathlib import Path


def test_app_py_disables_easy_drag_and_enables_text_select():
    src = Path(__file__).resolve().parents[1] / "src" / "jarvis" / "desktop" / "app.py"
    text = src.read_text(encoding="utf-8")
    assert "easy_drag=False" in text
    assert "text_select=True" in text
    assert "http_server=True" in text
    # Must not reintroduce the click-stealing kwarg (ignore comments).
    assert "easy_drag=True," not in text and "easy_drag = True" not in text
