/* global pywebview */

const messagesEl = document.getElementById("messages");
const inputEl = document.getElementById("input");
const statusLine = document.getElementById("status-line");
const chipStatus = document.getElementById("chip-status");
const btnSend = document.getElementById("btn-send");
const btnMic = document.getElementById("btn-mic");
const btnCollapse = document.getElementById("btn-collapse");
const btnUpdate = document.getElementById("btn-update");
const updateConfirm = document.getElementById("update-confirm");
const updateConfirmMsg = document.getElementById("update-confirm-msg");
const btnUpdateCancel = document.getElementById("btn-update-cancel");
const btnUpdateYes = document.getElementById("btn-update-yes");
const chip = document.getElementById("app-chip");

let bridgeReady = false;
let turnBusy = false;
let updateBusy = false;
let listenBusy = false;
let pendingSpeak = "";
let bootStarted = false;
let bootInteractive = false;
let bootAnimDone = false;
let bootBridgeDone = false;
let pendingTurnText = null;
let turnUnlockTimer = null;
const CLICK_DEBOUNCE_MS = 280;
const BOOT_MIN_MS = 2200;
let lastSendAt = 0;
let lastUpdateAt = 0;
let lastMicAt = 0;

const bootOverlay = document.getElementById("boot-overlay");
const bootLine = document.getElementById("boot-line");
const BOOT_LINES = [
  "Initializing systems…",
  "Calibrating optics…",
  "Linking local router…",
  "Systems online",
];

function setBootLine(text) {
  if (bootLine) bootLine.textContent = text;
}

function finishBootOverlay() {
  if (bootInteractive) return;
  if (!bootAnimDone || !bootBridgeDone) return;
  bootInteractive = true;
  setBootLine("Systems online");
  if (bootOverlay) {
    bootOverlay.classList.add("boot-done");
    bootOverlay.setAttribute("aria-busy", "false");
  }
  document.body.classList.remove("booting");
  try {
    inputEl.focus();
  } catch (e) {
    /* ignore */
  }
}

function startBootSequence() {
  const t0 = Date.now();
  let step = 0;
  setBootLine(BOOT_LINES[0]);
  const tick = setInterval(() => {
    step += 1;
    if (step < BOOT_LINES.length) {
      setBootLine(BOOT_LINES[step]);
    }
    if (step >= BOOT_LINES.length - 1) {
      clearInterval(tick);
    }
  }, 520);
  const remain = () => Math.max(0, BOOT_MIN_MS - (Date.now() - t0));
  setTimeout(() => {
    bootAnimDone = true;
    finishBootOverlay();
  }, remain() || BOOT_MIN_MS);
}

/** Guard: ignore HUD actions until boot overlay dismisses (proof of life). */
function requireInteractive() {
  return bootInteractive;
}

startBootSequence();

function hideUpdateConfirm() {
  updateConfirm.hidden = true;
}

function showUpdateConfirm(message) {
  updateConfirmMsg.textContent =
    message || "Local changes present. Update anyway? (never force-resets your files)";
  updateConfirm.hidden = false;
}

function setStatus(text) {
  const t = text || "Idle";
  statusLine.textContent = t;
  chipStatus.textContent = t;
}

function setTurnControlsDisabled(disabled) {
  btnSend.disabled = disabled;
  btnMic.disabled = disabled || updateBusy;
}

function setUpdateDisabled(disabled) {
  btnUpdate.disabled = disabled;
}

window.jarvisOnStatus = function jarvisOnStatus(text) {
  setStatus(text);
};

