# AGENTS.md — working on JARVIS

## Goal

Blueprint rebuild (source of truth: local-first VRAM relay). **Phase 1–2 brain** is `BrainOrchestrator` + `config/models.yaml`:

1. **Local dispatcher** — Ollama (`:11434`) or LM Studio (`:1234/v1`) with **Qwen2.5-7B** Q4_K_M on **Windows + Ryzen 7 3700X + 16 GB DDR4 + AMD RX 5700 (~8 GB VRAM)** via **Vulkan**. Not CUDA/NIM.
2. **Live web search** — SearXNG (optional Docker `:8080`) + DuckDuckGo HTML fallback; synthesizes with local dispatcher (`jarvis.tools.web_search`).
3. **Grok 4.7 API outsource** — `complex_code` / `deep_reasoning` (and local failure fallback) via `XAI_API_KEY`.

HUD (`jarvis ui`) chats through `BrainOrchestrator`. The local Qwen2.5-7B dispatcher decides whether a task needs the sandboxed desktop (`DesktopAgent` + `VmController`); goals invent their own steps. Legacy screen-capture / host type·click remain for explicit *my screen* / *windows desktop* asks (gated dry-run). Host mouse never hijacked.

Later: VRAM specialists, self-evolve; hobby desk arm skills — **never** raw joint-angle streaming from a model.

## How to run

```bash
pip install -e ".[dev]"
python main.py check          # Ollama :11434 + LM Studio :1234/v1 (run on Windows host)
python main.py chat "hello"   # Phase 1 brain
python main.py search "AMD RX 5700 Vulkan"
jarvis check
jarvis brain "hello"
jarvis search "AMD RX 5700 Vulkan"
jarvis brain "search for latest AMD Vulkan drivers"
jarvis memory list
jarvis memory add "Prefers brief replies"
jarvis memory forget m_xxxxxxxx
jarvis task                 # current sandbox/goal progress
jarvis brain "how's it going"
# Optional SearXNG: cd deploy/searxng && docker compose up -d
# Phase 3 sandbox desktop (Docker Desktop + WSL2 on Windows):
# cd sandbox_vm && docker compose up -d --build
# open http://127.0.0.1:6080/vnc.html
# jarvis sandbox status
# jarvis desktop "type hello in chrome"   # sandbox by default
# jarvis brain "open https://example.com"
# jarvis brain "research marketing strategies"
# Windows host only:
# powershell -ExecutionPolicy Bypass -File .\scripts\windows\check-local-inference.ps1
jarvis smoke          # dry stub path — no GPU/API keys
jarvis capture
jarvis route --workflow describe
jarvis route --workflow image_to_3d
jarvis arm move_to --x 0.05 --y 0.2 --z 0.1
jarvis desktop "type hello in chrome"   # sandbox agent (default)
jarvis desktop --host "type hello on my windows desktop"   # host dry-run (gated)
jarvis sandbox status
pip install -e ".[windows]"   # HUD + mss + edge-tts + STT + pyautogui
jarvis ui
jarvis speak "Systems online."
jarvis install-shortcut       # Windows Desktop icon (once)
jarvis update --check-only    # same as HUD ↻ (no terminal needed day-to-day)
pytest
```

## Lanes

| Lane | Module | Default |
|------|--------|---------|
| Phase 1–2 brain | `jarvis.core.orchestrator.BrainOrchestrator` | local Qwen2.5-7B; web_search via SearXNG/DDG; Grok 4.7 for complex_code/deep_reasoning (`config/models.yaml`); lasting memory injected per turn |
| Lasting memory | `jarvis.core.memory.MemoryStore` | JSON under OS data dir (Windows `%LOCALAPPDATA%\\Jarvis\\memory.json`); durable facts only; `jarvis memory list/forget` |
| Task progress | `jarvis.core.task_progress.TaskStore` | JSON `task.json` in the same data dir; live step / doing / recent actions until the sandbox goal finishes; HUD chip + Details; `jarvis task`; “how's it going” |
| Web search | `jarvis.tools.web_search.WebSearchTool` | SearXNG `:8080` optional; DuckDuckGo HTML fallback |
| Sandbox desktop | `jarvis.tools.desktop_agent.DesktopAgent` / `VmController` | Local model routes tasks; research uses `web_search` then opens result URLs in the VM; Chrome restore dialogs dismissed; Docker XFCE + Xvfb + noVNC `:6080`; host never hijacked |
| Local (legacy VLM) | `jarvis.routing.local_vlm` | stub in CI; HUD screen-asks use `auto` |
| Grok (legacy vision) | `jarvis.routing.grok` | stub; real vision needs `XAI_API_KEY` (premium chat ≠ API) |
| Specialist | `jarvis.specialists.*` / `jarvis.tools.*` | stubs until Phase 4 |
| Policy (legacy) | `jarvis.routing.policy.RoutingOrchestrator` | local-first; `configs/routing.yaml` |

## Safety notes

- Keep `dry_run: true` until hardware + physical kill-switch are real.
- `SafetyGate` enforces soft workspace limits, skill allowlist, rate limit, software e-stop.
- Desktop automation (`jarvis.desktop.automation`) defaults to `desktop.dry_run: true` + `require_confirm`; never privilege escalation.
- Do not add APIs that accept model-emitted joint arrays on `ArmController`.
- Continuous screen **watch** must stay local-only (`configs/capture.yaml`).

## Capture / OS

- Phase 1 targets: **full desktop** and a **specific window in the background** (`configs/capture.yaml`: `default_target`, `window.*`, `watch.target`).
- Default provider: `stub` (CI-safe). On Windows with `provider: mss|auto` and `default_target: window`, factory uses **HWND PrintWindow** (`jarvis.capture.windows_window`); full desktop uses **mss**.
- WinRT Graphics Capture remains a later upgrade if PrintWindow blanks a target app.

## Speech

- TTS: `edge-tts` British `en-GB-OliverNeural` (default; brief spoken line only) → SAPI5 `pyttsx3` fallback (`configs/speech.yaml`).
- STT: SpeechRecognition + sounddevice (optional extra); stub without mic/extras.

## Suggested local models (this host: RX 5700 ~8 GB VRAM)

- **Primary:** `qwen3-vl:4b` (Q4) via Ollama Vulkan (auto-start on describe) / llama.cpp Vulkan
- **Fallback pull:** `qwen2.5vl:3b` then `qwen3-vl:2b` (`configs/routing.yaml` `vlm_model_fallbacks`)
- **Watch-loop / safer:** `qwen3-vl:2b` or MiniCPM-V / SmolVLM-class
- **Optional text router:** `qwen2.5:1.5b` on CPU (avoid a second VLM in VRAM)
- **Avoid as default:** `qwen3-vl:8b` — too tight with Windows + 16 GB system RAM
- **One-time Ollama install:** `docs/ollama.md` — do not require opening Ollama separately day-to-day

## Do not

- Require GPU/API keys for unit tests or `jarvis smoke`.
- Stream full-desktop frames to cloud by default.
- Bypass `SafetyGate` for “just testing” live motion.
