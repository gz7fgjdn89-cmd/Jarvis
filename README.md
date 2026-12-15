# JARVIS

Personal staged assistant: **local-first** screen capture + VLM routing on one consumer GPU, with **Grok/specialist outsource** only when local cannot — plus a future **hobby desk arm** driven by high-level skills (`move_to`, `grab`, `release`, `hold_position`).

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

- Screen capture: `pip install -e ".[screen]"` and set `configs/capture.yaml` `provider: mss` (OS permissions apply).
- Local VLM: install Ollama, pull `qwen3-vl:4b` (8GB) or `qwen3-vl:8b` (16GB), set `configs/routing.yaml` `local.provider: ollama`.
- Grok: set `XAI_API_KEY` and `grok.provider: xai` when the API surface is confirmed.