function addMessage(role, text) {
  const el = document.createElement("div");
  el.className = `msg ${role}`;
  el.textContent = text;
  messagesEl.appendChild(el);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function api() {
  return window.pywebview && window.pywebview.api;
}

async function waitApi(timeoutMs = 12000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const bridge = api();
    if (bridge) {
      try {
        if (typeof bridge.ping === "function") {
          await bridge.ping();
        }
        bridgeReady = true;
        return bridge;
      } catch (err) {
        // API object present but not ready yet — keep polling.
      }
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return api();
}

function speakLineFromReply(reply) {
  const lines = String(reply || "")
    .split("\n")
    .filter(Boolean);
  return (
    lines.find(
      (l) =>
        !l.startsWith("You said:") &&
        !l.startsWith("Lane:") &&
        !l.startsWith("Capture:") &&
        !l.startsWith("Note:")
    ) || lines.slice(0, 2).join(". ")
  );
}

async function speakSafe(text) {
  const bridge = api();
  if (!bridge || !text) return;
  try {
    if (typeof bridge.speak_async === "function") {
      await bridge.speak_async(String(text).slice(0, 400));
      return;
    }
    await bridge.speak(String(text).slice(0, 400));
  } catch (err) {
    /* non-fatal */
  }
}

function clearTurnUnlockTimer() {
  if (turnUnlockTimer) {
    clearTimeout(turnUnlockTimer);
    turnUnlockTimer = null;
  }
}

function finishTurn(result) {
  clearTurnUnlockTimer();
  const queued = pendingTurnText;
  pendingTurnText = null;
  turnBusy = false;
  setTurnControlsDisabled(updateBusy);
  if (result) {
    if (result.status) setStatus(result.status);
    if (result.reply) {
      addMessage("jarvis", result.reply);
      pendingSpeak = speakLineFromReply(result.reply);
      speakSafe(pendingSpeak).finally(() => {
        setStatus((result && result.status) || "Idle");
      });
    } else {
      setStatus((result && result.status) || "Idle");
    }
  }
  // Drain one-slot queue after the active turn completes.
  if (queued !== null && queued !== undefined && !updateBusy) {
    sendTurn(queued, { fromQueue: true });
  }
}

window.jarvisBridgeReady = function jarvisBridgeReady() {
  bridgeReady = true;
  const input = document.getElementById("input");
  if (input) {
    try {
      input.focus();
    } catch (e) {
      /* ignore */
    }
  }
};

window.jarvisOnTurn = function jarvisOnTurn(result) {
  finishTurn(result);
};

window.jarvisOnListen = function jarvisOnListen(result) {
  listenBusy = false;
  setTurnControlsDisabled(turnBusy || updateBusy);
  if (!result) {
    setStatus("Idle");
    return;
  }
  if (result.stub) {
    addMessage(
      "jarvis",
      result.message ||
        'Mic unavailable. Install with: pip install -e ".[windows]" then restart HUD — or type instead.'
    );
    setStatus("Idle");
    return;
  }
  if (result.text) {
    inputEl.value = result.text;
    sendTurn(result.text);
    return;
  }
  if (result.message) {
    addMessage("jarvis", result.message);
  }
  setStatus("Idle");
};

window.jarvisOnLaunchUpdate = function jarvisOnLaunchUpdate(launch) {
  if (!launch || launch.skipped) return;
  if (launch.restarting) {
    updateBusy = true;
    setUpdateDisabled(true);
    addMessage("jarvis", launch.message || "Applying update and restarting…");
    return;
  }
  if (launch.behind) {
    addMessage(
      "jarvis",
      (launch.message || "Update available from GitHub.") +
        (launch.dirty || launch.needs_confirm
          ? " Tap ↻ and confirm — local changes will not be force-reset."
          : " Tap ↻ to pull + reinstall.")
    );
    if (launch.status) setStatus(launch.status);
  }
};

window.jarvisOnUpdateCheck = function jarvisOnUpdateCheck(checked) {
  if (checked && checked.status) setStatus(checked.status);
  if (!checked || !checked.ok) {
    updateBusy = false;
    setUpdateDisabled(false);
    addMessage("jarvis", (checked && checked.message) || "Update check failed.");
    setTimeout(() => setStatus("Idle"), 2000);
    return;
  }
  if (!checked.behind) {
    updateBusy = false;
    setUpdateDisabled(false);
    addMessage("jarvis", checked.message || "Already up to date.");
    setTimeout(() => setStatus("Idle"), 1600);
    return;
  }
  if (checked.needs_confirm || checked.dirty) {
    // Stay in update flow until Yes/Cancel — keep ↻ disabled except confirm UI.
    showUpdateConfirm(checked.message);
    return;
  }
  // Keep updateBusy + button disabled across check → apply (no re-entrancy gap).
  runUpdate(false);
};

window.jarvisOnUpdateApply = function jarvisOnUpdateApply(result) {
  if (result && result.status) setStatus(result.status);
  if (result && result.needs_confirm) {
    showUpdateConfirm(result.message);
    return;
  }
  if (result && result.message) {
    addMessage("jarvis", result.message);
  }
  if (result && result.restarting) {
    addMessage("jarvis", "Restarting HUD with the new build…");
    return;
  }
  updateBusy = false;
  setUpdateDisabled(false);
  setTurnControlsDisabled(turnBusy);
  if (!result || !result.behind) {
    setTimeout(() => setStatus("Idle"), 1600);
  }
};

async function sendTurn(text, opts) {
  if (!requireInteractive() && !(opts && opts.fromQueue)) return;
  const fromQueue = opts && opts.fromQueue;
  const bridge = await waitApi();
  if (!bridge) {
    addMessage(
      "jarvis",
      "Bridge offline — close this window and re-open via the Desktop JARVIS icon (or `jarvis ui`)."
    );
    return;
  }
  if (updateBusy) {
    // One-slot queue while Update runs — do not start capture mid-pull.
    pendingTurnText = text || "";
    addMessage("jarvis", "Update in progress — your message will run after it finishes.");
    return;
  }
  if (turnBusy) {
    pendingTurnText = text || "";
    return;
  }
  turnBusy = true;
  if (text && !fromQueue) addMessage("user", text);
  if (text && fromQueue) addMessage("user", text);
  setTurnControlsDisabled(true);
  setStatus("Watching…");
  try {
    if (typeof bridge.run_smoke_turn_async === "function") {
      const accepted = await bridge.run_smoke_turn_async(text || "");
      if (accepted && accepted.accepted === false) {
        turnBusy = false;
        setTurnControlsDisabled(updateBusy);
        setStatus("Idle");
        addMessage("jarvis", (accepted && accepted.message) || "Busy — try again.");
        return;
      }
      clearTurnUnlockTimer();
      turnUnlockTimer = setTimeout(() => {
        if (turnBusy) {
          finishTurn({
            ok: false,
            reply: "Timed out waiting for describe — try again.",
            status: "Idle",
          });
        }
      }, 180000);
      return;
    }
    const result = await bridge.run_smoke_turn(text || "");
    finishTurn(result);
  } catch (err) {
    turnBusy = false;
    setTurnControlsDisabled(updateBusy);
    setStatus("Idle");
    addMessage("jarvis", `Error: ${err}`);
  }
}

function onSend(ev) {
  if (ev) {
    try {
      ev.preventDefault();
      ev.stopPropagation();
    } catch (e) {
      /* ignore */
    }
  }
  if (!requireInteractive()) return;
  const now = Date.now();
  if (now - lastSendAt < CLICK_DEBOUNCE_MS) return;
  lastSendAt = now;
  const text = inputEl.value.trim();
  inputEl.value = "";
  sendTurn(text);
}

btnSend.addEventListener("click", onSend);

inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    onSend(e);
  }
});

