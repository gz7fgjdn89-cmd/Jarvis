# Jarvis Phase 3 — sandboxed virtual desktop
# Ubuntu + XFCE + Xvfb + x11vnc + noVNC + Chromium + xdotool/pyautogui deps.
# User watches via localhost noVNC; host Windows mouse is NEVER hijacked.
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    DISPLAY_NUM=99 \
    RESOLUTION=1280x720x24 \
    VNC_PORT=5900 \
    NOVNC_PORT=6080 \
    LANG=C.UTF-8 \
    HOME=/home/jarvis

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        dbus-x11 \
        fonts-dejavu-core \
        gnupg \
        imagemagick \
        libx11-6 \
        libxext6 \
        libxi6 \
        libxtst6 \
        novnc \
        python3 \
        python3-dev \
        python3-pip \
        python3-tk \
        python3-xlib \
        scrot \
        sudo \
        websockify \
        wget \
        x11-utils \
        x11vnc \
        xdotool \
        xfce4 \
        xfce4-terminal \
        xterm \
        xvfb \
    && rm -rf /var/lib/apt/lists/*

# Google Chrome (Ubuntu's chromium-browser is snap-only and unusable here).
RUN wget -q -O /tmp/chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
    && apt-get update \
    && apt-get install -y --no-install-recommends /tmp/chrome.deb \
    && rm -f /tmp/chrome.deb \
    && rm -rf /var/lib/apt/lists/*

# Chrome in Docker needs --no-sandbox; keep "chromium" as the friendly name.
RUN printf '%s\n' '#!/bin/sh' \
      'exec /usr/bin/google-chrome-stable --no-sandbox --disable-dev-shm-usage --disable-gpu --disable-session-crashed-bubble --hide-crash-restore-bubble --no-first-run --no-default-browser-check "$@"' \
      >/usr/local/bin/chromium \
    && printf '%s\n' '#!/bin/sh' \
      'exec /usr/bin/google-chrome-stable --no-sandbox --disable-dev-shm-usage --disable-gpu --disable-session-crashed-bubble --hide-crash-restore-bubble --no-first-run --no-default-browser-check "$@"' \
      >/usr/local/bin/google-chrome \
    && chmod +x /usr/local/bin/chromium /usr/local/bin/google-chrome

# pyautogui + deps inside the VM (host controller uses xdotool via docker exec by default).
RUN pip3 install --no-cache-dir \
        "pillow>=10.0" \
        "pyautogui>=0.9.54" \
        "python-xlib>=0.33"

# Workspace user (X session still runs as root — typical for VNC desktop images).
RUN useradd -m -s /bin/bash -u 1000 jarvis \
    && echo "jarvis ALL=(ALL) NOPASSWD:ALL" >/etc/sudoers.d/jarvis \
    && chmod 0440 /etc/sudoers.d/jarvis \
    && mkdir -p /home/jarvis/out /home/jarvis/.config \
    && chown -R jarvis:jarvis /home/jarvis

COPY start.sh /usr/local/bin/jarvis-sandbox-start
# Strip CRLF if the Windows checkout / build context rewrote the script
# (shebang "bash\r" → exit 127 → Restarting → noVNC ERR_EMPTY_RESPONSE).
RUN sed -i 's/\r$//' /usr/local/bin/jarvis-sandbox-start \
    && chmod +x /usr/local/bin/jarvis-sandbox-start

WORKDIR /home/jarvis

EXPOSE 5900 6080

HEALTHCHECK --interval=15s --timeout=5s --start-period=25s --retries=3 \
    CMD xdpyinfo -display :99 >/dev/null 2>&1 || exit 1

CMD ["/usr/local/bin/jarvis-sandbox-start"]
