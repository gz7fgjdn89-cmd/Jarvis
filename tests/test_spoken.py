from jarvis.desktop.spoken import (
    attach_spoken,
    brief_spoken_line,
    spoken_status_cue,
)


def test_brief_line_keeps_short_reply():
    assert brief_spoken_line("Good evening, sir.") == "Good evening, sir."


def test_brief_line_skips_meta_and_takes_first_sentence():
    reply = (
        "Lane: local · describe\n"
        "The notepad shows a shopping list. There are many more details here that "
        "should not be read aloud in full by the TTS path under any circumstance."
    )
    spoken = brief_spoken_line(reply)
    assert "Lane:" not in spoken
    assert spoken.startswith("The notepad shows a shopping list.")
    assert len(spoken) <= 110


def test_web_search_speaks_status_not_hits():
    long_hits = (
        "Here are the top results about AMD Vulkan drivers from several sites "
        "with lengthy titles and snippets that would be painful to hear aloud.\n"
        "- Result one with a long title\n"
        "- Result two with another long title\n"
        "- Result three"
    )
    assert brief_spoken_line(long_hits, intent="web_search", ok=True) == "Search complete."


def test_complex_code_speaks_done():
    assert (
        brief_spoken_line("```python\nprint('huge')\n```\n" * 5, intent="complex_code", ok=True)
        == "Done."
    )


def test_desktop_done_and_cancelled():
    assert brief_spoken_line("Typed hello in Chrome", desktop_action=True, ok=True) == (
        "Typed hello in Chrome"
    )
    assert brief_spoken_line("Cancelled: type …", cancelled=True) == "Cancelled."


def test_multi_bullet_prefers_read_chat_cue():
    reply = "- One thing on the screen\n- Two things\n- Three things\n- Four things"
    spoken = brief_spoken_line(reply)
    assert spoken == "Ready — details in chat."


def test_status_cues():
    assert spoken_status_cue("Searching…") == "Searching the web."
    assert spoken_status_cue("Analyzing…") == "Analyzing."
    assert spoken_status_cue("Watching «Notepad»…") == "Watching."
    assert spoken_status_cue("Idle") == ""
    assert spoken_status_cue("Thinking…") == ""


def test_attach_spoken_on_turn_result():
    out = attach_spoken(
        {
            "ok": True,
            "intent": "web_search",
            "reply": "A long synthesized answer with many sentences. " * 8,
        }
    )
    assert out["spoken"] == "Search complete."
    assert "long synthesized" in out["reply"]


def test_attach_spoken_confirm_uses_summary():
    out = attach_spoken(
        {
            "ok": True,
            "needs_confirm": True,
            "action_summary": "Type “hello” in Chrome",
            "reply": "Long confirm essay…",
        }
    )
    assert out["spoken"] == "Type “hello” in Chrome"
