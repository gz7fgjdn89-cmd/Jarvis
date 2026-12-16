# sandbox_vm — Phase 3 sandboxed virtual desktop

Docker + **Xvfb** + **XFCE** + **x11vnc** + **noVNC** + **Chromium** + **xdotool** / **pyautogui**.

Jarvis drives a *virtual* mouse and keyboard inside this container. Your **Windows host mouse and screen are never hijacked**. Watch Jarvis work in a browser tab (or minimize it).

## Windows (Docker Desktop + WSL2)

1. Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with the **WSL2** backend.
2. Ensure Docker is running (whale icon in the tray).
3. From the Jarvis repo:

```powershell
cd C:\path\to\Jarvis\sandbox_vm
docker compose up -d --build
```

4. Open the virtual desktop: [http://127.0.0.1:6080/vnc.html](http://127.0.0.1:6080/vnc.html)  
   (Connect with the default settings — no VNC password in this Phase 3 image.)
5. From another PowerShell (repo venv activated):

```powershell
jarvis sandbox status
jarvis sandbox screenshot
jarvis sandbox click 640 360
jarvis sandbox type "hello from jarvis"
# Natural phrases also work:
jarvis desktop "type hello in sandbox"
```

6. Stop:

```powershell
cd C:\path\to\Jarvis\sandbox_vm
docker compose down
# or:
jarvis sandbox stop
```

### Ports

| Port | Service |
|------|---------|
| `6080` | noVNC (preferred view) |
| `5900` | raw VNC (optional) |

Configured in `config/permissions.yaml` → `sandbox_vm.novnc_url`.

### Screenshots / downloads

Compose mounts `../out/sandbox` → `/home/jarvis/out` inside the container. Host screenshots from `jarvis sandbox screenshot` land under `out/sandbox/` by default.

## What the controller does

`jarvis.tools.vm_controller.VmController` talks to the container via `docker` / `docker compose` on the host:

| Method | Action inside VM |
|--------|------------------|
| `start()` / `stop()` | `docker compose up -d --build` / `down` |
| `status()` | container running? display up? noVNC URL |
| `screenshot()` | `scrot` / ImageMagick on `:99`, copied to host |
| `click(x, y)` | `xdotool mousemove + click` on `:99` |
| `type_text(text)` | `xdotool type` on `:99` |

No host `pyautogui` calls — host desktop automation stays on the legacy `jarvis desktop` path (dry-run + confirm).

## HUD

Phrases that mention **sandbox** / **virtual desktop** / **in the vm** route type/click to the sandbox instead of the host:

- `type hello in sandbox`
- `click 100 200 in the vm`
- `start sandbox` / `sandbox status`

Host-only type/focus/click remain gated (`configs/safety.yaml` → `desktop.dry_run`).

## Troubleshooting

- **`ERR_EMPTY_RESPONSE` on :6080 / container `Restarting (127)`:** almost always CRLF in `start.sh`. Check with `docker logs jarvis-sandbox` — if you see `/usr/bin/env: 'bash\r': No such file or directory`, rebuild after pulling a commit with `.gitattributes` + Dockerfile `sed` CRLF strip (`docker compose up -d --build --force-recreate`).
- **Build fails fetching Chrome:** check Docker network / proxy; rebuild when online.
- **noVNC blank (page loads, black desktop):** wait ~20s for XFCE; `docker logs jarvis-sandbox`.
- **`jarvis sandbox status` → docker missing:** install Docker Desktop and ensure `docker` is on PATH for the same shell that runs Jarvis.
- **WSL2 memory:** Docker Desktop → Settings → Resources — give ≥2 GB RAM for XFCE + Chrome.
