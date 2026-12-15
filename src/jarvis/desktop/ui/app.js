/* global pywebview */

const messagesEl = document.getElementById("messages");
const inputEl = document.getElementById("input");
const statusLine = document.getElementById("status-line");
const chipStatus = document.getElementById("chip-status");
const btnSend = document.getElementById("btn-send");
const btnMic = document.getElementById("btn-mic");
const btnCollapse = document.getElementById("btn-collapse");
const chip = document.getElementById("app-chip");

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

async function waitApi(timeoutMs = 5000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    if (api()) return api();
    await new Promise((r) => setTimeout(r, 50));
  }
  return null;
}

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
  setStatus("Watching desktop…");
  try {
    // Prefer sync path so smoke works even if async evaluate_js is blocked
    const result = await bridge.run_smoke_turn(text || "");
    window.jarvisOnTurn(result);
    if (result && result.reply) {
      await bridge.speak(result.reply.split("\n").slice(0, 2).join(". "));
      setStatus(result.status || "Idle");
    }
  } catch (err) {
    btnSend.disabled = false;
    btnMic.disabled = false;
    setStatus("Idle");
    addMessage("jarvis", `Error: ${err}`);
  }
}

btnSend.addEventListener("click", () => {
  const text = inputEl.value.trim();
  inputEl.value = "";
  sendTurn(text);
});

inputEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    btnSend.click();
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

window.addEventListener("pywebviewready", async () => {
  const bridge = await waitApi();
  if (!bridge) return;
  const status = await bridge.get_status();
  setStatus(status);
  addMessage(
    "jarvis",
    "Online. British TTS + window capture when configured.\nTry: “watch desktop” or “ask grok about this” — or tap the mic."
  );
});

// Fallback greeting if opened outside pywebview (browser preview)
if (!window.pywebview) {
  addMessage(
    "jarvis",
    "Preview mode. Launch with `jarvis ui` for always-on-top + stub routing."
  );
}
