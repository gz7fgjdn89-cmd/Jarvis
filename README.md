# JARVIS

Personal staged assistant: **local-first** screen capture + VLM routing on the host GPU, with **Grok/specialist outsource** only when local cannot — plus a future **hobby desk arm** driven by high-level skills (`move_to`, `grab`, `release`, `hold_position`).

**Confirmed host:** Windows · Ryzen 7 3700X · 16 GB DDR4 · **AMD RX 5700 (~8 GB VRAM)** — local lane targets **Vulkan/AMD**, not CUDA.

Phase 1 scaffold: stubs that run without GPU, display permissions, or API keys — plus an always-on-top **JARVIS HUD**.

## Quick start (smoke)

```bash
cd /path/to/Jarvis
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
jarvis smoke
# or: python -m jarvis.cli smoke
```

Expected: stub PNG under `out/captures/`, local + outsource route logs, dry-run arm skills, one soft-limit rejection, final `smoke OK`.

## Desktop UI (Windows)

Stack: **pywebview + HTML/CSS HUD** talking to the existing Python `jarvis` package (no separate Electron/Node app).

**First time (once):**

```text
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev,windows]"
jarvis install-shortcut
```

Or double-click `scripts\windows\install-desktop-shortcut.vbs` (no PowerShell needed). Legacy PS1 also works: `powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-desktop-shortcut.ps1`.

**Every day:** double-click **JARVIS** on the Desktop. Tap **↻** in the HUD to pull `main` + reinstall `.[windows]` (asks before touching a dirty tree).

```text
jarvis ui
jarvis speak "Good evening, sir."
jarvis update --check-only
```

- Always-on-top cyan HUD; collapse → status chip (`Watching…` / `Starting Ollama…` / `Pulling model…` / `Analyzing…` / `Speaking…` / update chips).
- Ask **what's on screen?** → real capture + local Vulkan VLM; Jarvis **auto-starts Ollama** and ensures the VL model (one-time install: `docs/ollama.md`). Otherwise an honest outsource note (Grok premium chat ≠ API — needs `XAI_API_KEY`).
- Ask **type "…" in chrome** / **search for …** → desktop automation (pyautogui; dry-run + confirm by default — see `docs/desktop.md`).
- **TTS:** British neural `en-GB-RyanNeural` via `edge-tts` (network); SAPI5 fallback.
- **STT:** SpeechRecognition + sounddevice when installed; else type in the box.
- **Capture:** stub by default (CI); day-to-day use `mss`/`auto`; Windows HWND PrintWindow for one background window.

See `docs/desktop.md` and `docs/ollama.md`.

## Phase 1–2 brain (blueprint)

Local-first chat router: **Qwen2.5-7B** via Ollama (`:11434`) or LM Studio (`:1234/v1`, Vulkan on RX 5700); **live web search** via optional SearXNG + DuckDuckGo HTML fallback; **Grok 4.7** API for `complex_code` / `deep_reasoning` (needs `XAI_API_KEY` in the environment — never paste keys into chat).

```text
# On Ferdinand's Windows PC (not a cloud VM):
powershell -ExecutionPolicy Bypass -File .\scripts\windows\check-local-inference.ps1
pip install -e ".[dev]"
python main.py check
python main.py chat "hello"
python main.py search "AMD RX 5700 Vulkan"
jarvis check
jarvis brain "hello"
jarvis search "AMD RX 5700 Vulkan"
jarvis brain "search for latest AMD Vulkan drivers"
# Optional: cd deploy\searxng && docker compose up -d
```

Blueprint layout: `config/models.yaml`, `config/permissions.yaml`, `src/jarvis/core/orchestrator.py`, `src/jarvis/tools/web_search.py`, `deploy/searxng/`, `sandbox_vm/` placeholder, `tests/test_health.py`, `main.py`.

## Layout

See `AGENTS.md` and `docs/architecture.md`. Brain config: `config/` (`models.yaml`, `permissions.yaml`). Legacy/HUD config: `configs/` (`routing.yaml`, `capture.yaml`, `speech.yaml`, `safety.yaml`, `desktop.yaml`). UI: `src/jarvis/desktop/` (not the Phase 1 brain). Launchers: `scripts/windows/`.

## Safety

- `configs/safety.yaml` defaults to `dry_run: true` (arm + `desktop`).
- Arm interface accepts **skills only** — no raw LLM joint streaming.
- Desktop type/click never escalates privileges; live input needs Confirm when `desktop.dry_run: false`.
- Physical desk kill-switch is required before any live hardware (SKU TBD).

## Optional later

- Local VLM: install Ollama once (`docs/ollama.md`) — Jarvis starts it on describe; or llama.cpp **Vulkan** with `qwen3-vl:4b` (or `2b` if VRAM is tight).
- Grok: set `XAI_API_KEY` and `grok.provider: xai` when the API surface is confirmed.
- WinRT Windows Graphics Capture if PrintWindow fails for a target app.
