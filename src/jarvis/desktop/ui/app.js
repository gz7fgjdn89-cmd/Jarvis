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
const desktopConfirm = document.getElementById("desktop-confirm");
const desktopConfirmMsg = document.getElementById("desktop-confirm-msg");
const btnDesktopCancel = document.getElementById("btn-desktop-cancel");
const btnDesktopYes = document.getElementById("btn-desktop-yes");
const chip = document.getElementById("app-chip");
const taskProgressEl = document.getElementById("task-progress");
const taskProgressChip = document.getElementById("task-progress-chip");
const taskDetailEl = document.getElementById("task-detail");
const taskGoalEl = document.getElementById("task-goal");
const taskStepEl = document.getElementById("task-step");
const taskDoingEl = document.getElementById("task-doing");
const taskActionsEl = document.getElementById("task-actions");

let bridgeReady = false;
let turnBusy = false;
let updateBusy = false;
let listenBusy = false;
let pendingSpeak = "";
let bootStarted = false;
let bootInteractive = false;
let bootAnimDone = false;
let bootBridgeDone = false;
let analyzingAnnounced = false;
let statusCueAnnounced = "";
let pendingTurnText = null;
let turnUnlockTimer = null;
let bootPollTimer = null;
let speechPrefs = {
  speak_status_cues: true,
  max_spoken_chars: 110,
};
const CLICK_DEBOUNCE_MS = 280;
const BOOT_MIN_MS = 1800;
const BOOT_MAX_MS = 5000;
let lastSendAt = 0;
let lastUpdateAt = 0;
let lastMicAt = 0;
let taskDetailOpen = false;
let lastTaskProgress = null;
let taskPollTimer = null;

// Chip status → brief spoken confirmations (doer cues; full text stays in chat).
const STATUS_SPEAK_CUES = {
  "Searching…": "Searching the web.",
  "Analyzing…": "Analyzing.",
  "Talking to Grok…": "Outsourcing.",
  "On sandbox…": "Using my desktop.",
  "Starting sandbox…": "Starting my desktop.",
  "Working…": "Still working.",
  "Task done": "That task is finished.",
  "Typing…": "Typing.",
  "Acting…": "Acting.",
  "Listening…": "Listening.",
  "Updating…": "Updating.",
  "Checking updates…": "Checking for updates.",
  "Confirm action": "Confirm when ready.",
  "Memory…": "Noted.",
};

const bootOverlay = document.getElementById("boot-overlay");
const bootLine = document.getElementById("boot-line");
const BOOT_LINES = [
  "Initializing systems…",
  "Calibrating optics…",
  "Linking local brain…",
  "Systems online",
];

function setBootLine(text) {
  if (bootLine) bootLine.textContent = text;
}

function focusComposer() {
  try {
    if (inputEl && typeof inputEl.focus === "function") {
      inputEl.focus({ preventScroll: true });
    }
  } catch (e) {
    try {
      inputEl.focus();
    } catch (e2) {
      /* ignore */
    }
  }
}

function notifyBootReady() {
  try {
    const bridge = api();
    if (bridge && typeof bridge.notify_boot_ready === "function") {
      // Fire-and-forget: unlocks Python JS pushes + deferred launch update check.
      Promise.resolve(bridge.notify_boot_ready()).catch(() => {});
    }
  } catch (e) {
    /* ignore */
  }
}

