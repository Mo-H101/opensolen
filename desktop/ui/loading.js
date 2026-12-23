const startedAt = Date.now();
const SLOW_THRESHOLD_MS = 20000;

function invoke(cmd, args) {
  if (window.__TAURI__ && window.__TAURI__.core) {
    return window.__TAURI__.core.invoke(cmd, args || {});
  }
  return Promise.reject(new Error("Tauri runtime unavailable"));
}

function applyServiceState(key, info) {
  if (!info) return;
  const dot = document.getElementById("dot-" + key);
  const label = document.getElementById("state-" + key);
  if (!dot || !label) return;
  const state = (info.state || "starting").toLowerCase();
  dot.className = "dot " + state;
  label.textContent = info.detail || state;
}

function renderStatus(status) {
  if (!status) return;
  applyServiceState("freellmapi", status.freellmapi);
  applyServiceState("backend", status.backend);

  const banner = document.getElementById("warning-banner");
  const subtitle = document.getElementById("status-subtitle");
  const actions = document.getElementById("slow-actions");

  if (status.warning) {
    banner.textContent = status.warning;
    banner.className = "banner warn";
  } else if (status.error) {
    banner.textContent = status.error;
    banner.className = "banner err";
    actions.classList.add("visible");
  } else {
    banner.className = "banner";
    banner.textContent = "";
  }

  if (status.backend_ready) {
    subtitle.textContent = "Connected! Opening OpenSolen...";
    return;
  }

  const elapsed = Date.now() - startedAt;
  if (elapsed >= SLOW_THRESHOLD_MS) {
    subtitle.textContent =
      "Startup is taking longer than expected. You can retry or inspect logs.";
    actions.classList.add("visible");
  }
}

async function pollStatus() {
  try {
    const status = await invoke("get_startup_status");
    renderStatus(status);
  } catch (_err) {
    // Ignore transient IPC errors while navigating
  }
}

document.getElementById("btn-retry").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const subtitle = document.getElementById("status-subtitle");
  btn.disabled = true;
  subtitle.textContent = "Restarting OpenSolen services...";
  try {
    await invoke("retry_services");
  } catch (_err) {
    // Handled via next status poll
  } finally {
    setTimeout(() => {
      btn.disabled = false;
    }, 2000);
  }
});

const openLogs = () => {
  invoke("open_logs_folder").catch(() => {});
};
document.getElementById("btn-logs").addEventListener("click", openLogs);
document.getElementById("btn-footer-logs").addEventListener("click", openLogs);

if (window.__TAURI__ && window.__TAURI__.event) {
  window.__TAURI__.event.listen("opensolen-startup-status", (event) => {
    renderStatus(event.payload);
  });
}

pollStatus();
setInterval(pollStatus, 750);
