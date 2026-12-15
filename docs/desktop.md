# Desktop HUD

## Why pywebview (not Electron/Tauri)

- Repo backend is already **Python** (`capture`, `routing`, `arm` stubs).
- Ferdinand’s host is **Windows**; one `pip install -e ".[desktop]"` avoids a second Node/Rust toolchain.
- `pywebview` uses Edge **WebView2** on Windows (usually preinstalled) for an always-on-top HTML HUD.
- Collapse/expand is a window resize + CSS chip mode driven by `JarvisBridge`.

Tauri/Electron remain options later if we need deeper OS chrome; Phase 1 favors speed-to-wire with stubs.

## Run (Windows)

```powershell
pip install -e ".[dev,desktop]"
jarvis ui
```

## Speech caveats

| Path | Behavior |
|------|----------|
| TTS | `pyttsx3` → SAPI5 on Windows. Without it, replies still show in chat; speak is stubbed in logs. |
| STT | Default stub (no mic keys). Optional: `pip install -e ".[speech]"` + microphone permission; otherwise type in the box. |

## Status chip strings

Driven by `JarvisBridge.run_smoke_turn`: `Watching desktop…` → `Thinking locally…` → optional `Talking to Grok…` → `Idle`.
