# AGENTS.md — working on JARVIS

## Goal

Two-lane personal JARVIS:

1. **Local-First Lane** — lightweight NVIDIA/open VLM + router on one 8–16GB GPU for screen watch / classify / route.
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
pytest
```

## Lanes

| Lane | Module | Default |
|------|--------|---------|
| Local | `jarvis.routing.local_vlm` | stub (logs intended Ollama model) |
| Grok | `jarvis.routing.grok` | stub |
| Specialist | `jarvis.specialists.*` | `image_to_3d` stub |
| Policy | `jarvis.routing.policy.RoutingOrchestrator` | local-first; force-outsource list in `configs/routing.yaml` |

## Safety notes

- Keep `dry_run: true` until hardware + physical kill-switch are real.
- `SafetyGate` enforces soft workspace limits, skill allowlist, rate limit, software e-stop.
- Do not add APIs that accept model-emitted joint arrays on `ArmController`.
- Continuous screen **watch** must stay local-only (`configs/capture.yaml`).

## Capture / OS

- Default provider: `stub` (CI-safe).
- Real grab: `mss` optional extra; macOS Screen Recording, Windows capture consent, Linux Wayland portals.

## Suggested local models

- **8GB:** `qwen3-vl:4b` (+ optional `qwen2.5:1.5b` text router)
- **16GB:** `qwen3-vl:8b`

## Do not

- Require GPU/API keys for unit tests or `jarvis smoke`.
- Stream full-desktop frames to cloud by default.
- Bypass `SafetyGate` for “just testing” live motion.
