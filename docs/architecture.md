# Architecture (Phase 1–3)

```text
Trigger → CaptureProvider → ContextPacket
                ↓
        RoutingOrchestrator (local-first policy)
           ↙         ↓          ↘
     LocalVLM    GrokRouter   Specialists
                ↓
           AuditLog / out/

Arm path (stub now):
  SkillCommand → SafetyGate → SimulatedArm (+ KinematicsAdapter)

Host desktop path (legacy, gated):
  HUD phrase → parse_desktop_intent → DesktopSafetyGate → pyautogui / stub
  (dry_run + require_confirm in configs/safety.yaml desktop:)

Sandbox desktop path (Phase 3 — default for GUI):
  HUD/CLI task → local Qwen2.5-7B decides sandbox vs chat/search
    → DesktopAgent goal loop (invent steps: Chrome, search, read, report)
    → auto-start VmController if down → screenshot / xdotool / Chromium
  sandbox_vm: Ubuntu + XFCE + Xvfb + x11vnc + noVNC + Chromium
  Watch: http://127.0.0.1:6080/vnc.html — host mouse never hijacked
```

Lasting memory (local facts, not transcripts):
  HUD/CLI turn → MemoryStore.relevant → inject into BrainOrchestrator prompt
  Windows file: %LOCALAPPDATA%\Jarvis\memory.json  (see docs/memory.md)

See plan: project store `plans/jarvis-feasibility.plan.md`. Docs: `docs/sandbox-vm.md`.
