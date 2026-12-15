# AGENTS.md — working on JARVIS

## Goal

Two-lane personal JARVIS:

1. **Local-First Lane** — lightweight VLM + router on the host GPU for screen watch / classify / route.
   Confirmed host: **Windows + Ryzen 7 3700X + 16 GB DDR4 + AMD RX 5700 (~8 GB VRAM)**. Prefer **llama.cpp Vulkan** (Ollama Vulkan optional). Not CUDA/NIM.
2. **Specialist/Grok Outsource Lane** — only when local cannot (hard vision/reasoning, Grok tools/MCP, image-to-3D, etc.).

Phase 2 (later): small hobby desk arm; AI high-level autonomy via skills over kinematics — **never** raw joint-angle streaming from a model.

## How to run

```bash
pip install -e ".[dev]"
jarvis smoke          # dry stub path — no GPU/API keys
jarvis capture
jarvis route --workflow describe
jarvis route --workflow image_to_3d
jarvis arm move_to --x 0.05 --y 0.2 --z 0.1
jarvis desktop "type hello in chrome"   # dry-run desktop automation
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
| Local | `jarvis.routing.local_vlm` | stub in CI; HUD screen-asks use `auto` (auto-start Ollama + pull VL model / llama.cpp Vulkan) |
| Grok | `jarvis.routing.grok` | stub; real vision needs `XAI_API_KEY` (premium chat ≠ API) |
| Specialist | `jarvis.specialists.*` | `image_to_3d` stub |
| Policy | `jarvis.routing.policy.RoutingOrchestrator` | local-first; force-outsource list in `configs/routing.yaml` |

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

- TTS: `edge-tts` British `en-GB-RyanNeural` (default) → SAPI5 `pyttsx3` fallback (`configs/speech.yaml`).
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