function finishBootOverlay(force) {
  if (bootInteractive) return;
  if (!force && (!bootAnimDone || !bootBridgeDone)) return;
  bootInteractive = true;
  bootAnimDone = true;
  bootBridgeDone = true;
  if (bootPollTimer) {
    clearInterval(bootPollTimer);
    bootPollTimer = null;
  }
  setBootLine("Systems online");
  if (bootOverlay) {
    bootOverlay.classList.add("boot-done");
    bootOverlay.setAttribute("aria-busy", "false");
    // After fade, yank from layout so a stuck opacity cannot block clicks.
    setTimeout(() => {
      try {
        bootOverlay.style.display = "none";
      } catch (e) {
        /* ignore */
      }
    }, 500);
  }
  document.body.classList.remove("booting");
  notifyBootReady();
  // WebView2 from hidden .vbs often needs staggered focus after overlay fade.
  focusComposer();
  setTimeout(focusComposer, 120);
  setTimeout(focusComposer, 450);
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
  const animDelay = Math.max(BOOT_MIN_MS, 1);
  setTimeout(() => {
    bootAnimDone = true;
    finishBootOverlay(false);
  }, animDelay);
  // Absolute failsafe: never leave the HUD non-interactive after open.
  setTimeout(() => {
    if (!bootInteractive) {
      setBootLine("Systems online");
      finishBootOverlay(true);
    }
  }, BOOT_MAX_MS);
}

/** Guard: ignore HUD actions until boot overlay dismisses (proof of life). */
function requireInteractive() {
  return bootInteractive;
}

/** Force-unlock for Python retries / stuck bridge races. */
window.jarvisForceInteractive = function jarvisForceInteractive() {
  finishBootOverlay(true);
};

startBootSequence();

function hideUpdateConfirm() {
  updateConfirm.hidden = true;
}

function showUpdateConfirm(message) {
  hideDesktopConfirm();
  updateConfirmMsg.textContent =
    message || "Local changes present. Update anyway? (never force-resets your files)";
  updateConfirm.hidden = false;
}

function hideDesktopConfirm() {
  if (desktopConfirm) desktopConfirm.hidden = true;
}

function showDesktopConfirm(message) {
  hideUpdateConfirm();
  if (desktopConfirmMsg) {
    desktopConfirmMsg.textContent =
      message || "Run this desktop action live? (never elevates privileges)";
  }
  if (desktopConfirm) desktopConfirm.hidden = false;
}

function setStatus(text) {
  const t = text || "Idle";
  statusLine.textContent = t;
  chipStatus.textContent = t;
}

function setTurnControlsDisabled(disabled) {
  // Keep SEND usable during a long task so "how's it going" can be asked.
  btnSend.disabled = updateBusy ? true : disabled && !turnBusy;
  btnMic.disabled = disabled || updateBusy;
}

