# Sandboxed virtual desktop (Phase 3)

GUI automation runs inside a **Docker** Ubuntu desktop (`sandbox_vm/`), not on the Windows host. Watch via **noVNC** at [http://127.0.0.1:6080/vnc.html](http://127.0.0.1:6080/vnc.html). The host mouse is never hijacked.

Full Windows runbook: [`sandbox_vm/README.md`](../sandbox_vm/README.md).

## Quick start (Windows + Docker Desktop / WSL2)

```powershell
cd C:\path\to\Jarvis\sandbox_vm
docker compose up -d --build
# open http://127.0.0.1:6080/vnc.html

jarvis sandbox status
jarvis sandbox screenshot
jarvis sandbox click 640 360
jarvis sandbox type "hello from jarvis"
jarvis desktop "type hello in sandbox"
```

Stop: `docker compose down` or `jarvis sandbox stop`.

## CLI / HUD

| Entry | Behavior |
|-------|----------|
| `jarvis sandbox start\|status\|stop\|screenshot\|click\|type\|open` | Direct VmController |
| `jarvis desktop "… in sandbox"` / `--sandbox` | Routes to VM |
| HUD: `start sandbox`, `type hi in sandbox`, `click 10 20 in the vm` | Sandbox lane |
| HUD: `type hi in chrome` (no sandbox keyword) | Host desktop — still dry-run + confirm |

## Safety

`config/permissions.yaml` → `sandbox_vm.hijack_host_desktop: false` (enforced in `VmController`). Host `configs/safety.yaml` desktop dry-run is unchanged.
