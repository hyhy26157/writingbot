(() => {
  const initial = window.__INITIAL_SETTINGS__ || { capture_interval_sec: 5, font_size_pt: 8 };

  const editor = document.getElementById("editor");
  const statusEl = document.getElementById("status");
  const suggestionsEl = document.getElementById("suggestions");

  const toggleCapture = document.getElementById("toggle-capture");
  const toggleAi = document.getElementById("toggle-ai");
  const intervalInput = document.getElementById("setting-interval");
  const aiIntervalInput = document.getElementById("setting-ai-interval");
  const fontSizeInput = document.getElementById("setting-fontsize");
  const saveSettingsBtn = document.getElementById("btn-save-settings");

  const btnH1 = document.getElementById("btn-h1");
  const btnH2 = document.getElementById("btn-h2");
  const btnBold = document.getElementById("btn-bold");
  const btnItalic = document.getElementById("btn-italic");

  const state = {
    documentId: 1,
    captureEnabled: JSON.parse(localStorage.getItem("wb.captureEnabled") || "true"),
    aiEnabled: JSON.parse(localStorage.getItem("wb.aiEnabled") || "false"),
    intervalSec: Number(localStorage.getItem("wb.intervalSec") || initial.capture_interval_sec || 5),
    aiIntervalSec: Number(localStorage.getItem("wb.aiIntervalSec") || initial.suggestion_interval_sec || 300),
    fontSizePt: Number(localStorage.getItem("wb.fontSizePt") || initial.font_size_pt || 8),
    timerId: null,
    aiTimerId: null,
    lastSnapshotId: null,
    lastSavedAt: null,
  };

  const setEditorFontSize = (pt) => {
    document.documentElement.style.setProperty("--editor-font-size", `${pt}pt`);
  };

  const updateToggleState = () => {
    toggleCapture.checked = !!state.captureEnabled;
    toggleAi.checked = !!state.aiEnabled;
    toggleAi.disabled = !state.captureEnabled;
  };

  const setStatus = (text) => {
    statusEl.textContent = text;
  };

  const postJson = async (url, body) => {
    const res = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const t = await res.text();
      throw new Error(`${res.status} ${t}`);
    }
    return res.json();
  };

  const getJson = async (url) => {
    const res = await fetch(url);
    if (!res.ok) {
      const t = await res.text();
      throw new Error(`${res.status} ${t}`);
    }
    return res.json();
  };

  const renderSuggestions = (payload) => {
    const items = (payload && payload.suggestions) || [];
    if (!items.length) {
      suggestionsEl.innerHTML = `<div class="muted">No suggestions.</div>`;
      return;
    }
    suggestionsEl.innerHTML = items
      .map((s) => {
        const meta = `${(s.severity || "info").toUpperCase()} • ${(s.type || "note")}`;
        const msg = (s.message || "").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        return `<div class="suggestion"><div class="meta">${meta}</div><div>${msg}</div></div>`;
      })
      .join("");
  };

  const captureOnce = async () => {
    if (!state.captureEnabled) return;
    const html = editor.innerHTML || "";
    try {
      const out = await postJson("/api/snapshots", { document_id: state.documentId, html });
      const snap = out.snapshot || {};
      state.lastSnapshotId = snap.id || null;
      state.lastSavedAt = new Date().toLocaleTimeString();
      const changed = snap.changed ? "changed" : "unchanged";
      setStatus(`Snapshot #${state.lastSnapshotId} saved (${changed}) at ${state.lastSavedAt}.`);
    } catch (e) {
      setStatus(`Capture failed: ${e.message}`);
    }
  };

  const restartTimer = () => {
    if (state.timerId) window.clearInterval(state.timerId);
    state.timerId = window.setInterval(captureOnce, state.intervalSec * 1000);
  };

  const fetchSuggestionsOnce = async () => {
    if (!state.captureEnabled || !state.aiEnabled) return;
    try {
      const url = `/api/suggestions?keep_last=50&window_sec=${encodeURIComponent(
        state.aiIntervalSec
      )}&max_deltas=500`;
      const sug = await getJson(url);
      if (sug && sug.error) {
        renderSuggestions({
          suggestions: [{ type: "error", severity: "warning", message: sug.message || "Suggestions failed." }],
        });
      } else {
        renderSuggestions(sug);
      }
    } catch (e) {
      renderSuggestions({
        suggestions: [{ type: "error", severity: "warning", message: `AI suggestions failed: ${e.message}` }],
      });
    }
  };

  const restartAiTimer = () => {
    if (state.aiTimerId) window.clearInterval(state.aiTimerId);
    if (!state.captureEnabled || !state.aiEnabled) {
      state.aiTimerId = null;
      return;
    }
    state.aiTimerId = window.setInterval(fetchSuggestionsOnce, state.aiIntervalSec * 1000);
  };

  const exec = (cmd, value = null) => {
    editor.focus();
    document.execCommand(cmd, false, value);
  };

  btnH1.addEventListener("click", () => exec("formatBlock", "h1"));
  btnH2.addEventListener("click", () => exec("formatBlock", "h2"));
  btnBold.addEventListener("click", () => exec("bold"));
  btnItalic.addEventListener("click", () => exec("italic"));

  toggleCapture.addEventListener("change", () => {
    state.captureEnabled = toggleCapture.checked;
    if (!state.captureEnabled) {
      state.aiEnabled = false;
      renderSuggestions({ suggestions: [{ type: "note", severity: "info", message: "Turn on Capture to enable AI suggestions." }] });
    }
    localStorage.setItem("wb.captureEnabled", JSON.stringify(state.captureEnabled));
    localStorage.setItem("wb.aiEnabled", JSON.stringify(state.aiEnabled));
    updateToggleState();
    restartAiTimer();
  });

  toggleAi.addEventListener("change", () => {
    if (!state.captureEnabled) {
      toggleAi.checked = false;
      return;
    }
    state.aiEnabled = toggleAi.checked;
    localStorage.setItem("wb.aiEnabled", JSON.stringify(state.aiEnabled));
    if (!state.aiEnabled) {
      renderSuggestions({ suggestions: [{ type: "note", severity: "info", message: "AI suggestions are off." }] });
      restartAiTimer();
      return;
    }
    restartAiTimer();
    fetchSuggestionsOnce();
  });

  saveSettingsBtn.addEventListener("click", async () => {
    const intervalSec = Number(intervalInput.value || 5);
    const aiIntervalSec = Number(aiIntervalInput.value || 300);
    const fontSizePt = Number(fontSizeInput.value || 8);
    try {
      const out = await postJson("/api/settings", {
        document_id: state.documentId,
        capture_interval_sec: intervalSec,
        suggestion_interval_sec: aiIntervalSec,
        font_size_pt: fontSizePt,
      });
      state.intervalSec = Number(out.settings.capture_interval_sec || intervalSec);
      state.aiIntervalSec = Number(out.settings.suggestion_interval_sec || aiIntervalSec);
      state.fontSizePt = Number(out.settings.font_size_pt || fontSizePt);
      localStorage.setItem("wb.intervalSec", String(state.intervalSec));
      localStorage.setItem("wb.aiIntervalSec", String(state.aiIntervalSec));
      localStorage.setItem("wb.fontSizePt", String(state.fontSizePt));
      intervalInput.value = String(state.intervalSec);
      aiIntervalInput.value = String(state.aiIntervalSec);
      fontSizeInput.value = String(state.fontSizePt);
      setEditorFontSize(state.fontSizePt);
      restartTimer();
      restartAiTimer();
      setStatus(`Settings saved. Capturing every ${state.intervalSec}s.`);
    } catch (e) {
      setStatus(`Save settings failed: ${e.message}`);
    }
  });

  intervalInput.value = String(state.intervalSec);
  aiIntervalInput.value = String(state.aiIntervalSec);
  fontSizeInput.value = String(state.fontSizePt);
  setEditorFontSize(state.fontSizePt);
  updateToggleState();
  restartTimer();
  restartAiTimer();
  setStatus(`Ready. Capturing every ${state.intervalSec}s when Capture is on.`);

  window.setTimeout(() => {
    captureOnce();
  }, 250);
})();
