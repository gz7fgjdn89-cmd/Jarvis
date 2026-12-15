# Desktop HUD

## Why pywebview (not Electron/Tauri)

- Repo backend is already **Python** (`capture`, `routing`, `arm` stubs).
- Ferdinand’s host is **Windows**; one `pip install -e ".[windows]"` avoids a second Node/Rust toolchain.
- `pywebview` uses Edge **WebView2** on Windows (usually preinstalled) for an always-on-top HTML HUD.
- Collapse/expand is a window resize + CSS chip mode driven by `JarvisBridge`.

## First-time setup (once)

Do this once after cloning. Terminal is only needed here.

```powershell
cd path\to\Jarvis
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev,windows]"
# Desktop icon (cyan HUD avatar .ico):
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-desktop-shortcut.ps1
# Or: jarvis install-shortcut
```

Optional capture example — edit `configs\capture.yaml`:

```yaml
provider: mss
default_target: window
window:
  title_contains: "Notepad"
```

## Every time (no terminal)

1. Double-click **JARVIS** on the Desktop → HUD opens (venv + `jarvis ui`).
2. Tap **↻** in the HUD to check/apply updates from `origin/main` (git pull `--ff-only` + `pip install -e ".[windows]"` + restart).
3. On launch, JARVIS can check for updates (`configs/desktop.yaml` → `check_updates_on_launch`). It will not overwrite dirty local changes without asking.

Dirty tree: the HUD asks **Update anyway?** before pulling. Confirmed pulls still never `git reset --hard`.

## Run from terminal (optional)

```powershell
cd path\to\Jarvis
.\.venv\Scripts\activate
jarvis ui
```

Minimal (TTS + HUD only):

```powershell
pip install -e ".[dev,desktop]"
jarvis ui
```

CLI update helpers: `jarvis update --check-only` · `jarvis update` · `jarvis update --confirm-dirty`.
## Speech

| Path | Behavior |
|------|----------|
| **TTS (default)** | `edge-tts` neural **`en-GB-RyanNeural`** (British male). Needs network. Config: `configs/speech.yaml`. |
| TTS fallback | `pyttsx3` → Windows **SAPI5**. Prefer UK voice if installed (see below). |
| **STT** | Mic via **SpeechRecognition** + **sounddevice** (Google recognize for MVP). Needs network + mic permission. Without extras → stub; type in the box. |

### Cooler British voice

1. **Default (recommended):** edge-tts `en-GB-RyanNeural` — no Windows voice pack. Alt in config: `en-GB-ThomasNeural`.
2. **Offline SAPI:** Settings → Time & language → Language & region → add **English (United Kingdom)** → Speech / voice options → install a UK voice. Then set `configs/speech.yaml` `tts.provider: sapi`. Quality is more robotic than edge-tts.
3. Licensing: edge-tts uses Microsoft Edge online TTS for personal hobby use; do not redistribute voice binaries. SAPI voices ship with Windows / language packs under Microsoft terms.

### Quick TTS check (no HUD)

```powershell
jarvis speak "Good evening, sir. Systems are online."
```

## Screen / one window

| Config | Result |
|--------|--------|
| `provider: stub` | Synthetic `stub_capture.png` (CI / smoke) |
| `provider: mss` + `default_target: full` | Primary monitor via mss |
| `provider: mss` + `default_target: window` + `window.title_contains` | **HWND PrintWindow** grab on Windows (works while you focus another app if the target is still rendered) |

```powershell
jarvis capture
```

Minimized / GPU-protected apps may yield a blank frame — WinRT Graphics Capture is the follow-up if PrintWindow fails for your target.

## Status chip strings

| Chip | When |
|------|------|
| `Idle` | Resting |
| `Watching desktop…` / `Watching «title»…` | Capture |
| `Thinking locally…` | Local route |
| `Talking to Grok…` | Outsource keyword path |
| `Speaking…` | TTS |
| `Listening…` | Mic STT |
| `Checking updates…` / `Update available` / `Up to date` | GitHub update check |
| `Updating…` / `Confirm update` / `Restarting…` | Apply update flow |

Update prefs live in `configs/desktop.yaml` (`check_updates_on_launch`, `auto_apply_on_launch`, remote/branch/extras).
