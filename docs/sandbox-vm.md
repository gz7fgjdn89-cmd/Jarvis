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

The **local Qwen2.5-7B dispatcher** decides whether a request needs the sandboxed desktop. Keyword and phrase lists are not the sandbox router. The user does **not** have to say “use your desktop” or “in sandbox”.

Examples the model may send to the VM: `open chrome`, `browse to https://example.com`, `type "hello" in chrome`, and goals such as `research marketing strategies` or `research the ESP32-S3`. A research goal uses Jarvis `web_search` (SearXNG, then DuckDuckGo HTTP) for destination URLs, dismisses Chrome restore/crash dialogs, then opens those result pages in sandbox Chromium (for example Espressif or DigiKey) and reads them. It does not open `html.duckduckgo.com` and does not solve a bot challenge.

Stays off the sandbox: ordinary chat, a simple text lookup the model judges as Phase 2 web search, and explicit host asks (`what's on my screen?`, `type "hello" on my windows desktop`). Those host phrases are a **safety guard**, not the task router.

If the local model is down, Jarvis does **not** guess the sandbox lane from keywords. Use `jarvis desktop "…"` to force the VM. HUD/`jarvis brain` still never move the Windows mouse.

If the sandbox is down, Jarvis auto-starts Docker compose when Docker is available. If Docker is missing, the reply tells you to start Docker Desktop and how to watch noVNC. The Windows mouse is never used as a fallback.

## CLI / HUD

| Entry | Behavior |
|-------|----------|
| `jarvis sandbox start\|status\|stop\|screenshot\|click\|type\|open` | Direct VmController (click/type/open auto-start if down) |
| `jarvis desktop "…"` (default) | Sandbox agent — see / click / type / browse / report |
| `jarvis desktop --host "…"` | Legacy Windows host path — dry-run + confirm |
| `jarvis brain "open chrome…"` / `jarvis brain "research marketing strategies"` | Local model classifies `desktop` → sandbox agent / goal loop |
| HUD: task the local model sends to the sandbox | Sandbox lane; chip `On sandbox…` / `Starting sandbox…` / `Working n/16…`; tap Details for step, doing, recent actions |
| `jarvis task` / `jarvis brain "how's it going"` | Reads persisted task progress; does not restart the goal |
| HUD: `type hi on my windows desktop` | Host desktop — still dry-run + confirm |

## Safety

`config/permissions.yaml` → `sandbox_vm.hijack_host_desktop: false` (enforced in `VmController`). Host `configs/safety.yaml` desktop dry-run is unchanged.
