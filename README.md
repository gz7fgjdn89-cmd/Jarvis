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

- Always-on-top cyan HUD; day-to-day chat → **BrainOrchestrator** (local Qwen2.5-7B / web search / Grok). Chip: `Thinking…` / `Searching…` / `Talking to Grok…` / `Analyzing…` / update chips.
- Ask **search for …** / **look up …** → Phase 2 live web search (SearXNG or DuckDuckGo), then local synthesize.
- Ask **remember that …** / **list memories** / **forget …** → lasting local memory (see `docs/memory.md`). CLI: `jarvis memory list`.
- Long sandbox/goal tasks show live **Working** progress in the HUD (tap Details). Ask **how's it going** / **what are you working on**, or run `jarvis task`.
- Ask **what's on my screen?** → capture + local Vulkan VLM (legacy screen path; Ollama auto-start — `docs/ollama.md`).
- Local Qwen decides sandbox use. Ask **open chrome** / **browse to …** / **research marketing strategies** → sandboxed desktop agent invents the steps (no “in sandbox” required); watch at `http://127.0.0.1:6080/vnc.html`. Auto-starts Docker if the sandbox is down.
- Ask **type "…" on my windows desktop** → host desktop automation (pyautogui; dry-run + confirm — see `docs/desktop.md`).
- **TTS:** British neural `en-GB-OliverNeural` via `edge-tts` (network; short spoken lines); SAPI5 fallback.
- **STT:** SpeechRecognition + sounddevice when installed; else type in the box.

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
# Phase 3 sandbox (Docker Desktop + WSL2):
cd sandbox_vm
docker compose up -d --build
jarvis sandbox status
```

Blueprint layout: `config/models.yaml`, `config/permissions.yaml`, `src/jarvis/core/orchestrator.py`, `src/jarvis/tools/web_search.py`, `src/jarvis/tools/vm_controller.py`, `deploy/searxng/`, `sandbox_vm/`, `tests/test_health.py`, `main.py`.

## Layout

See `AGENTS.md` and `docs/architecture.md`. Brain config: `config/` (`models.yaml`, `permissions.yaml`). HUD wires to `BrainOrchestrator` via `src/jarvis/desktop/bridge.py`. Legacy capture/speech/safety: `configs/`. Launchers: `scripts/windows/`.

## Safety

- `configs/safety.yaml` defaults to `dry_run: true` (arm + `desktop`).
- Arm interface accepts **skills only** — no raw LLM joint streaming.
- Desktop type/click never escalates privileges; live input needs Confirm when `desktop.dry_run: false`.
- Physical desk kill-switch is required before any live hardware (SKU TBD).

## Optional later

- Local VLM: install Ollama once (`docs/ollama.md`) — Jarvis starts it on describe; or llama.cpp **Vulkan** with `qwen3-vl:4b` (or `2b` if VRAM is tight).
- Grok: set `XAI_API_KEY` and `grok.provider: xai` when the API surface is confirmed.
- WinRT Windows Graphics Capture if PrintWindow fails for a target app.