btnMic.addEventListener("click", async (ev) => {
  try {
    ev.preventDefault();
  } catch (e) {
    /* ignore */
  }
  if (!requireInteractive()) return;
  const now = Date.now();
  if (now - lastMicAt < CLICK_DEBOUNCE_MS) return;
  lastMicAt = now;
  if (turnBusy || updateBusy || listenBusy) return;
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — re-open via Desktop JARVIS icon.");
    return;
  }
  listenBusy = true;
  setTurnControlsDisabled(true);
  setStatus("Listening…");
  try {
    if (typeof bridge.listen_async === "function") {
      const accepted = await bridge.listen_async();
      if (accepted && accepted.accepted === false) {
        listenBusy = false;
        setTurnControlsDisabled(turnBusy || updateBusy);
        setStatus("Idle");
        addMessage("jarvis", (accepted && accepted.message) || "Busy — try again.");
      }
      return;
    }
    const result = await bridge.listen();
    window.jarvisOnListen(result);
  } catch (err) {
    listenBusy = false;
    setTurnControlsDisabled(turnBusy || updateBusy);
    setStatus("Idle");
    addMessage("jarvis", `Mic error: ${err}`);
  }
});

btnCollapse.addEventListener("click", async (ev) => {
  try {
    ev.preventDefault();
  } catch (e) {
    /* ignore */
  }
  if (!requireInteractive()) return;
  document.body.classList.add("chip-mode");
  const bridge = await waitApi();
  if (bridge) await bridge.collapse();
});

chip.addEventListener("click", async () => {
  document.body.classList.remove("chip-mode");
  const bridge = await waitApi();
  if (bridge) await bridge.expand();
});

