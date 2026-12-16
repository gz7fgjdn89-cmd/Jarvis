#!/usr/bin/env bash
# Entrypoint for the Jarvis sandboxed virtual desktop.
# Starts Xvfb → XFCE → x11vnc → noVNC. Host Windows mouse is never touched.
set -euo pipefail

DISPLAY_NUM="${DISPLAY_NUM:-99}"
export DISPLAY=":${DISPLAY_NUM}"
RESOLUTION="${RESOLUTION:-1280x720x24}"
VNC_PORT="${VNC_PORT:-5900}"
NOVNC_PORT="${NOVNC_PORT:-6080}"
NOVNC_WEB="${NOVNC_WEB:-/usr/share/novnc}"

mkdir -p /tmp/.X11-unix /var/run/dbus /home/jarvis/.config
chmod 1777 /tmp/.X11-unix

# Clean stale X locks from previous runs.
rm -f "/tmp/.X${DISPLAY_NUM}-lock" "/tmp/.X11-unix/X${DISPLAY_NUM}" || true

if command -v dbus-daemon >/dev/null 2>&1; then
  dbus-daemon --system --fork || true
fi

echo "[sandbox] starting Xvfb on ${DISPLAY} (${RESOLUTION})"
Xvfb "${DISPLAY}" -screen 0 "${RESOLUTION}" -ac +extension GLX +render -noreset &
XVFB_PID=$!

# Wait until the display is ready.
for _ in $(seq 1 50); do
  if xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1; then
    break
  fi
  sleep 0.1
done

if ! xdpyinfo -display "${DISPLAY}" >/dev/null 2>&1; then
  echo "[sandbox] Xvfb failed to start" >&2
  exit 1
fi

echo "[sandbox] starting XFCE session"
# Soft fail if a panel component is missing — keep the display alive.
startxfce4 >/tmp/xfce.log 2>&1 &
XFCE_PID=$!
sleep 1

echo "[sandbox] starting x11vnc on :${VNC_PORT}"
x11vnc \
  -display "${DISPLAY}" \
  -forever \
  -shared \
  -rfbport "${VNC_PORT}" \
  -nopw \
  -xkb \
  -ncache 10 \
  -ncache_cr \
  -quiet \
  >/tmp/x11vnc.log 2>&1 &
X11VNC_PID=$!

echo "[sandbox] starting noVNC on :${NOVNC_PORT}"
# Prefer websockify module; fall back to websockify binary.
if python3 -c "import websockify" >/dev/null 2>&1; then
  python3 -m websockify --web="${NOVNC_WEB}" "${NOVNC_PORT}" "localhost:${VNC_PORT}" \
    >/tmp/novnc.log 2>&1 &
else
  websockify --web="${NOVNC_WEB}" "${NOVNC_PORT}" "localhost:${VNC_PORT}" \
    >/tmp/novnc.log 2>&1 &
fi
NOVNC_PID=$!

echo "[sandbox] ready — watch at http://127.0.0.1:${NOVNC_PORT}/vnc.html"
echo "[sandbox] DISPLAY=${DISPLAY} Xvfb=${XVFB_PID} xfce=${XFCE_PID} vnc=${X11VNC_PID} novnc=${NOVNC_PID}"

# Keep the container alive while the virtual display runs.
wait "${XVFB_PID}"