function isTaskStatusAsk(text) {
  const t = String(text || "")
    .trim()
    .toLowerCase()
    .replace(/[.?!]+$/g, "");
  if (!t) return false;
  if (/\b(sandbox|vm|docker|container)\b/.test(t) && t.indexOf("status") >= 0) {
    return false;
  }
  return (
    /^(please\s+)?how('s|s| is| are)\s+(it|that|this|things)\s+going$/.test(t) ||
    /^(please\s+)?how('s|s| is)\s+(the\s+)?(task|research|work|progress)\s+going$/.test(t) ||
    /^(please\s+)?how('s|s| is)\s+progress$/.test(t) ||
    /^(please\s+)?what('re| are)\s+you\s+(working\s+on|doing)$/.test(t) ||
    /^(please\s+)?what('s| is)\s+(the\s+)?(current\s+)?(task|status|progress)$/.test(t) ||
    /^(please\s+)?what('s| is)\s+going\s+on$/.test(t) ||
    /^(please\s+)?current\s+(task|progress|status)$/.test(t) ||
    /^(please\s+)?task\s+(status|progress)$/.test(t) ||
    /^(please\s+)?show\s+(me\s+)?(the\s+)?(task\s+)?progress$/.test(t) ||
    /^(please\s+)?are\s+you\s+still\s+(working|busy|on\s+it)$/.test(t) ||
    /^(please\s+)?where\s+are\s+(you|we)\s+(at|up\s+to)$/.test(t) ||
    /^(please\s+)?progress(\s+report)?$/.test(t) ||
    /^(please\s+)?status$/.test(t)
  );
}

function applyTaskProgress(snap) {
  lastTaskProgress = snap || null;
  const active = !!(snap && (snap.active || snap.status === "running"));
  if (taskProgressEl) taskProgressEl.hidden = !active && !taskDetailOpen;
  if (!snap || (!active && !snap.goal)) {
    if (taskDetailEl && !taskDetailOpen) taskDetailEl.hidden = true;
    return;
  }
  if (taskProgressChip) {
    taskProgressChip.textContent = snap.status_line || snap.chip || "Working…";
  }
  if (taskGoalEl) taskGoalEl.textContent = snap.goal || "—";
  if (taskStepEl) {
    let step = snap.current_step || "—";
    if (snap.step_budget > 0 && snap.step_index > 0) {
      step = snap.step_index + "/" + snap.step_budget + " — " + step;
    }
    taskStepEl.textContent = step;
  }
  if (taskDoingEl) taskDoingEl.textContent = snap.doing || "—";
  if (taskActionsEl) {
    taskActionsEl.innerHTML = "";
    const actions = Array.isArray(snap.recent_actions) ? snap.recent_actions : [];
    if (!actions.length) {
      const li = document.createElement("li");
      li.textContent = "No actions yet.";
      taskActionsEl.appendChild(li);
    } else {
      actions.slice(-8).forEach((item) => {
        const li = document.createElement("li");
        li.textContent = String(item);
        taskActionsEl.appendChild(li);
      });
    }
  }
  if (taskDetailEl) taskDetailEl.hidden = !taskDetailOpen;
  if (active && snap.status_line) setStatus(snap.status_line);
}

function toggleTaskDetail() {
  taskDetailOpen = !taskDetailOpen;
  if (taskDetailEl) taskDetailEl.hidden = !taskDetailOpen;
  if (taskProgressEl && (taskDetailOpen || (lastTaskProgress && lastTaskProgress.active))) {
    taskProgressEl.hidden = false;
  }
}

async function refreshTaskProgress() {
  const bridge = api();
  if (!bridge || typeof bridge.get_task_progress !== "function") return null;
  try {
    const snap = await bridge.get_task_progress();
    applyTaskProgress(snap);
    return snap;
  } catch (err) {
    return null;
  }
}

function startTaskPoll() {
  if (taskPollTimer) return;
  taskPollTimer = setInterval(() => {
    refreshTaskProgress();
  }, 800);
}

function stopTaskPoll() {
  if (taskPollTimer) {
    clearInterval(taskPollTimer);
    taskPollTimer = null;
  }
}

async function answerTaskStatus(text) {
  if (text) addMessage("user", text);
  const snap = (await refreshTaskProgress()) || lastTaskProgress;
  const reply =
    (snap && snap.reply) ||
    "I'm idle. No sandbox or goal task is in progress.";
  addMessage("jarvis", reply);
  if (snap && snap.active) {
    setStatus(snap.status_line || snap.chip || "Working…");
  }
}

function setUpdateDisabled(disabled) {
  btnUpdate.disabled = disabled;
}

window.jarvisOnStatus = function jarvisOnStatus(text) {
  const t = text || "Idle";
  setStatus(t);
  // Screen describe path: mirror Analyzing… into chat (TTS via status cue below).
  if (t === "Analyzing…" && !analyzingAnnounced) {
    analyzingAnnounced = true;
    addMessage("jarvis", "Analyzing…");
  }
  if (t === "Idle") {
    analyzingAnnounced = false;
    statusCueAnnounced = "";
  }
  maybeSpeakStatusCue(t);
};

function maybeSpeakStatusCue(status) {
  if (!speechPrefs.speak_status_cues) return;
  const t = status || "";
  let cue = STATUS_SPEAK_CUES[t] || "";
  if (!cue && t.indexOf("Watching") === 0) cue = "Watching.";
  if (!cue && t.indexOf("Working") === 0) cue = "Still working.";
  if (!cue) return;
  // One cue per status value per turn — avoid repeat pushes.
  if (cue === statusCueAnnounced) return;
  statusCueAnnounced = cue;
  speakSafe(cue);
}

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

function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(new Error("timeout"));
    }, ms);
    Promise.resolve(promise).then(
      (value) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve(value);
      },
      (err) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    );
  });
}

