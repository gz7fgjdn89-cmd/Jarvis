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
jarvis desktop "type hello in chrome"
jarvis brain "open https://example.com"
```

Stop: `docker compose down` or `jarvis sandbox stop`.

## Auto-routing

Jarvis decides when a request needs the sandboxed desktop. The user does **not** have to say “use your desktop” or “in sandbox”.

Computer-use examples that route to the VM: `open chrome`, `browse to https://example.com`, `type "hello" in chrome`, `click 640 360`, `what do you see`, `what's on your screen`.

Stays off the sandbox: ordinary chat, Phase 2 `search for …` / `look up … on the web`, and explicit host asks (`what's on my screen?`, `type "hello" on my windows desktop`).

If the sandbox is down, Jarvis auto-starts Docker compose when Docker is available. If Docker is missing, the reply tells you to start Docker Desktop and how to watch noVNC. The Windows mouse is never used as a fallback.

## CLI / HUD

| Entry | Behavior |
|-------|----------|
| `jarvis sandbox start\|status\|stop\|screenshot\|click\|type\|open` | Direct VmController (click/type/open auto-start if down) |
| `jarvis desktop "…"` (default) | Sandbox agent — see / click / type / browse / report |
| `jarvis desktop --host "…"` | Legacy Windows host path — dry-run + confirm |
| `jarvis brain "open chrome…"` | Brain classifies `desktop` → sandbox agent |
| HUD: computer-use without “in sandbox” | Sandbox lane; chip `On sandbox…` / `Starting sandbox…` |
| HUD: `type hi on my windows desktop` | Host desktop — still dry-run + confirm |

## Safety

`config/permissions.yaml` → `sandbox_vm.hijack_host_desktop: false` (enforced in `VmController`). Host `configs/safety.yaml` desktop dry-run is unchanged.
