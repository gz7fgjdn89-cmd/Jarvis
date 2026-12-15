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
```

See plan: project store `plans/jarvis-feasibility.plan.md`.
