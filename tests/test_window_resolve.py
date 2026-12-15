from jarvis.capture.base import CaptureTarget
from jarvis.capture.windows_window import resolve_hwnd


def test_resolve_hwnd_by_title_contains():
    windows = [
        (111, "Untitled - Notepad"),
        (222, "Google Chrome"),
    ]
    hwnd, title = resolve_hwnd(
        CaptureTarget(mode="window", title_contains="note"),
        enumerator=lambda: windows,
    )
    assert hwnd == 111
    assert title == "Untitled - Notepad"


def test_resolve_hwnd_explicit():
    hwnd, title = resolve_hwnd(
        CaptureTarget(mode="window", hwnd=99, title_contains="ignored"),
        enumerator=lambda: [(1, "A")],
    )
    assert hwnd == 99
    assert title is None


def test_resolve_hwnd_no_match():
    hwnd, title = resolve_hwnd(
        CaptureTarget(mode="window", title_contains="Blender"),
        enumerator=lambda: [(1, "Notepad")],
    )
    assert hwnd is None
    assert title is None


def test_resolve_hwnd_empty_needle():
    hwnd, title = resolve_hwnd(
        CaptureTarget(mode="window", title_contains="  "),
        enumerator=lambda: [(1, "Notepad")],
    )
    assert hwnd is None
