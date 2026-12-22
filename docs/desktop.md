# Desktop HUD

Day-to-day chat in the HUD goes through **`BrainOrchestrator`** (Phase 1–2): local **Qwen2.5-7B**, lasting **memory**, live **web search**, sandboxed **desktop**, and **Grok 4.7** for hard intents. Status chip shows `Thinking…` / `Searching…` / `On sandbox…` / `Working 3/16…` / `Talking to Grok…` / `Memory…`. Long sandbox/goal tasks keep a **Working** strip; tap it (or the status line) for the current step, what Jarvis is doing, and recent actions. Ask **how's it going** or **what are you working on** to hear that same live state — Jarvis does not start the goal over.

Ask **remember that …** / **list memories** / **forget …** for lasting local facts — see [`docs/memory.md`](memory.md). Explicit **what's on my screen?** still uses the legacy capture → VLM path. The local Qwen2.5-7B router decides when a task needs the sandboxed desktop (including goals like **research marketing strategies**). You do not need to say “in sandbox”. Host **type / focus / click** stay available only for explicit Windows-host asks (`… on my windows desktop`) and remain dry-run + confirm. See [`docs/sandbox-vm.md`](sandbox-vm.md).

## Why pywebview (not Electron/Tauri)

- Repo backend is already **Python** (`capture`, `routing`, brain, `arm` stubs).
- Ferdinand’s host is **Windows**; one `pip install -e ".[windows]"` avoids a second Node/Rust toolchain.
- `pywebview` uses Edge **WebView2** on Windows (usually preinstalled) for an always-on-top HTML HUD.
- Collapse/expand is a window resize + CSS chip mode driven by `JarvisBridge`.

## First-time setup (once)

Do this once after cloning. Terminal is only needed here.

```text
cd path\to\Jarvis
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev,windows]"
jarvis install-shortcut
```

Or double-click `scripts\windows\install-desktop-shortcut.vbs` (no PowerShell). Legacy:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-desktop-shortcut.ps1
```

(PS1 uses WScript.Shell COM directly and verifies `JARVIS.lnk` exists — it does not trust `wscript` exit codes.)

For real screen grabs day-to-day, edit `configs\capture.yaml`:

```yaml
provider: mss   # or auto
default_target: full
# Or watch one window:
# default_target: window
# window:
#   title_contains: "Notepad"
```

For a local vision model on the **RX 5700** (Vulkan, not CUDA), install **Ollama once** (see [`docs/ollama.md`](ollama.md)), then optionally edit `configs\routing.yaml`:

```yaml
local:
  provider: auto   # or ollama | llama_cpp
  vlm_model: qwen3-vl:4b
  ollama_autostart: true   # start serve if :11434 is down
  ollama_auto_pull: true   # pull VL model if missing
```

You do **not** need to open the Ollama app every day — describe auto-starts it.

## Every time (no terminal)

1. Double-click **JARVIS** on the Desktop → HUD opens (venv + `jarvis ui`).
2. Tap **↻** in the HUD to check/apply updates from `origin/main` (git pull `--ff-only` + `pip install -e ".[windows]"` + restart).
3. On launch, JARVIS can check for updates (`configs/desktop.yaml` → `check_updates_on_launch`). It will not overwrite dirty local changes without asking.

### Desktop icon vs repo CLI (stale install)

The Desktop `JARVIS.lnk` is a **fixed absolute path** to `scripts\windows\launch-jarvis.vbs` in the clone that ran `jarvis install-shortcut`. After `git pull` it uses that same repo’s editable install — but if the icon was created against an older/moved clone, or you never reinstalled the shortcut, the icon can still launch **old** code while `python -m jarvis.cli ui` from a fresh terminal uses the current tree.

After pulling a HUD fix:

```powershell
cd C:\Users\User\Documents\Jarvis
git pull
.\.venv\Scripts\activate
pip install -e ".[windows]"
jarvis install-shortcut
```

Then prefer **repo CLI** once to confirm the fix before trusting the Desktop icon:

```powershell
python -X faulthandler -m jarvis.cli ui
```

Expect `out\jarvis-ui.log` to show `HUD boot identity … git=<shortsha>` matching `git rev-parse --short HEAD`, then `HUD boot notified` / `HUD boot ready`. Desktop launches also write the same identity probe into `out\jarvis-launch.log`.

Dirty tree: the HUD asks **Update anyway?** before pulling. Confirmed pulls still never `git reset --hard`.

### Update without the HUD

Prefer the HUD **↻** button (no terminal). If you must use a shell:

```text
cd path\to\Jarvis
git pull
.\.venv\Scripts\activate
pip install -e ".[windows]"
```

Or: `jarvis update` / `jarvis update --check-only` from an activated venv.

HUD Update resolves `git.exe` even when Desktop VBS has a bare PATH, runs pip via `python.exe` (never `pythonw`), then **exits the old HUD first** and relaunches via the same VBS/BAT launcher only after the old PID is gone (avoids a frozen zombie window under a second WebView2).

## HUD clicks dead / crash after Desktop launch (hardened)

**Symptom:** Double-click Desktop icon (`.vbs` → `.bat` → `jarvis ui`) opens the HUD; TTS may still work; SEND / MIC / collapse / ↻ / text input do nothing — or the window crashes on open / describe / ↻.

**Root causes (combined):**

1. `easy_drag=True` on WebView2 can steal `mousedown` into a native window-move loop so the page never gets `click` (worse when spawned from a **hidden** WScript/`cmd` parent).
2. Default `text_select=False` blocks chat input editing.
3. `file://` UI made js_api flaky; long sync js_api calls (capture / VLM / `git fetch` / edge-tts) freeze or kill WebView2.
4. Eager `pyttsx3`/SAPI init under `pythonw` + hidden VBS can hang before the window paints.

