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
let pendingSpeak = "";
let bootStarted = false;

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
  turnBusy = false;
  btnSend.disabled = false;
  btnMic.disabled = false;
  if (!result) return;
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
};

window.jarvisOnLaunchUpdate = function jarvisOnLaunchUpdate(launch) {
  if (!launch || launch.skipped) return;
  if (launch.restarting) {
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
  btnUpdate.disabled = false;
  if (checked && checked.status) setStatus(checked.status);
  if (!checked || !checked.ok) {
    addMessage("jarvis", (checked && checked.message) || "Update check failed.");
    setTimeout(() => setStatus("Idle"), 2000);
    return;
  }
  if (!checked.behind) {
    addMessage("jarvis", checked.message || "Already up to date.");
    setTimeout(() => setStatus("Idle"), 1600);
    return;
  }
  if (checked.needs_confirm || checked.dirty) {
    showUpdateConfirm(checked.message);
    return;
  }
  runUpdate(false);
};

window.jarvisOnUpdateApply = function jarvisOnUpdateApply(result) {
  if (result && result.status) setStatus(result.status);
  if (result && result.needs_confirm) {
    showUpdateConfirm(result.message);
    btnUpdate.disabled = false;
    return;
  }
  if (result && result.message) {
    addMessage("jarvis", result.message);
  }
  if (result && result.restarting) {
    addMessage("jarvis", "Restarting HUD with the new build…");
    return;
  }
  btnUpdate.disabled = false;
  if (!result || !result.behind) {
    setTimeout(() => setStatus("Idle"), 1600);
  }
};

async function sendTurn(text) {
  const bridge = await waitApi();
  if (!bridge) {
    addMessage(
      "jarvis",
      "Bridge offline — close this window and re-open via the Desktop JARVIS icon (or `jarvis ui`)."
    );
    return;
  }
  if (turnBusy) return;
  turnBusy = true;
  if (text) addMessage("user", text);
  btnSend.disabled = true;
  btnMic.disabled = true;
  setStatus("Watching…");
  try {
    // Prefer async so capture/VLM cannot freeze WebView2 js_api (Desktop launch).
    if (typeof bridge.run_smoke_turn_async === "function") {
      await bridge.run_smoke_turn_async(text || "");
      // Safety: if evaluate_js callback never arrives, unlock after 3 minutes.
      setTimeout(() => {
        if (turnBusy) {
          turnBusy = false;
          btnSend.disabled = false;
          btnMic.disabled = false;
          setStatus("Idle");
          addMessage("jarvis", "Timed out waiting for describe — try again.");
        }
      }, 180000);
      return;
    }
    const result = await bridge.run_smoke_turn(text || "");
    window.jarvisOnTurn(result);
  } catch (err) {
    turnBusy = false;
    btnSend.disabled = false;
    btnMic.disabled = false;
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
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — re-open via Desktop JARVIS icon.");
    return;
  }
  setStatus("Listening…");
  try {
    const result = await bridge.listen();
    if (result && result.stub) {
      addMessage(
        "jarvis",
        result.message ||
          "Speech-in stub on this machine. Type instead, or install SpeechRecognition + mic access."
      );
      setStatus("Idle");
      return;
    }
    if (result && result.text) {
      inputEl.value = result.text;
      sendTurn(result.text);
    } else {
      setStatus("Idle");
    }
  } catch (err) {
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
    addMessage("jarvis", "Bridge offline — cannot update.");
    return;
  }
  hideUpdateConfirm();
  btnUpdate.disabled = true;
  setStatus("Updating…");
  try {
    if (typeof bridge.apply_updates_async === "function") {
      await bridge.apply_updates_async(Boolean(confirmDirty));
      return;
    }
    const result = await bridge.apply_updates(Boolean(confirmDirty));
    window.jarvisOnUpdateApply(result);
  } catch (err) {
    btnUpdate.disabled = false;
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
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — run via Desktop shortcut or `jarvis ui`.");
    return;
  }
  hideUpdateConfirm();
  btnUpdate.disabled = true;
  setStatus("Checking updates…");
  try {
    if (typeof bridge.check_for_updates_async === "function") {
      await bridge.check_for_updates_async();
      return;
    }
    const checked = await bridge.check_for_updates();
    window.jarvisOnUpdateCheck(checked);
  } catch (err) {
    btnUpdate.disabled = false;
    setStatus("Idle");
    addMessage("jarvis", `Update check error: ${err}`);
  }
});

btnUpdateCancel.addEventListener("click", () => {
  hideUpdateConfirm();
  setStatus("Idle");
});

btnUpdateYes.addEventListener("click", () => {
  runUpdate(true);
});

async function bootHud() {
  if (bootStarted) return;
  bootStarted = true;
  const bridge = await waitApi();
  if (!bridge) {
    bootStarted = false;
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
  addMessage(
    "jarvis",
    "Preview mode. Launch with `jarvis ui` for always-on-top + stub routing."
  );
}
