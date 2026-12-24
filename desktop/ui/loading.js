const startedAt = Date.now();
const SLOW_THRESHOLD_MS = 10000;

function applySavedAppearance() {
  try {
    const savedPalette = window.localStorage.getItem("opensolen.palette");
    if (savedPalette === "doomsday-parchment" || savedPalette === "atelier-clay") {
      document.documentElement.dataset.palette = savedPalette;
    }
    const savedTheme = window.localStorage.getItem("opensolen.theme");
    if (savedTheme === "dark" || savedTheme === "light") {
      document.documentElement.dataset.theme = savedTheme;
    }
  } catch (_err) {
    // Ignore storage restrictions
  }
}

applySavedAppearance();

function invoke(cmd, args) {
  if (window.__TAURI__ && window.__TAURI__.core) {
    return window.__TAURI__.core.invoke(cmd, args || {});
  }
  return Promise.reject(new Error("Tauri runtime unavailable"));
}

function isServiceFailed(info) {
  if (!info || !info.state) return false;
  const state = String(info.state).toLowerCase();
  return state === "failed" || state === "error";
}

function showFallback(message, isError) {
  const fallback = document.getElementById("diagnostic-fallback");
  const msgEl = document.getElementById("fallback-message");
  if (!fallback || !msgEl) return;
  msgEl.textContent = message;
  msgEl.classList.toggle("is-error", Boolean(isError));
  fallback.hidden = false;
}

function hideFallback() {
  const fallback = document.getElementById("diagnostic-fallback");
  if (fallback) {
    fallback.hidden = true;
  }
}

function renderStatus(status) {
  if (!status) return;

  if (status.backend_ready) {
    hideFallback();
    return;
  }

  const backendFailed = isServiceFailed(status.backend);
  const routerFailed = isServiceFailed(status.freellmapi);

  if (status.error || backendFailed || routerFailed) {
    const detail =
      status.error ||
      (backendFailed && status.backend && status.backend.detail) ||
      (routerFailed && status.freellmapi && status.freellmapi.detail) ||
      "OpenSolen could not finish starting.";
    showFallback(detail, true);
    return;
  }

  const elapsed = Date.now() - startedAt;
  if (elapsed >= SLOW_THRESHOLD_MS) {
    showFallback(
      status.warning || "Startup is taking longer than expected.",
      false
    );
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

const retryBtn = document.getElementById("btn-retry");
if (retryBtn) {
  retryBtn.addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    showFallback("Retrying startup...", false);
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
}

const logsBtn = document.getElementById("btn-logs");
if (logsBtn) {
  logsBtn.addEventListener("click", () => {
    invoke("open_logs_folder").catch(() => {});
  });
}

if (window.__TAURI__ && window.__TAURI__.event) {
  window.__TAURI__.event.listen("opensolen-startup-status", (event) => {
    renderStatus(event.payload);
  });
}

pollStatus();
setInterval(pollStatus, 750);