**Fix in tree:** `easy_drag=False`, `text_select=True`, `http_server=True`, `private_mode`, Windows `gui=edgechromium`, single show/restore on ready (no Timer show retries); async turn / update / speak / listen; **serialized ActionQueue**; **serialized JS eval queue** + boot-ready gate with post-notify settle (no Timer-thread `evaluate_js`; Python failsafe unlocks without COM; launch `git fetch` waits for overlay unlock); boot identity + webview exit-reason logging; lazy SAPI; launch + UI logs under `out\`. Pull / `jarvis install-shortcut` / tap ↻ to get it.

**Fast taps / Update first:** SEND and ↻ are debounced and queued on one worker — never parallel capture+git on the WebView2 thread. ↻ stays disabled for the whole check→apply path.

**Boot animation:** Arc-reactor style overlay (~2.2s min) blocks clicks until bridge is ready + systems online. Hardened with bridge poll retries, staggered focus, and an **8s absolute failsafe** so the HUD cannot stay non-interactive after open.

**Logs if it still fails:** `out\jarvis-launch.log` and `out\jarvis-ui.log`.

**Screen describe brevity:** “what's on screen?” replies are constrained to ~3–6 short bullets / ~400 characters (VLM prompt + post-truncate). Chip/status/chat show **Analyzing…** (brief TTS if enabled). Jarvis HUD self-narration is filtered when possible.

**Spoken UX (brief Jarvis):** TTS speaks a **short status/summary line only** (≈110 chars). Full reply stays in the HUD chat — Ferdinand reads the rest. Optional chip cues: “Searching the web.”, “Analyzing.”, “Done.” / “Search complete.” See `configs/speech.yaml` (`max_spoken_chars`, `speak_status_cues`) and `jarvis.desktop.spoken`.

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

## Chat / brain (default HUD path)

| Say… | Effect |
|------|--------|
| `hello` / normal Q&A | Local Qwen2.5-7B via Ollama or LM Studio |
| `remember that I prefer brief replies` | Store a lasting fact on this PC |
| `list memories` / `forget m_…` | Show or drop lasting memories |
| `search for AMD Vulkan drivers` | Phase 2 web search → local synthesize |
| `search up the definition of grey on the web` | Same web_search path (HUD MIC/text) |
| `look up … online` | Phase 2 web search → local synthesize |
| `refactor the multi-file architecture` | Grok 4.7 outsource (`XAI_API_KEY`) |
| `what's on screen?` | Legacy capture → local VLM describe |

Needs Ollama (or LM Studio) with `qwen2.5:7b` for local chat — see `python main.py check` / `docs/ollama.md`.

## Desktop automation (type / focus / click)

Jarvis can drive the focused Windows desktop with **pyautogui** (keyboard/mouse) for **explicit** type/focus/click. HUD **`search for …`** uses Phase 2 web search instead of hijacking the browser.

| Say… | Effect |
|------|--------|
| `type "hello" in chrome` | Focus a Chrome window, type the text |
| `focus edge` | Bring Microsoft Edge to the foreground |
| `click at 400, 300` | Left-click screen coordinates |
| `click address bar` | Ctrl+L (safe browser heuristic) |
| `jarvis desktop "search for cats"` | CLI still supports host-browser search (dry-run) |

**Safety (defaults in `configs/safety.yaml` → `desktop:`):**