async function waitApi(timeoutMs = 12000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const bridge = api();
    if (bridge) {
      try {
        // Bounded ping: a hung js_api round-trip must not stall boot forever.
        if (typeof bridge.ping === "function") {
          await withTimeout(bridge.ping(), 750);
        }
        bridgeReady = true;
        return bridge;
      } catch (err) {
        // API object present but not ready yet — keep polling.
        // If ping itself blocks the UI thread (sync host object), Python
        // jarvisForceInteractive + BOOT_MAX_MS still unlock the overlay.
      }
    }
    await new Promise((r) => setTimeout(r, 50));
  }
  return api();
}

function maxSpokenChars() {
  const n = Number(speechPrefs.max_spoken_chars);
  return Number.isFinite(n) && n >= 24 ? Math.floor(n) : 110;
}

function speakLineFromReply(reply) {
  // Fallback when bridge omits `spoken` — still one short line, never a monologue.
  const lines = String(reply || "")
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .filter(
      (l) =>
        !l.startsWith("You said:") &&
        !l.startsWith("Lane:") &&
        !l.startsWith("Capture:") &&
        !l.startsWith("Note:") &&
        l !== "Analyzing…"
    )
    .map((l) => l.replace(/^[-*•]\s*/, ""));
  if (!lines.length) return "";
  let line = lines[0];
  const cap = maxSpokenChars();
  if (lines.length >= 3 || String(reply || "").length > cap * 2) {
    // Long / multi-bullet replies: nudge to read chat instead of narrating.
    if (line.length > cap) line = "Ready — details in chat.";
  }
  const sentence = line.match(/^[\s\S]{12,}?[.!?…](?:\s|$)/);
  if (sentence) line = sentence[0].trim();
  if (line.length <= cap) return line;
  let cut = line.slice(0, cap - 1).replace(/[,;:\-\s]+$/, "");
  const sp = cut.lastIndexOf(" ");
  if (sp > 24) cut = cut.slice(0, sp);
  return cut + "…";
}

function lineToSpeak(result) {
  if (!result) return "";
  const fromBridge = String(result.spoken || "").trim();
  if (fromBridge) return fromBridge.slice(0, maxSpokenChars() + 8);
  return speakLineFromReply(result.reply);
}

async function speakSafe(text) {
  const bridge = api();
  if (!bridge || !text) return;
  try {
    // Never fall back to sync speak() — edge-tts / SAPI blocks the WebView2 thread.
    if (typeof bridge.speak_async === "function") {
      await bridge.speak_async(String(text).slice(0, maxSpokenChars() + 8));
    }
  } catch (err) {
    /* non-fatal */
  }
}

