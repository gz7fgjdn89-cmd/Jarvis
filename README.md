# JARVIS

Personal staged assistant: **local-first** screen capture + VLM routing on the host GPU, with **Grok/specialist outsource** only when local cannot — plus a future **hobby desk arm** driven by high-level skills (`move_to`, `grab`, `release`, `hold_position`).

**Confirmed host:** Windows · Ryzen 7 3700X · 16 GB DDR4 · **AMD RX 5700 (~8 GB VRAM)** — local lane targets **Vulkan/AMD**, not CUDA.

Phase 1 scaffold: stubs that run without GPU, display permissions, or API keys.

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

## Layout

See `AGENTS.md` and `docs/architecture.md`. Config lives in `configs/` (`routing.yaml`, `capture.yaml`, `safety.yaml`).

## Safety

- `configs/safety.yaml` defaults to `dry_run: true`.
- Arm interface accepts **skills only** — no raw LLM joint streaming.
- Physical desk kill-switch is required before any live hardware (SKU TBD).

## Optional later

- Screen capture: `configs/capture.yaml` supports `full` desktop and `window` (background) targets via `CaptureTarget`. Real grab later: `mss` (full monitor) or Windows Graphics Capture (HWND).
- Local VLM (later; no install guide in this PR): prefer llama.cpp **Vulkan** with `qwen3-vl:4b` (or `qwen3-vl:2b` if VRAM is tight). Ollama Vulkan is optional if it binds to the RX 5700. Set `configs/routing.yaml` accordingly.
- Grok: set `XAI_API_KEY` and `grok.provider: xai` when the API surface is confirmed.
