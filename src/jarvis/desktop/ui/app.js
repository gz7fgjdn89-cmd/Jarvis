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

let bridgeReady = false;

function api() {
  return window.pywebview && window.pywebview.api;
}

async function waitApi(timeoutMs = 8000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const bridge = api();
    if (bridge) {
      try {
        // Prove js_api round-trip (not just that the object exists).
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
  btnSend.disabled = false;
  btnMic.disabled = false;
  if (!result) return;
  if (result.status) setStatus(result.status);
  if (result.reply) {
    addMessage("jarvis", result.reply);
  }
};

async function sendTurn(text) {
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — run via `jarvis ui` (pywebview).");
    return;
  }
  if (text) addMessage("user", text);
  btnSend.disabled = true;
  btnMic.disabled = true;
  setStatus("Watching…");
  try {
    // Prefer sync path so smoke works even if async evaluate_js is blocked
    const result = await bridge.run_smoke_turn(text || "");
    window.jarvisOnTurn(result);
    if (result && result.reply) {
      // Speak the description, not the "You said" / lane meta lines when possible.
      const lines = result.reply.split("\n").filter(Boolean);
      const speakLine =
        lines.find((l) => !l.startsWith("You said:") && !l.startsWith("Lane:") && !l.startsWith("Capture:") && !l.startsWith("Note:")) ||
        lines.slice(0, 2).join(". ");
      await bridge.speak(String(speakLine).slice(0, 400));
      setStatus(result.status || "Idle");
    }
  } catch (err) {
    btnSend.disabled = false;
    btnMic.disabled = false;
    setStatus("Idle");
    addMessage("jarvis", `Error: ${err}`);
  }
}

function onSend() {
  const text = inputEl.value.trim();
  inputEl.value = "";
  sendTurn(text);
}

btnSend.addEventListener("click", onSend);

inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    onSend();
  }
});

btnMic.addEventListener("click", async () => {
  const bridge = await waitApi();
  if (!bridge) return;
  setStatus("Listening…");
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
});

btnCollapse.addEventListener("click", async () => {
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
    const result = await bridge.apply_updates(Boolean(confirmDirty));
    if (result && result.status) setStatus(result.status);
    if (result && result.needs_confirm && !confirmDirty) {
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
  } catch (err) {
    btnUpdate.disabled = false;
    setStatus("Idle");
    addMessage("jarvis", `Update error: ${err}`);
  }
}

btnUpdate.addEventListener("click", async () => {
  const bridge = await waitApi();
  if (!bridge) {
    addMessage("jarvis", "Bridge offline — run via Desktop shortcut or `jarvis ui`.");
    return;
  }
  hideUpdateConfirm();
  btnUpdate.disabled = true;
  setStatus("Checking updates…");
  try {
    const checked = await bridge.check_for_updates();
    if (checked && checked.status) setStatus(checked.status);
    if (!checked || !checked.ok) {
      addMessage("jarvis", (checked && checked.message) || "Update check failed.");
      btnUpdate.disabled = false;
      setTimeout(() => setStatus("Idle"), 2000);
      return;
    }
    if (!checked.behind) {
      addMessage("jarvis", checked.message || "Already up to date.");
      btnUpdate.disabled = false;
      setTimeout(() => setStatus("Idle"), 1600);
      return;
    }
    if (checked.needs_confirm || checked.dirty) {
      showUpdateConfirm(checked.message);
      btnUpdate.disabled = false;
      return;
    }
    await runUpdate(false);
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

window.addEventListener("pywebviewready", async () => {
  const bridge = await waitApi();
  if (!bridge) return;
  const status = await bridge.get_status();
  setStatus(status);
  addMessage(
    "jarvis",
    "Online. Ask “what's on screen?” for a real capture + local VLM (Vulkan) or clear outsource note.\nTap ↻ to update from GitHub."
  );
  try {
    const launch = await bridge.on_launch_update_check();
    if (launch && launch.skipped) return;
    if (launch && launch.restarting) {
      addMessage("jarvis", launch.message || "Applying update and restarting…");
      return;
    }
    if (launch && launch.behind) {
      addMessage(
        "jarvis",
        (launch.message || "Update available from GitHub.") +
          (launch.dirty || launch.needs_confirm
            ? " Tap ↻ and confirm — local changes will not be force-reset."
            : " Tap ↻ to pull + reinstall.")
      );
      if (launch.status) setStatus(launch.status);
    }
  } catch (err) {
    // Non-fatal: HUD still works offline / without git remote.
  }
});

// Fallback greeting if opened outside pywebview (browser preview)
if (!window.pywebview) {
  addMessage(
    "jarvis",
    "Preview mode. Launch with `jarvis ui` for always-on-top + stub routing."
  );
}