async function loadSpeechPrefs() {
  try {
    const bridge = api();
    if (!bridge || typeof bridge.speech_prefs !== "function") return;
    const prefs = await bridge.speech_prefs();
    if (prefs && typeof prefs === "object") {
      speechPrefs = {
        speak_status_cues: prefs.speak_status_cues !== false,
        max_spoken_chars: Number(prefs.max_spoken_chars) || 110,
      };
    }
  } catch (err) {
    /* keep defaults */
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
  stopTaskPoll();
  const queued = pendingTurnText;
  pendingTurnText = null;
  turnBusy = false;
  analyzingAnnounced = false;
  setTurnControlsDisabled(updateBusy);
  refreshTaskProgress();
  if (result) {
    if (result.status) setStatus(result.status);
    if (result.needs_confirm && result.desktop_action) {
      addMessage("jarvis", result.reply || result.action_summary || "Confirm desktop action?");
      showDesktopConfirm(result.action_summary || result.reply);
      // Keep composer usable for Cancel/Confirm; do not drain queue yet.
      return;
    }
    if (result.reply) {
      addMessage("jarvis", result.reply);
      // Full reply stays in chat; TTS speaks only a short status/summary line.
      pendingSpeak = lineToSpeak(result);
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

window.jarvisOnDesktopConfirm = function jarvisOnDesktopConfirm(result) {
  hideDesktopConfirm();
  finishTurn(result || { ok: false, reply: "Desktop confirm failed.", status: "Idle" });
};

async function resolveDesktopConfirm(confirm) {
  if (!requireInteractive()) return;
  const bridge = await waitApi();
  if (!bridge) {
    hideDesktopConfirm();
    addMessage("jarvis", "Bridge offline — cannot confirm desktop action.");
    return;
  }
  hideDesktopConfirm();
  turnBusy = true;
  setTurnControlsDisabled(true);
  setStatus(confirm ? "Acting…" : "Idle");
  try {
    if (typeof bridge.confirm_desktop_action_async !== "function") {
      turnBusy = false;
      setTurnControlsDisabled(updateBusy);
      addMessage("jarvis", "Bridge outdated — close HUD and re-open after git pull / pip install.");
      setStatus("Idle");
      return;
    }
    const accepted = await bridge.confirm_desktop_action_async(Boolean(confirm));
    if (accepted && accepted.accepted === false) {
      turnBusy = false;
      setTurnControlsDisabled(updateBusy);
      addMessage("jarvis", (accepted && accepted.message) || "Busy — try again.");
      setStatus("Idle");
    }
  } catch (err) {
    turnBusy = false;
    setTurnControlsDisabled(updateBusy);
    setStatus("Idle");
    addMessage("jarvis", `Error: ${err}`);
  }
}

window.jarvisBridgeReady = function jarvisBridgeReady() {
  bridgeReady = true;
  loadSpeechPrefs();
  // Kick boot if pywebviewready was missed (common under http_server + VBS).
  bootHud();
  focusComposer();
};

window.jarvisOnTurn = function jarvisOnTurn(result) {
  if (result && result.overlay) {
    if (result.reply) addMessage("jarvis", result.reply);
    if (result.task) applyTaskProgress(result.task);
    if (result.status) setStatus(result.status);
    return;
  }
  finishTurn(result);
};

window.jarvisOnTaskProgress = function jarvisOnTaskProgress(snap) {
  applyTaskProgress(snap);
  if (turnBusy) {
    clearTurnUnlockTimer();
    turnUnlockTimer = setTimeout(() => {
      if (turnBusy) {
        finishTurn({
          ok: false,
          reply: "Timed out waiting for Jarvis — try again.",
          status: "Idle",
        });
      }
    }, 180000);
  }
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
  // Status asks read the live task store and never start a new goal.
  if (isTaskStatusAsk(text)) {
    await answerTaskStatus(text);
    return;
  }
  if (turnBusy) {
    pendingTurnText = text || "";
    return;
  }
  turnBusy = true;
  analyzingAnnounced = false;
  if (text && !fromQueue) addMessage("user", text);
  if (text && fromQueue) addMessage("user", text);
  setTurnControlsDisabled(true);
  startTaskPoll();
  // Bridge pushes Thinking… / Searching… / Analyzing… via status callbacks.
  setStatus(text ? "Thinking…" : "Watching…");
  try {
    // Sync run_smoke_turn blocks WebView2 for the whole Ollama/VLM call — never use it.
    if (typeof bridge.run_smoke_turn_async !== "function") {
      turnBusy = false;
      stopTaskPoll();
      setTurnControlsDisabled(updateBusy);
      setStatus("Idle");
      addMessage(
        "jarvis",
        "Bridge outdated — close HUD, git pull, pip install -e \".[windows]\", then re-open."
      );
      return;
    }
    const accepted = await bridge.run_smoke_turn_async(text || "");
    if (accepted && accepted.accepted === false) {
      turnBusy = false;
      stopTaskPoll();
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
          reply: "Timed out waiting for Jarvis — try again.",
          status: "Idle",
        });
      }
    }, 180000);
  } catch (err) {
    turnBusy = false;
    stopTaskPoll();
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
    if (typeof bridge.listen_async !== "function") {
      listenBusy = false;
      setTurnControlsDisabled(turnBusy || updateBusy);
      setStatus("Idle");
      addMessage("jarvis", "Bridge outdated — re-open after git pull / pip install.");
      return;
    }
    const accepted = await bridge.listen_async();
    if (accepted && accepted.accepted === false) {
      listenBusy = false;
      setTurnControlsDisabled(turnBusy || updateBusy);
      setStatus("Idle");
      addMessage("jarvis", (accepted && accepted.message) || "Busy — try again.");
    }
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
    if (typeof bridge.apply_updates_async !== "function") {
      updateBusy = false;
      setUpdateDisabled(false);
      setTurnControlsDisabled(turnBusy);
      setStatus("Idle");
      addMessage("jarvis", "Bridge outdated — re-open after git pull / pip install.");
      return;
    }
    const accepted = await bridge.apply_updates_async(Boolean(confirmDirty));
    if (accepted && accepted.accepted === false) {
      updateBusy = false;
      setUpdateDisabled(false);
      setTurnControlsDisabled(turnBusy);
      setStatus("Idle");
      addMessage("jarvis", (accepted && accepted.message) || "Update already in progress");
    }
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
    if (typeof bridge.check_for_updates_async !== "function") {
      updateBusy = false;
      setUpdateDisabled(false);
      setTurnControlsDisabled(turnBusy);
      setStatus("Idle");
      addMessage("jarvis", "Bridge outdated — re-open after git pull / pip install.");
      return;
    }
    const accepted = await bridge.check_for_updates_async();
    if (accepted && accepted.accepted === false) {
      updateBusy = false;
      setUpdateDisabled(false);
      setTurnControlsDisabled(turnBusy);
      setStatus("Idle");
      addMessage("jarvis", (accepted && accepted.message) || "Update already in progress");
    }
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

if (btnDesktopCancel) {
  btnDesktopCancel.addEventListener("click", () => {
    resolveDesktopConfirm(false);
  });
}
if (btnDesktopYes) {
  btnDesktopYes.addEventListener("click", () => {
    resolveDesktopConfirm(true);
  });
}

if (taskProgressEl) {
  taskProgressEl.addEventListener("click", (ev) => {
    try {
      ev.preventDefault();
    } catch (e) {
      /* ignore */
    }
    toggleTaskDetail();
  });
}
if (statusLine) {
  statusLine.addEventListener("click", () => {
    if (lastTaskProgress && (lastTaskProgress.active || lastTaskProgress.goal)) {
      toggleTaskDetail();
    }
  });
}

async function bootHud() {
  if (bootStarted) return;
  bootStarted = true;
  const bridge = await waitApi(15000);
  if (!bridge) {
    bootStarted = false;
    // Still release overlay so the offline message is reachable.
    bootBridgeDone = true;
    finishBootOverlay(true);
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
  await refreshTaskProgress();
  if (lastTaskProgress && lastTaskProgress.active) startTaskPoll();
  await loadSpeechPrefs();
  addMessage(
    "jarvis",
    "Online. Ask “what's on screen?” for a real capture + local VLM (Vulkan) or clear outsource note.\nTap ↻ to update from GitHub."
  );
  bootBridgeDone = true;
  finishBootOverlay(false);
  focusComposer();
  // Launch update check is scheduled from Python after notify_boot_ready + settle
  // so boot never races git fetch / evaluate_js against WebView2 mid-open.
}

window.addEventListener("pywebviewready", () => {
  bootHud();
});

// Poll for late js_api under http_server — a single 400ms shot was flaky from .vbs.
bootPollTimer = setInterval(() => {
  if (bootInteractive) {
    clearInterval(bootPollTimer);
    bootPollTimer = null;
    return;
  }
  if (!bootStarted && api()) {
    bootHud();
  }
}, 250);

// Fallback greeting if opened outside pywebview (browser preview)
if (!window.pywebview) {
  bootBridgeDone = true;
  bootAnimDone = true;
  finishBootOverlay(true);
  addMessage(
    "jarvis",
    "Preview mode. Launch with `jarvis ui` for always-on-top + stub routing."
  );
}