async function runUpdate(confirmDirty) {
  const bridge = await waitApi();
  if (!bridge) {
    updateBusy = false;
    setUpdateDisabled(false);
    addMessage("jarvis", "Bridge offline — cannot update.");
    return;
  }
  hideUpdateConfirm();
  updateBusy = true;
  setUpdateDisabled(true);
  setTurnControlsDisabled(true);
  setStatus("Updating…");
  try {
    if (typeof bridge.apply_updates_async === "function") {
      const accepted = await bridge.apply_updates_async(Boolean(confirmDirty));
      if (accepted && accepted.accepted === false) {
        updateBusy = false;
        setUpdateDisabled(false);
        setTurnControlsDisabled(turnBusy);
        setStatus("Idle");
        addMessage("jarvis", (accepted && accepted.message) || "Update already in progress");
      }
      return;
    }
    const result = await bridge.apply_updates(Boolean(confirmDirty));
    window.jarvisOnUpdateApply(result);
  } catch (err) {
    updateBusy = false;
    setUpdateDisabled(false);
    setTurnControlsDisabled(turnBusy);
    setStatus("Idle");
    addMessage("jarvis", `Update error: ${err}`);
  }
}

btnUpdate.addEventListener("click", async (ev) => {
  try {
    ev.preventDefault();
  } catch (e) {
    /* ignore */
  }
  if (!requireInteractive()) return;
  const now = Date.now();
  if (now - lastUpdateAt < CLICK_DEBOUNCE_MS) return;
  lastUpdateAt = now;
  if (updateBusy) return;
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — run via Desktop shortcut or `jarvis ui`.");
    return;
  }
  hideUpdateConfirm();
  updateBusy = true;
  setUpdateDisabled(true);
  setTurnControlsDisabled(true);
  setStatus("Checking updates…");
  try {
    if (typeof bridge.check_for_updates_async === "function") {
      const accepted = await bridge.check_for_updates_async();
      if (accepted && accepted.accepted === false) {
        updateBusy = false;
        setUpdateDisabled(false);
        setTurnControlsDisabled(turnBusy);
        setStatus("Idle");
        addMessage("jarvis", (accepted && accepted.message) || "Update already in progress");
      }
      return;
    }
    const checked = await bridge.check_for_updates();
    window.jarvisOnUpdateCheck(checked);
  } catch (err) {
    updateBusy = false;
    setUpdateDisabled(false);
    setTurnControlsDisabled(turnBusy);
    setStatus("Idle");
    addMessage("jarvis", `Update check error: ${err}`);
  }
});

btnUpdateCancel.addEventListener("click", () => {
  hideUpdateConfirm();
  updateBusy = false;
  setUpdateDisabled(false);
  setTurnControlsDisabled(turnBusy);
  setStatus("Idle");
});

btnUpdateYes.addEventListener("click", () => {
  if (updateBusy === false) {
    updateBusy = true;
  }
  setUpdateDisabled(true);
  runUpdate(true);
});

async function bootHud() {
  if (bootStarted) return;
  bootStarted = true;
  const bridge = await waitApi();
  if (!bridge) {
    bootStarted = false;
    // Still release overlay so the offline message is reachable.
    bootBridgeDone = true;
    finishBootOverlay();
    addMessage(
      "jarvis",
      "Bridge not ready. Close and re-open via the Desktop JARVIS icon. If it keeps failing, check out\\jarvis-ui.log."
    );
    return;
  }
  try {
    const status = await bridge.get_status();
    setStatus(status);
  } catch (err) {
    setStatus("Idle");
  }
  addMessage(
    "jarvis",
    "Online. Ask “what's on screen?” for a real capture + local VLM (Vulkan) or clear outsource note.\nTap ↻ to update from GitHub."
  );
  bootBridgeDone = true;
  finishBootOverlay();
  try {
    if (typeof bridge.on_launch_update_check_async === "function") {
      await bridge.on_launch_update_check_async();
      return;
    }
    const launch = await bridge.on_launch_update_check();
    window.jarvisOnLaunchUpdate(launch);
  } catch (err) {
    // Non-fatal: HUD still works offline / without git remote.
  }
}

window.addEventListener("pywebviewready", () => {
  bootHud();
});

// Also boot if the event already fired / late script load under http_server.
setTimeout(() => {
  if (!bridgeReady && api()) {
    bootHud();
  }
}, 400);

// Fallback greeting if opened outside pywebview (browser preview)
if (!window.pywebview) {
  bootBridgeDone = true;
  finishBootOverlay();
  addMessage(
    "jarvis",
    "Preview mode. Launch with `jarvis ui` for always-on-top + stub routing."
  );
}
