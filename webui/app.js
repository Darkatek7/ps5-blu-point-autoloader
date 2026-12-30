(() => {
  const $ = (id) => document.getElementById(id);
  const form = $("config-form");
  const logView = $("log-view");
  const errorsEl = $("form-errors");
  const badge = $("status-badge");
  const detail = $("status-detail");
  const llPreview = $("ll-preview");
  let lastSeq = 0;
  let filling = false;

  function showErrors(errors) {
    if (!errors || !errors.length) {
      errorsEl.hidden = true;
      errorsEl.textContent = "";
      return;
    }
    errorsEl.hidden = false;
    errorsEl.textContent = errors.join("\n");
  }

  function setStatus(status) {
    if (!status) return;
    const state = status.state || "stopped";
    badge.className = "badge " + state;
    badge.textContent = state.replace("_", " ");
    const bits = [];
    if (status.pid) bits.push("pid " + status.pid);
    if (status.last_exit_code !== null && status.last_exit_code !== undefined) {
      bits.push("last exit " + status.last_exit_code);
    }
    if (status.last_error) bits.push(status.last_error);
    detail.textContent = bits.join(" · ");
  }

  function fillSelect(select, values, current) {
    const items = [...values];
    if (current && !items.includes(current)) items.unshift(current);
    select.innerHTML = "";
    for (const value of items) {
      const opt = document.createElement("option");
      opt.value = value;
      opt.textContent = value;
      select.appendChild(opt);
    }
    if (current) select.value = current;
  }

  function readForm() {
    return {
      IFACE: $("iface").value.trim(),
      TARGET_IP: $("target-ip").value.trim(),
      FIRMWARE: $("firmware").value.trim(),
      PAYLOAD: $("payload").value.trim(),
      PS5_MAC: $("ps5-mac").value.trim(),
      PS5_LL: $("ps5-ll").value.trim(),
      RETRY_DELAY: $("retry-delay").value.trim(),
      KASLR_SETTLE_US: $("kaslr-settle").value.trim(),
      PAYLOAD_DELAY: $("payload-delay").value.trim(),
      ELFLDR_PORT: $("elfldr-port").value.trim(),
      AUTO_START: $("auto-start").checked ? "1" : "0",
    };
  }

  function applyConfig(meta) {
    filling = true;
    const cfg = meta.config || {};
    fillSelect($("iface"), meta.interfaces || [], cfg.IFACE || meta.preferred_iface);
    fillSelect($("firmware"), meta.firmware || [], cfg.FIRMWARE);
    $("target-ip").value = cfg.TARGET_IP || "";
    $("payload").value = cfg.PAYLOAD || "relapse";
    $("ps5-mac").value = cfg.PS5_MAC || "";
    $("ps5-ll").value = cfg.PS5_LL || meta.derived_ps5_ll || "";
    $("retry-delay").value = cfg.RETRY_DELAY || "";
    $("kaslr-settle").value = cfg.KASLR_SETTLE_US || "";
    $("payload-delay").value = cfg.PAYLOAD_DELAY || "";
    $("elfldr-port").value = cfg.ELFLDR_PORT || "";
    $("auto-start").checked = cfg.AUTO_START === "1" || cfg.AUTO_START === true;
    filling = false;
    updatePreview();
    setStatus(meta.status);
  }

  async function api(path, options) {
    const res = await fetch(path, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const errors = data.errors || (data.error ? [data.error] : ["request failed"]);
      const err = new Error(errors.join("; "));
      err.errors = errors;
      err.data = data;
      throw err;
    }
    return data;
  }

  async function loadMeta() {
    const meta = await api("/api/config");
    applyConfig(meta);
  }

  async function updatePreview() {
    const mac = $("ps5-mac").value.trim();
    if (!mac) {
      llPreview.textContent = "Link-local preview: —";
      return;
    }
    try {
      const data = await api("/api/mac-preview?mac=" + encodeURIComponent(mac));
      llPreview.textContent = data.ps5_ll
        ? "Link-local preview: " + data.ps5_ll
        : "Link-local preview: invalid MAC";
    } catch (err) {
      llPreview.textContent = "Link-local preview: unavailable";
    }
  }

  function logClass(line) {
    if (line.includes('[✓') || line.includes('done:') || line.includes('sent')) return 'log-ok';
    if (line.includes('[-]') || line.includes('[!]') || line.includes('FAILED')) return 'log-err';
    if (line.includes('[+]')) return 'log-good';
    return '';
  }

  function appendLogs(entries) {
    if (!entries || !entries.length) return;
    const auto = $("auto-scroll").checked;
    const atBottom = logView.scrollTop + logView.clientHeight >= logView.scrollHeight - 24;
    for (const item of entries) {
      if (item.seq && item.seq <= lastSeq) continue;
      if (item.seq) lastSeq = item.seq;
      const span = document.createElement('span');
      const cls = logClass(item.line);
      if (cls) span.className = cls;
      span.textContent = item.line + '\n';
      logView.appendChild(span);
    }
    if (auto || atBottom) logView.scrollTop = logView.scrollHeight;
  }

  function connectLogs() {
    const src = new EventSource("/api/logs/stream");
    src.addEventListener("snapshot", (ev) => {
      const data = JSON.parse(ev.data);
      logView.innerHTML = "";
      lastSeq = 0;
      appendLogs(data.logs || []);
      setStatus(data.status);
    });
    src.addEventListener("log", (ev) => {
      appendLogs([JSON.parse(ev.data)]);
    });
    src.addEventListener("status", (ev) => {
      const data = JSON.parse(ev.data);
      setStatus(data.status);
    });
    src.onerror = () => {
      detail.textContent = "log stream reconnecting…";
    };
  }

  async function postAction(path, withConfig) {
    showErrors([]);
    try {
      const body = withConfig ? { config: readForm() } : {};
      const data = await api(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (data.status) setStatus(data.status);
      return data;
    } catch (err) {
      showErrors(err.errors || [err.message]);
      if (err.data && err.data.status) setStatus(err.data.status);
      throw err;
    }
  }

  $("ps5-mac").addEventListener("input", () => {
    if (!filling) updatePreview();
  });

  $("btn-save").addEventListener("click", async () => {
    try {
      await postAction("/api/config", true);
    } catch (_) {}
  });
  $("btn-start").addEventListener("click", async () => {
    try { await postAction("/api/start", true); } catch (_) {}
  });
  $("btn-stop").addEventListener("click", async () => {
    try { await postAction("/api/stop", false); } catch (_) {}
  });
  $("btn-restart").addEventListener("click", async () => {
    try { await postAction("/api/restart", true); } catch (_) {}
  });
  $("btn-save-restart").addEventListener("click", async () => {
    try { await postAction("/api/save-restart", true); } catch (_) {}
  });
  $("btn-dry-run").addEventListener("click", async () => {
    showErrors([]);
    try {
      const data = await api("/api/dry-run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ config: readForm() }),
      });
      $("dry-text").textContent = data.output || "(no output)";
      $("dry-dialog").showModal();
    } catch (err) {
      const output = (err.data && err.data.output) || "";
      showErrors(err.errors || [err.message]);
      $("dry-text").textContent = output || (err.errors || [err.message]).join("\n");
      $("dry-dialog").showModal();
    }
  });
  $("btn-diag").addEventListener("click", async () => {
    showErrors([]);
    $("diag-text").value = "Collecting anonymized diagnostic report… this can take a few seconds.";
    $("diag-dialog").showModal();
    try {
      const data = await api("/api/diagnostics", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      $("diag-text").value = data.report || "";
    } catch (err) {
      $("diag-text").value = (err.errors || [err.message]).join("\n");
    }
  });
  $("btn-copy-diag").addEventListener("click", async () => {
    const text = $("diag-text").value;
    try {
      await navigator.clipboard.writeText(text);
    } catch (_) {
      $("diag-text").select();
      document.execCommand("copy");
    }
  });
  $("btn-clear-logs").addEventListener("click", async () => {
    await api("/api/logs/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    logView.textContent = "";
    lastSeq = 0;
  });

  loadMeta().catch((err) => showErrors([err.message]));
  connectLogs();
  setInterval(() => {
    api("/api/status").then(setStatus).catch(() => {});
  }, 4000);
})();