- `dry_run: true` — logs the plan, does **not** move the mouse/keyboard (CI and first-run safe). The dry-run action stays **pending**.
- `require_confirm: true` — when you set `dry_run: false`, the HUD shows **Confirm / Cancel** before live input.
- Type **`confirm` / `yes` / `approve`** (or tap Confirm) to run the pending action — never routes to describe/VLM. While still dry-run, Jarvis asks you to set `desktop.dry_run: false` first. Type **`cancel`** to drop the pending action.
- Never escalates privileges (no Win/UAC/`runas` hotkeys). pyautogui **FAILSAFE** stays on (fling mouse to a screen corner to abort).

```powershell
jarvis desktop "type hello in chrome"          # dry-run by default
jarvis desktop "search for cats"
jarvis desktop --action click --x 100 --y 200
```

Live input: set `desktop.dry_run: false`, reinstall `pip install -e ".[windows]"` (includes pyautogui), then Confirm in the HUD / type `confirm` (or `jarvis desktop … --confirm`).

## Screen ask (describe what’s on screen)

1. Set capture to `mss` or `auto` (see above). HUD screen-asks also try `auto` even if YAML still says `stub`.
2. One-time: install **Ollama** ([`docs/ollama.md`](ollama.md)). Optional alternative: **llama.cpp Vulkan** at `http://127.0.0.1:8080`.
3. In the HUD type: `what's on screen?` or `describe` or `watch desktop` → chip **Watching…**, then as needed **Starting Ollama…** / **Pulling model…**, then **Analyzing…**.
4. If no local VLM is available (Ollama not installed and llama.cpp down), Jarvis replies with an **honest** message: Grok/X **premium chat is not an API**. Real cloud vision needs `XAI_API_KEY` and `grok.provider: xai` in `configs/routing.yaml`.

```powershell
jarvis capture
jarvis route --workflow describe
```

## Speech

| Path | Behavior |
|------|----------|
| **TTS (default)** | `edge-tts` neural **`en-GB-OliverNeural`** (British male; Ryan/Thomas retired upstream). Needs network. Config: `configs/speech.yaml`. |
| Pace | `edge_rate: "-8%"` · `edge_pitch: "-2Hz"` — calmer butler pace than stock. |
| Spoken content | **Brief line only** (`spoken` from bridge / `brief_spoken_line`). Chat keeps the full reply. |
| Status cues | Optional: “Searching the web.”, “Analyzing.”, “Outsourcing.” (`speak_status_cues: true`). |
| TTS fallback | `pyttsx3` → Windows **SAPI5**. Prefer UK voice if installed (see below). |
| **STT** | Mic via **SpeechRecognition** + **sounddevice** (Google recognize for MVP). Needs network + mic permission. `.[windows]` includes both; Desktop launch runs `python -m jarvis.desktop.deps` to install them if missing after a plain `git pull`. Without extras → clear stub message; type in the box. |

### Cooler British voice (how to pick)

1. **Default (recommended):** edge-tts `en-GB-OliverNeural` — current Microsoft en-GB male neural. No Windows voice pack.
2. **List voices on the host** (catalog changes over time):

```powershell
edge-tts --list-voices | findstr en-GB
# or
python -c "import asyncio,edge_tts; print('\n'.join(v['ShortName'] for v in asyncio.run(edge_tts.list_voices()) if v.get('Locale')=='en-GB'))"
```

3. Set `configs/speech.yaml` → `tts.edge_voice:` to the ShortName you want. Tune `edge_rate` / `edge_pitch` (e.g. `-10%` / `-4Hz`) if it still feels too bright.
4. **Offline SAPI:** Settings → Time & language → Language & region → add **English (United Kingdom)** → Speech / voice options → install a UK voice. Then set `tts.provider: sapi`. Quality is more robotic than edge-tts.
5. Licensing: edge-tts uses Microsoft Edge online TTS for personal hobby use; do not redistribute voice binaries. SAPI voices ship with Windows / language packs under Microsoft terms.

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
| `Watching…` / `Watching «title»…` | Capture |
| `Starting Ollama…` | Auto-start `ollama serve` / Ollama app |
| `Pulling model…` | First-time / missing VL model pull |
| `Analyzing…` | Local / outsource vision describe |
| `Typing…` / `Acting…` | Desktop type / click / search |
| `Confirm action` | Live desktop action waiting for HUD Confirm |
| `Talking to Grok…` | Outsource keyword / escalation path |
| `Speaking…` | TTS |
| `Listening…` | Mic STT |
| `Checking updates…` / `Update available` / `Up to date` | GitHub update check |
| `Updating…` / `Confirm update` / `Restarting…` | Apply update flow |

Update prefs live in `configs/desktop.yaml` (`check_updates_on_launch`, `auto_apply_on_launch`, remote/branch/extras).
