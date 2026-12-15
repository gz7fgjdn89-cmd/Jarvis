# Architecture (Phase 1)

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

Desktop path (Windows type/click):
  HUD phrase → parse_desktop_intent → DesktopSafetyGate → pyautogui / stub
  (dry_run + require_confirm in configs/safety.yaml desktop:)
```

See plan: project store `plans/jarvis-feasibility.plan.md`.
