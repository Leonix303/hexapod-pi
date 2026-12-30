(function () {
  "use strict";

  // ---------------------------------------------------------- elements

  const appEl = document.getElementById("app");
  const sidebarEl = document.getElementById("sidebar");
  const sidebarToggle = document.getElementById("sidebarToggle");
  const sidebarOpen = document.getElementById("sidebarOpen");
  const resizerEl = document.getElementById("resizer");
  const scrollEl = document.getElementById("scroll");
  const messagesEl = document.getElementById("messages");
  const emptyEl = document.getElementById("empty");
  const inputEl = document.getElementById("input");
  const sendBtn = document.getElementById("sendBtn");
  const statusEl = document.getElementById("status");
  const statusText = document.getElementById("statusText");
  const composerEl = document.getElementById("composer");
  const newChatBtn = document.getElementById("newChat");
  const sessionsEl = document.getElementById("sessions");
  const modelBtn = document.getElementById("modelBtn");
  const modelMenu = document.getElementById("modelMenu");
  const modelBtnLabel = modelBtn ? modelBtn.querySelector(".model-label") : null;
  const effortBtn = document.getElementById("effortBtn");
  const effortPanel = document.getElementById("effortPanel");
  const effortBtnLabel = effortBtn ? effortBtn.querySelector(".effort-label") : null;
  const effortTitle = document.getElementById("effortTitle");
  const effortCount = document.getElementById("effortCount");
  const effortFill = document.getElementById("effortFill");
  const effortTicks = document.getElementById("effortTicks");
  const effortRange = document.getElementById("effortRange");
  const effortDesc = document.getElementById("effortDesc");
  const effortLabels = document.getElementById("effortLabels");
  const slashEl = document.getElementById("slash");
  const slashBtnEl = document.getElementById("slashBtn");
  const topStatsEl = document.getElementById("topStats");
  const micBtn = document.getElementById("micBtn");
  const composerHintEl = document.getElementById("composerHint");
  const logoTemplate = document.getElementById("logo-template");

  const BUILTINS = [
    { name: "new", desc: "Neue Session starten", takesArg: false },
    { name: "sessions", desc: "Alte Sessions stehen links in der Sidebar", takesArg: false },
    { name: "model", desc: "Modell wechseln: /model <name>", takesArg: true },
    { name: "think", desc: "Thinking-Level setzen: /think low", takesArg: true },
    { name: "stop", desc: "Aktuellen Lauf stoppen", takesArg: false }
  ];

  const CURATED_CHAT_COMMANDS = [
    { name: "help", desc: "Befehle anzeigen", takesArg: false },
    { name: "compact", desc: "Kontext komprimieren", takesArg: false },
    { name: "stats", desc: "Statistik anzeigen", takesArg: false },
    { name: "clear", desc: "Verlauf leeren", takesArg: false },
    { name: "export_html", desc: "Chat als HTML exportieren", takesArg: false },
    { name: "bash", desc: "Befehl ausführen: /bash <Kommando>", takesArg: true },
    { name: "skill:hexapod", desc: "Hexapod-Skill starten", takesArg: false }
  ];

  const FALLBACK_COMMANDS = BUILTINS.concat(CURATED_CHAT_COMMANDS);

  const TOOL_LABELS = {
    bash: "Führt Befehl aus",
    write: "Schreibt Datei",
    edit: "Schreibt Datei",
    read: "Liest Datei",
    grep: "Sucht",
    find: "Sucht",
    ls: "Sucht",
    task: "Startet Subagent",
    subagent: "Startet Subagent"
  };
  const DETAIL_KEYS = ["path", "file_path", "command", "file", "pattern"];

  const REASONING_EFFORT_KEY = "pi.reasoning.effort";
  const EFFORT_LABELS = {
    off: "Aus",
    minimal: "Minimal",
    low: "Niedrig",
    medium: "Mittel",
    high: "Hoch",
    xhigh: "Maximal",
    max: "Maximal"
  };
  const LEGACY_EFFORT_LABELS = ["Minimal", "Niedrig", "Mittel", "Hoch", "Maximal"];
  const EFFORT_DESCRIPTIONS = {
    off: "Kein zusätzliches Nachdenken.",
    minimal: "Kurz und direkt, kaum Zusatzzeit.",
    low: "Ein paar Schritte vorausdenken.",
    medium: "Ausgewogen zwischen Tempo und Tiefe.",
    high: "Mehr Zeit für schwierige Aufgaben.",
    xhigh: "Maximale Denktiefe für komplexe Probleme.",
    max: "Maximale Denktiefe für komplexe Probleme."
  };
  const LEGACY_EFFORT_DESCRIPTIONS = [
    "Kurz und direkt, kaum Zusatzzeit.",
    "Ein paar Schritte vorausdenken.",
    "Ausgewogen zwischen Tempo und Tiefe.",
    "Mehr Zeit für schwierige Aufgaben.",
    "Maximale Denktiefe für komplexe Probleme."
  ];

  const SIDEBAR_WIDTH_KEY = "pi.sidebar.width";
  const SIDEBAR_COLLAPSED_KEY = "pi.sidebar.collapsed";
  const SIDEBAR_DEFAULT_WIDTH = 216;
  const SIDEBAR_MIN_WIDTH = 160;
  const SIDEBAR_MAX_WIDTH = 380;

  const MOBILE_QUERY = window.matchMedia("(max-width: 860px)");

  const ACTIVITY_TICK_MS = 1000;
  const ACTIVITY_RESULT_MS = 1200;

  let busy = false;
  let activeBubble = null;     // assistant bubble that receives deltas
  let runningTools = [];       // [{ name, line, resultEl }]
  let pinned = true;           // stick to bottom while near bottom
  const rawTexts = new WeakMap(); // bubble element -> raw markdown text

  let models = [];
  let levels = [];
  let chatCommands = [];
  let state = { model: null, thinkingLevel: null, sessionFile: "", sessionId: "", sessionName: "" };
  let effortRestored = false;  // stored reasoning effort applied once
  let restoringEffort = false;
  let effortLockUntil = 0;  // ignore stale state events briefly after restore
  let effortBeforeDrag = null;
  let slashItems = [];
  let slashIndex = 0;
  let jumpBtn = null;
  let openPopoverKind = null;
  let toolResultSeq = 0;

  // ---------------------------------------------------------- helpers

  function setStatus(next, text) {
    statusEl.dataset.state = next;
    statusText.textContent = text;
  }

  function isNearBottom() {
    return scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight < 80;
  }

  function scrollToBottom() {
    scrollEl.scrollTop = scrollEl.scrollHeight;
    pinned = true;
    if (jumpBtn) jumpBtn.hidden = true;
  }

  function append(node) {
    const stick = pinned || isNearBottom();
    messagesEl.appendChild(node);
    keepActivityLast();
    if (stick) scrollToBottom();
  }

  function row(className, child) {
    const el = document.createElement("div");
    el.className = className;
    if (child) el.appendChild(child);
    return el;
  }

  function fallbackCopy(text) {
    try {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      const ok = document.execCommand("copy");
      document.body.removeChild(area);
      return ok;
    } catch (err) {
      return false;
    }
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function" && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () { return true; }, function () {
        return fallbackCopy(text);
      });
    }
    return Promise.resolve(fallbackCopy(text));
  }

  function decorateCodeBlocks(bubble) {
    const pres = bubble.querySelectorAll("pre.md-pre");
    Array.prototype.forEach.call(pres, function (pre) {
      const parent = pre.parentNode;
      if (parent && parent.classList && parent.classList.contains("code-wrap")) return;
      const wrap = document.createElement("div");
      wrap.className = "code-wrap";
      if (parent) parent.insertBefore(wrap, pre);
      wrap.appendChild(pre);

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "code-copy";
      btn.textContent = "Kopieren";
      btn.setAttribute("aria-label", "Code kopieren");
      btn.addEventListener("click", function (event) {
        event.stopPropagation();
        const codeEl = pre.querySelector("code");
        const text = (codeEl || pre).textContent || "";
        copyText(text).then(function (ok) {
          btn.textContent = ok ? "Kopiert" : "Fehler";
          btn.classList.toggle("copied", Boolean(ok));
          clearTimeout(btn._copyTimer);
          btn._copyTimer = setTimeout(function () {
            btn.textContent = "Kopieren";
            btn.classList.remove("copied");
          }, 1200);
        });
      });
      wrap.appendChild(btn);
    });
  }

  function setBotContent(bubble, raw) {
    rawTexts.set(bubble, raw);
    const html = typeof window.renderMarkdown === "function" ? window.renderMarkdown(raw) : null;
    if (typeof html === "string") {
      bubble.innerHTML = html;
      decorateCodeBlocks(bubble);
    } else {
      bubble.textContent = raw;
    }
  }

  function messageRow(role, bubble) {
    const body = document.createElement("div");
    body.className = "turn-body";
    const label = document.createElement("span");
    label.className = "turn-role";
    label.textContent = role === "user" ? "Du" : "pi";
    body.appendChild(label);
    body.appendChild(bubble);
    return row("row " + role, body);
  }

  function addUserMessage(text) {
    const bubble = document.createElement("div");
    bubble.className = "bubble user";
    bubble.textContent = text;
    append(messageRow("user", bubble));
    emptyEl.hidden = true;
  }

  function addBotMessage(text) {
    const bubble = document.createElement("div");
    bubble.className = "bubble bot";
    setBotContent(bubble, text);
    append(messageRow("bot", bubble));
    emptyEl.hidden = true;
  }

  function addSystemLine(text) {
    const el = document.createElement("span");
    el.className = "sys-text";
    el.textContent = text;
    emptyEl.hidden = true;
    append(row("row sys", el));
  }

  function ensureBubble() {
    if (!activeBubble) {
      activeBubble = document.createElement("div");
      activeBubble.className = "bubble bot";
      append(messageRow("bot", activeBubble));
      emptyEl.hidden = true;
    }
    return activeBubble;
  }

  function formatArgs(args) {
    if (!args || typeof args !== "object") return "";
    const text = Object.keys(args).map(function (key) {
      const value = args[key];
      const shown = value !== null && typeof value === "object" ? JSON.stringify(value) : String(value);
      return key + "=" + shown;
    }).join(", ");
    return text.length > 48 ? text.slice(0, 47) + "…" : text;
  }

  function formatToolArgs(args) {
    if (!args || typeof args !== "object") return "";
    const keys = ["command", "cmd", "path", "file_path", "file", "pattern", "query"];
    for (let i = 0; i < keys.length; i++) {
      const value = args[keys[i]];
      if (typeof value === "string" && value.trim()) {
        const clean = value.replace(/\s+/g, " ").trim();
        return clean.length > 120 ? clean.slice(0, 119).trimEnd() + "…" : clean;
      }
    }
    return formatArgs(args);
  }

  async function postJson(path, body) {
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
      const data = await response.json().catch(function () { return {}; });
      return {
        ok: response.ok && data.ok !== false,
        error: data.error || "",
        message: data.message || ""
      };
    } catch (err) {
      return { ok: false, error: "Server nicht erreichbar." };
    }
  }

  // ---------------------------------------------------------- activity row

  let activityRow = null;
  let activityTextEl = null;
  let activityTimer = null;
  let activityResultTimer = null;
  let pendingBusyTimer = null;
  let activityMode = null;       // "thinking" | "tool" | "result"
  let activityLabel = "";        // tool label (with detail) or result text
  let activityPhaseStart = 0;    // ms timestamp when the current phase started
  let activityLastSecs = -1;     // last rendered second, for smooth updates

  function friendlyToolLabel(name) {
    if (name.indexOf("hexapod_") === 0) return name;
    return TOOL_LABELS[name] || name;
  }

  function shortenDetail(value) {
    const text = String(value).replace(/\s+/g, " ").trim();
    if (text.length <= 40) return text;
    return text.slice(0, 39).replace(/\s+$/, "") + "…";
  }

  function describeTool(name, args) {
    const base = friendlyToolLabel(name);
    if (name.indexOf("hexapod_") === 0) return base + " läuft…";
    if (!args || typeof args !== "object") return base;
    for (let i = 0; i < DETAIL_KEYS.length; i++) {
      const key = DETAIL_KEYS[i];
      const value = args[key];
      if (value === undefined || value === null || typeof value === "object") continue;
      const detail = shortenDetail(value);
      if (!detail) continue;
      return base + (key === "command" ? ": " : " ") + detail;
    }
    return base;
  }

  function keepActivityLast() {
    if (activityRow && activityRow.parentNode === messagesEl && messagesEl.lastChild !== activityRow) {
      messagesEl.appendChild(activityRow);
    }
  }

  function ensureActivityRow() {
    if (activityRow) return activityRow;

    const el = document.createElement("div");
    el.className = "row activity-row";

    if (logoTemplate) {
      const logoFragment = logoTemplate.content.cloneNode(true);
      const logoSvg = logoFragment.querySelector(".pi-logo");
      if (logoSvg) logoSvg.classList.add("activity-logo");
      el.appendChild(logoFragment);
    }

    activityTextEl = document.createElement("span");
    activityTextEl.className = "activity-text";
    el.appendChild(activityTextEl);

    activityRow = el;
    messagesEl.appendChild(el);
    if (pinned || isNearBottom()) scrollToBottom();
    return el;
  }

  function setActivityText(text) {
    if (!activityTextEl) return;
    if (activityTextEl.textContent === text) return;
    activityTextEl.textContent = text;
    if (pinned) scrollToBottom();
  }

  function ensureActivityTimer() {
    if (activityTimer === null) {
      activityTimer = setInterval(tickActivity, ACTIVITY_TICK_MS);
    }
  }

  function tickActivity() {
    if (!busy || !activityTextEl) return;
    if (activityMode !== "thinking" && activityMode !== "tool") return;
    const secs = Math.floor((Date.now() - activityPhaseStart) / 1000);
    if (secs === activityLastSecs) return;
    activityLastSecs = secs;
    if (activityMode === "thinking") {
      setActivityText("Denkt nach " + secs + " s");
    } else {
      setActivityText(activityLabel + " " + secs + " s");
    }
  }

  function startThinkingPhase() {
    clearTimeout(activityResultTimer);
    activityResultTimer = null;
    ensureActivityRow();
    activityMode = "thinking";
    activityLabel = "";
    activityPhaseStart = Date.now();
    activityLastSecs = 0;
    setActivityText("Denkt nach 0 s");
    keepActivityLast();
    ensureActivityTimer();
  }

  function startToolPhase(name, args) {
    clearTimeout(activityResultTimer);
    activityResultTimer = null;
    ensureActivityRow();
    activityMode = "tool";
    activityLabel = describeTool(name, args);
    activityPhaseStart = Date.now();
    activityLastSecs = 0;
    setActivityText(activityLabel + " 0 s");
    keepActivityLast();
    ensureActivityTimer();
  }

  function finishToolPhase(name, ok) {
    if (!busy) return;
    clearTimeout(activityResultTimer);
    activityResultTimer = null;
    ensureActivityRow();
    activityMode = "result";
    activityLabel = friendlyToolLabel(name) + (ok ? " fertig" : " fehlgeschlagen");
    activityLastSecs = -1;
    setActivityText(activityLabel);
    keepActivityLast();
    activityResultTimer = setTimeout(function () {
      activityResultTimer = null;
      if (busy) startThinkingPhase();
      else resetActivity();
    }, ACTIVITY_RESULT_MS);
  }

  function resetActivity() {
    if (activityTimer !== null) {
      clearInterval(activityTimer);
      activityTimer = null;
    }
    clearTimeout(activityResultTimer);
    activityResultTimer = null;
    if (activityRow && activityRow.parentNode) {
      activityRow.parentNode.removeChild(activityRow);
    }
    activityRow = null;
    activityTextEl = null;
    activityMode = null;
    activityLabel = "";
    activityPhaseStart = 0;
    activityLastSecs = -1;
  }

  function setBusy(next) {
    if (busy === next) return;
    busy = next;
    clearTimeout(pendingBusyTimer);
    pendingBusyTimer = null;
    sendBtn.title = busy ? "Stopp" : "Senden";
    sendBtn.setAttribute("aria-label", busy ? "Stopp" : "Senden");
    sendBtn.classList.toggle("stop", busy);
    sendBtn.type = busy ? "button" : "submit";
    if (busy) {
      startThinkingPhase();
    } else {
      activeBubble = null;
      resetActivity();
    }
  }

  // ---------------------------------------------------------- tools

  function toolRow(name, argsText) {
    const wrap = document.createElement("div");
    wrap.className = "tool-wrap";

    const line = document.createElement("button");
    line.type = "button";
    line.className = "tool-line";

    const dot = document.createElement("span");
    dot.className = "tool-dot";
    dot.setAttribute("aria-hidden", "true");

    const nameEl = document.createElement("span");
    nameEl.className = "tool-name";
    nameEl.textContent = name || "tool";

    const argsEl = document.createElement("span");
    argsEl.className = "tool-args";
    argsEl.textContent = argsText || "";
    if (argsText) argsEl.title = argsText;
    else argsEl.hidden = true;

    const stateEl = document.createElement("span");
    stateEl.className = "tool-state";
    stateEl.textContent = "läuft…";

    const chevron = document.createElement("span");
    chevron.className = "tool-chevron";
    chevron.setAttribute("aria-hidden", "true");
    chevron.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10l5 5 5-5"/></svg>';

    line.appendChild(dot);
    line.appendChild(nameEl);
    line.appendChild(argsEl);
    line.appendChild(stateEl);
    line.appendChild(chevron);

    const resultEl = document.createElement("div");
    resultEl.className = "tool-result";
    resultEl.id = "tool-result-" + (++toolResultSeq);
    const pre = document.createElement("pre");
    pre.className = "tool-output";
    const codeEl = document.createElement("code");
    pre.appendChild(codeEl);
    resultEl.appendChild(pre);

    line.setAttribute("aria-controls", resultEl.id);
    line.setAttribute("aria-expanded", "false");

    line.addEventListener("click", function () {
      if (!resultEl.textContent) return;
      const open = resultEl.classList.toggle("open");
      line.setAttribute("aria-expanded", String(open));
      line.title = open ? "Ausgabe ausblenden" : "Ausgabe anzeigen";
    });

    wrap.appendChild(line);
    wrap.appendChild(resultEl);
    append(row("row tool", wrap));
    return { name: name, line: line, resultEl: resultEl, codeEl: codeEl, stateEl: stateEl, nameEl: nameEl };
  }

  function finishTool(entry, name, ok, result) {
    entry.line.classList.add(ok ? "ok" : "err");
    entry.stateEl.textContent = ok ? "fertig" : "fehlgeschlagen";
    if (result) {
      entry.codeEl.textContent = result;
      entry.line.classList.add("has-result");
      entry.line.title = "Ausgabe anzeigen";
      if (!ok) {
        entry.resultEl.classList.add("open");
        entry.line.setAttribute("aria-expanded", "true");
        entry.line.title = "Ausgabe ausblenden";
      }
    }
  }

  function toolStart(name, args) {
    activeBubble = null;
    const entry = toolRow(name, formatToolArgs(args));
    runningTools.push(entry);
    startToolPhase(name, args);
  }

  function toolEnd(name, ok, result) {
    let index = -1;
    for (let i = 0; i < runningTools.length; i++) {
      if (runningTools[i].name === name) { index = i; break; }
    }
    const entry = index >= 0 ? runningTools.splice(index, 1)[0] : null;
    if (entry) finishTool(entry, name, ok, result);
    activeBubble = null;
    finishToolPhase(name, ok);
  }

  // ---------------------------------------------------------- history + sessions

  function clearMessages() {
    Array.prototype.slice.call(messagesEl.children).forEach(function (child) {
      if (child !== emptyEl && child !== activityRow) messagesEl.removeChild(child);
    });
    activeBubble = null;
    runningTools = [];
  }

  function renderHistory(messages) {
    clearMessages();
    (messages || []).forEach(function (item) {
      if (item.role === "user") {
        addUserMessage(item.text || "");
      } else if (item.role === "assistant") {
        addBotMessage(item.text || "");
      } else if (item.role === "tool") {
        const entry = toolRow(item.name || "tool", "");
        finishTool(entry, item.name || "tool", Boolean(item.ok), item.result || "");
      }
    });
    emptyEl.hidden = (messages || []).length > 0;
    scrollToBottom();
  }

  function formatDate(seconds) {
    const date = new Date(seconds * 1000);
    const pad = function (n) { return n < 10 ? "0" + n : String(n); };
    return pad(date.getDate()) + "." + pad(date.getMonth() + 1) + ". " + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }

  function renderSessions(sessions) {
    sessionsEl.textContent = "";
    const list = sessions || [];
    if (!list.length) {
      const empty = document.createElement("div");
      empty.className = "session-empty";
      empty.textContent = "Keine Sessions";
      sessionsEl.appendChild(empty);
      return;
    }
    list.forEach(function (item) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "session" + (item.current ? " current" : "");
      button.title = item.title || "";
      if (item.current) button.setAttribute("aria-current", "true");

      const title = document.createElement("span");
      title.className = "session-title";
      title.textContent = item.title || "(leer)";

      const meta = document.createElement("span");
      meta.className = "session-meta";
      meta.textContent = formatDate(item.updated) + " · " + item.messages + " Nachrichten";

      button.appendChild(title);
      button.appendChild(meta);
      button.addEventListener("click", function () {
        if (!item.current) switchSession(item.path);
      });
      sessionsEl.appendChild(button);
    });
  }

  async function loadSessions() {
    try {
      const response = await fetch("/api/sessions");
      const data = await response.json();
      if (data.ok) renderSessions(data.sessions);
    } catch (err) {
      /* ignore */
    }
  }

  async function switchSession(path) {
    const result = await postJson("/api/session/switch", { path: path });
    if (!result.ok) {
      addSystemLine(result.error || "Session-Wechsel fehlgeschlagen");
    } else {
      await reapplyStoredEffort();
      closeDrawerOnMobile();
    }
    loadSessions();
  }

  async function newSession() {
    resetActivity();
    const result = await postJson("/api/session/new");
    if (!result.ok) {
      addSystemLine(result.error || "Neue Session fehlgeschlagen");
    } else {
      await reapplyStoredEffort();
      closeDrawerOnMobile();
    }
    loadSessions();
  }

  // ---------------------------------------------------------- model / thinking

  function knownEffort(level) {
    if (typeof level !== "string" || !level) return false;
    const eventLevels = Array.isArray(state && state.thinkingLevels) ? state.thinkingLevels : null;
    if (eventLevels) return eventLevels.indexOf(level) >= 0;
    return levels.indexOf(level) >= 0;
  }

  function effortIndexOf(level) {
    const fromLevels = levels.indexOf(level);
    if (fromLevels >= 0) return fromLevels;
    const eventLevels = Array.isArray(state && state.thinkingLevels) ? state.thinkingLevels : null;
    return eventLevels ? eventLevels.indexOf(level) : -1;
  }

  function effortLevels() {
    return levels.length ? levels : (Array.isArray(state && state.thinkingLevels) ? state.thinkingLevels : []);
  }

  function effortLabelFor(level, index) {
    if (typeof level === "string" && level) {
      const key = level.toLowerCase();
      if (EFFORT_LABELS[key]) return EFFORT_LABELS[key];
      return key.charAt(0).toUpperCase() + key.slice(1);
    }
    return LEGACY_EFFORT_LABELS[index] || "";
  }

  function shortModelName(model) {
    if (!model) return "";
    let id = String(model.id || model.name || "");
    const provider = model.provider ? String(model.provider) : "";
    if (provider && id.indexOf(provider + "/") === 0) {
      id = id.slice(provider.length + 1);
    } else {
      const slash = id.lastIndexOf("/");
      if (slash >= 0 && slash < id.length - 1) id = id.slice(slash + 1);
    }
    return id.length > 20 ? id.slice(0, 20) : id;
  }

  function updateModelLabel() {
    const current = state && state.model;
    const shortName = current ? shortModelName(current) : "";
    if (modelBtnLabel) modelBtnLabel.textContent = shortName || "Modell";
    if (modelMenu) {
      Array.prototype.forEach.call(modelMenu.querySelectorAll(".model-item"), function (item) {
        const active = Boolean(current && current.id === item.dataset.modelId
          && (!current.provider || current.provider === item.dataset.provider));
        item.classList.toggle("selected", active);
        item.setAttribute("aria-selected", String(active));
      });
    }
  }

  function closePopovers(restoreFocus) {
    const trigger = openPopoverKind === "model" ? modelBtn : (openPopoverKind === "effort" ? effortBtn : null);
    if (modelMenu) modelMenu.hidden = true;
    if (effortPanel) effortPanel.hidden = true;
    if (modelBtn) modelBtn.setAttribute("aria-expanded", "false");
    if (effortBtn) effortBtn.setAttribute("aria-expanded", "false");
    openPopoverKind = null;
    if (restoreFocus && trigger) trigger.focus();
  }

  function togglePopover(kind) {
    const isOpen = openPopoverKind === kind;
    closePopovers(false);
    if (isOpen) return;
    openPopoverKind = kind;
    if (kind === "model") {
      modelMenu.hidden = false;
      modelBtn.setAttribute("aria-expanded", "true");
      const first = modelMenu.querySelector(".model-item:not(:disabled)");
      if (first) first.focus();
    } else {
      effortPanel.hidden = false;
      effortBtn.setAttribute("aria-expanded", "true");
      if (effortRange) effortRange.focus();
    }
  }

  function effortDescriptionFor(level, index) {
    if (typeof level === "string" && level) {
      const key = level.toLowerCase();
      if (EFFORT_DESCRIPTIONS[key]) return EFFORT_DESCRIPTIONS[key];
    }
    return LEGACY_EFFORT_DESCRIPTIONS[index] || "";
  }

  async function restoreStoredEffort() {
    if (effortRestored || restoringEffort) return;
    const stored = readStored(REASONING_EFFORT_KEY, "");
    if (!stored || !knownEffort(stored)) return;
    if (!state || typeof state.thinkingLevel !== "string" || !state.thinkingLevel) return;
    effortRestored = true;
    restoringEffort = true;
    try {
      if (stored !== state.thinkingLevel) {
        const result = await postJson("/api/thinking", { level: stored });
        if (!result.ok) {
          refreshMeta();
          return;
        }
      }
      applyEffort(stored);
    } finally {
      restoringEffort = false;
      effortLockUntil = Date.now() + 2000;
    }
  }

  async function reapplyStoredEffort() {
    const stored = readStored(REASONING_EFFORT_KEY, "");
    if (!stored || !knownEffort(stored)) return;
    if (state && state.thinkingLevel === stored) return;
    const result = await postJson("/api/thinking", { level: stored });
    if (!result.ok) return;
    applyEffort(stored, true);
  }

  function syncStoredEffort(level, force) {
    if (typeof level !== "string" || !level) return;
    if (!force && (restoringEffort || Date.now() < effortLockUntil)) return;
    const stored = readStored(REASONING_EFFORT_KEY, "");
    if (!force && !effortRestored && stored) {
      if (!levels.length && !Array.isArray(state && state.thinkingLevels)) return; // wait until levels are loaded
      if (knownEffort(stored) && stored !== level) {
        restoreStoredEffort();
        return;
      }
    }
    effortRestored = true;
    writeStored(REASONING_EFFORT_KEY, level);
  }

  function applyEffort(level, userInitiated, persist) {
    if (typeof level !== "string" || !level) return;
    if (userInitiated) {
      effortRestored = true;
      effortLockUntil = Date.now() + 2000;
    }
    state.thinkingLevel = level;
    const list = effortLevels();
    const foundIndex = effortIndexOf(level);
    const label = foundIndex >= 0 ? effortLabelFor(level, foundIndex) : effortLabelFor(level, 0);
    const index = foundIndex >= 0 ? foundIndex : 0;
    if (effortRange) {
      effortRange.max = String(Math.max(0, list.length - 1));
      effortRange.value = String(index);
      effortRange.setAttribute("aria-valuetext", label);
    }
    if (effortTitle) effortTitle.textContent = label;
    if (effortCount) effortCount.textContent = "Stufe " + (index + 1) + " / " + list.length;
    if (effortFill) effortFill.style.width = (list.length > 1 ? (index / (list.length - 1)) * 100 : 100) + "%";
    if (effortDesc) effortDesc.textContent = effortDescriptionFor(level, index);
    if (effortTicks) {
      Array.prototype.forEach.call(effortTicks.children, function (tick, i) {
        tick.classList.toggle("on", i <= index);
        tick.classList.toggle("current", i === index);
      });
    }
    if (effortLabels) {
      Array.prototype.forEach.call(effortLabels.children, function (item, i) {
        item.classList.toggle("on", i <= index);
        item.classList.toggle("current", i === index);
      });
    }
    if (effortBtnLabel) effortBtnLabel.textContent = label;
    if (persist !== false) syncStoredEffort(level, Boolean(userInitiated));
  }

  function applyState(next) {
    state = next || state;
    updateModelLabel();
    if (state.thinkingLevel) {
      const stored = readStored(REASONING_EFFORT_KEY, "");
      if (Date.now() < effortLockUntil && stored && knownEffort(stored) && stored !== state.thinkingLevel) {
        state.thinkingLevel = stored;
      }
      applyEffort(state.thinkingLevel);
    }
  }

  async function selectModel(provider, modelId) {
    const result = await postJson("/api/model", { provider: provider, modelId: modelId });
    if (!result.ok) {
      addSystemLine(result.error || "Modellwechsel fehlgeschlagen");
      refreshMeta();
      return;
    }
    const found = models.find(function (m) {
      return m.provider === provider && m.id === modelId;
    });
    state.model = { provider: provider, id: modelId, name: found ? found.name : undefined };
    updateModelLabel();
    closePopovers(true);
  }

  function renderModels() {
    modelMenu.textContent = "";
    models.forEach(function (model) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "model-item";
      button.dataset.provider = model.provider || "";
      button.dataset.modelId = model.id || "";
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", "false");

      const name = document.createElement("span");
      name.className = "model-name";
      name.textContent = shortModelName(model);

      const provider = document.createElement("span");
      provider.className = "model-provider";
      const fullId = (model.provider ? model.provider + "/" : "") + (model.id || "");
      provider.textContent = fullId.length > 36 ? fullId.slice(0, 35) + "…" : fullId;

      button.appendChild(name);
      button.appendChild(provider);
      button.addEventListener("click", function () {
        selectModel(model.provider, model.id);
      });
      modelMenu.appendChild(button);
    });
    applyState(state);
  }

  function renderLevels() {
    const list = effortLevels();
    effortRange.max = String(Math.max(0, list.length - 1));
    effortTicks.textContent = "";
    if (effortLabels) effortLabels.textContent = "";
    list.forEach(function (level, index) {
      const tick = document.createElement("i");
      tick.style.height = (list.length > 1 ? 30 + (index / (list.length - 1)) * 70 : 70) + "%";
      effortTicks.appendChild(tick);
      if (effortLabels) {
        const item = document.createElement("span");
        item.textContent = effortLabelFor(level, index);
        effortLabels.appendChild(item);
      }
    });
    applyState(state);
  }

  async function refreshMeta() {
    try {
      const [modelsRes, stateRes] = await Promise.all([fetch("/api/models"), fetch("/api/state")]);
      const modelsData = await modelsRes.json();
      const stateData = await stateRes.json();
      if (modelsData.ok) {
        models = modelsData.models || [];
        renderModels();
      }
      if (stateData.ok) {
        levels = stateData.thinkingLevels || [];
        renderLevels();
        applyState(stateData.state);
        syncStoredEffort(state.thinkingLevel);
      }
    } catch (err) {
      /* ignore */
    }
    loadSessions();
  }

  async function loadCommands() {
    try {
      const response = await fetch("/api/commands");
      const data = await response.json();
      if (data.ok && Array.isArray(data.chatCommands) && data.chatCommands.length) {
        chatCommands = data.chatCommands.map(function (c) {
          return {
            name: c.name,
            desc: c.desc || c.description || "",
            takesArg: Boolean(c.takesArg)
          };
        });
      }
    } catch (err) {
      /* ignore */
    }
  }

  // ---------------------------------------------------------- slash menu

  function allCommands() {
    const source = chatCommands.length ? chatCommands : FALLBACK_COMMANDS;
    const items = source.map(function (c) {
      return { name: c.name, desc: c.desc || c.description || "", takesArg: Boolean(c.takesArg) };
    });
    BUILTINS.forEach(function (b) {
      const index = items.findIndex(function (i) { return i.name === b.name; });
      if (index >= 0) items[index] = { name: b.name, desc: b.desc, takesArg: b.takesArg };
      else items.push({ name: b.name, desc: b.desc, takesArg: b.takesArg });
    });
    return items;
  }

  function updateSlash() {
    const value = inputEl.value;
    if (!value.startsWith("/") || /\s/.test(value)) {
      slashEl.hidden = true;
      slashItems = [];
      inputEl.setAttribute("aria-expanded", "false");
      return;
    }
    const query = value.slice(1).toLowerCase();
    slashItems = allCommands().filter(function (item) {
      return item.name.toLowerCase().startsWith(query);
    });
    slashIndex = 0;
    renderSlash();
  }

  function renderSlash() {
    slashEl.textContent = "";
    if (!slashItems.length) {
      slashEl.hidden = true;
      inputEl.setAttribute("aria-expanded", "false");
      return;
    }
    slashEl.hidden = false;
    inputEl.setAttribute("aria-expanded", "true");
    slashItems.forEach(function (item, index) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "slash-item" + (index === slashIndex ? " active" : "");
      button.setAttribute("role", "option");
      button.setAttribute("aria-selected", String(index === slashIndex));

      const name = document.createElement("span");
      name.className = "slash-name";
      name.textContent = "/" + item.name;

      const desc = document.createElement("span");
      desc.className = "slash-desc";
      desc.textContent = item.desc;

      button.appendChild(name);
      button.appendChild(desc);
      button.addEventListener("pointerdown", function (event) {
        event.preventDefault();
        pickSlash(index);
      });
      slashEl.appendChild(button);
    });
  }

  function setSlashIndex(next) {
    if (!slashItems.length) return;
    slashIndex = (next + slashItems.length) % slashItems.length;
    const buttons = slashEl.querySelectorAll(".slash-item");
    Array.prototype.forEach.call(buttons, function (button, index) {
      const active = index === slashIndex;
      button.classList.toggle("active", active);
      button.setAttribute("aria-selected", String(active));
      if (active && typeof button.scrollIntoView === "function") {
        button.scrollIntoView({ block: "nearest" });
      }
    });
  }

  function pickSlash(index) {
    const item = slashItems[index];
    if (!item) return;
    inputEl.value = "/" + item.name + (item.takesArg ? " " : "");
    slashEl.hidden = true;
    slashItems = [];
    inputEl.setAttribute("aria-expanded", "false");
    autoGrow();
    inputEl.focus();
    if (!item.takesArg) sendMessage();
  }

  async function runSlash(text) {
    const trimmed = text.trim();
    const space = trimmed.search(/\s/);
    const command = (space < 0 ? trimmed : trimmed.slice(0, space)).toLowerCase();
    const arg = space < 0 ? "" : trimmed.slice(space).trim();

    if (command === "/new") { await newSession(); return true; }
    if (command === "/stop") { await abortRun(); return true; }
    if (command === "/sessions") {
      addSystemLine("Alte Sessions stehen links in der Sidebar.");
      return true;
    }
    if (command === "/model") {
      if (!arg) {
        addSystemLine("Modelle: " + (models.length
          ? models.map(function (m) { return m.provider + "/" + m.id; }).join(", ")
          : "keine gefunden"));
        return true;
      }
      const query = arg.toLowerCase();
      const found = models.find(function (m) {
        return (m.provider + "/" + m.id).toLowerCase().indexOf(query) >= 0
          || m.id.toLowerCase().indexOf(query) >= 0
          || (m.name || m.id || "").toLowerCase().indexOf(query) >= 0;
      });
      if (!found) {
        addSystemLine("Kein Modell gefunden: " + arg);
        return true;
      }
      const result = await postJson("/api/model", { provider: found.provider, modelId: found.id });
      if (!result.ok) {
        addSystemLine(result.error || "Modellwechsel fehlgeschlagen");
      } else {
        state.model = { provider: found.provider, id: found.id, name: found.name };
        updateModelLabel();
      }
      return true;
    }
    if (command === "/think") {
      if (!arg) {
        addSystemLine("Thinking-Level: " + (levels.length ? levels.join(", ") : "keine"));
        return true;
      }
      const result = await postJson("/api/thinking", { level: arg });
      if (!result.ok) {
        addSystemLine(result.error || "Level abgelehnt");
      } else {
        applyEffort(arg, true);
      }
      return true;
    }
    if (command === "/help") {
      addSystemLine("Befehle: " + allCommands().map(function (c) {
        return "/" + c.name;
      }).join(", "));
      return true;
    }
    const result = await postJson("/api/command", { name: command.slice(1), arg: arg });
    if (command === "/stats") {
      if (result.ok) setTopStats(result.message || "");
      else addSystemLine(result.error || "Statistik nicht verfuegbar");
      return true;
    }
    if (result.ok) {
      addSystemLine(result.message || "Befehl ausgeführt");
    } else {
      addSystemLine(result.error || "Befehl fehlgeschlagen");
    }
    return true;
  }

  // ---------------------------------------------------------- server events

  function setTopStats(message) {
    if (!topStatsEl) return;
    topStatsEl.textContent = String(message || "").replace(/ \| /g, " · ");
  }

  let statsTimer = null;
  async function refreshTopStats() {
    const result = await postJson("/api/command", { name: "stats" });
    if (result && result.ok && result.message) setTopStats(result.message);
  }

  function scheduleTopStats() {
    clearTimeout(statsTimer);
    statsTimer = setTimeout(refreshTopStats, 600);
  }

  function handleEvent(event) {
    switch (event.type) {
      case "ready":
        setStatus("connected", "Verbunden");
        refreshTopStats();
        break;
      case "busy":
        setBusy(Boolean(event.busy));
        if (!event.busy) scheduleTopStats();
        break;
      case "history":
        resetActivity();
        renderHistory(event.messages || []);
        loadSessions();
        scheduleTopStats();
        break;
      case "state":
        applyState(event);
        syncStoredEffort(event.thinkingLevel);
        refreshMeta();
        break;
      case "assistant_delta": {
        const bubble = ensureBubble();
        const raw = (rawTexts.get(bubble) || "") + (event.text || "");
        setBotContent(bubble, raw);
        if (pinned) scrollToBottom();
        break;
      }
      case "assistant_message": {
        const bubble = ensureBubble();
        setBotContent(bubble, event.text || "");
        activeBubble = null;
        if (pinned) scrollToBottom();
        break;
      }
      case "tool_start":
        toolStart(event.name || "tool", event.args || {});
        break;
      case "tool_end":
        toolEnd(event.name || "tool", Boolean(event.ok), event.result || "");
        break;
      case "error":
        addSystemLine(event.message || "Fehler");
        break;
    }
  }

  function connect() {
    const source = new EventSource("/api/events");
    source.onopen = function () {
      setStatus("connected", "Verbunden");
    };
    source.onerror = function () {
      setStatus("disconnected", "Getrennt");
    };
    source.onmessage = function (message) {
      let event;
      try {
        event = JSON.parse(message.data);
      } catch (err) {
        return;
      }
      if (event && typeof event.type === "string") handleEvent(event);
    };
  }

  // ---------------------------------------------------------- voice (whisper.cpp on PC)

  const STT_MAX_SECONDS = 60;
  let micRecording = false;
  let micStarting = false;
  let micCtx = null;
  let micStream = null;
  let micNode = null;
  let micChunks = [];
  let micStartedAt = 0;
  let micTimer = null;

  function setComposerHint(text) {
    if (!composerHintEl) return;
    if (text) {
      composerHintEl.textContent = text;
      composerHintEl.hidden = false;
    } else {
      composerHintEl.textContent = "";
      composerHintEl.hidden = true;
    }
  }

  function updateRecordingHint() {
    const secs = Math.max(0, Math.floor((Date.now() - micStartedAt) / 1000));
    setComposerHint("Höre zu… " + secs + " s");
  }

  function encodeWav16k(chunks, inputRate) {
    let total = 0;
    for (let i = 0; i < chunks.length; i++) total += chunks[i].length;
    const merged = new Float32Array(total);
    let offset = 0;
    for (let i = 0; i < chunks.length; i++) {
      merged.set(chunks[i], offset);
      offset += chunks[i].length;
    }
    const targetRate = 16000;
    const ratio = inputRate / targetRate;
    const outLen = Math.max(1, Math.round(merged.length / ratio));
    const samples = new Float32Array(outLen);
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio;
      const i0 = Math.floor(pos);
      const i1 = Math.min(merged.length - 1, i0 + 1);
      const frac = pos - i0;
      samples[i] = (merged[i0] || 0) * (1 - frac) + (merged[i1] || 0) * frac;
    }
    const buffer = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buffer);
    const writeStr = function (off, str) {
      for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + samples.length * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, targetRate, true);
    view.setUint32(28, targetRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, samples.length * 2, true);
    let p = 44;
    for (let i = 0; i < samples.length; i++) {
      let sample = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(p, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      p += 2;
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  async function startRecording() {
    if (micRecording || micStarting) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      addSystemLine("Mikrofon nicht verfuegbar: Im LAN die HTTPS-Adresse aus dem Server-Fenster oeffnen (Port 8443).");
      return;
    }
    micStarting = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      const AudioCtor = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtor();
      const source = ctx.createMediaStreamSource(stream);
      const node = ctx.createScriptProcessor(4096, 1, 1);
      const mute = ctx.createGain();
      mute.gain.value = 0;
      micChunks = [];
      node.onaudioprocess = function (event) {
        if (!micRecording) return;
        micChunks.push(new Float32Array(event.inputBuffer.getChannelData(0)));
      };
      source.connect(node);
      node.connect(mute);
      mute.connect(ctx.destination);
      micCtx = ctx;
      micStream = stream;
      micNode = node;
      micRecording = true;
      micStartedAt = Date.now();
      micBtn.classList.add("recording");
      micBtn.setAttribute("aria-pressed", "true");
      micBtn.title = "Aufnahme stoppen";
      micBtn.setAttribute("aria-label", "Aufnahme stoppen");
      updateRecordingHint();
      micTimer = setInterval(function () {
        if (Date.now() - micStartedAt >= STT_MAX_SECONDS * 1000) {
          stopRecording(true);
          return;
        }
        updateRecordingHint();
      }, 200);
    } catch (err) {
      addSystemLine("Kein Mikrofon-Zugriff: " + (err && err.message ? err.message : "abgelehnt"));
    } finally {
      micStarting = false;
    }
  }

  function stopRecording(transcribe) {
    if (!micRecording) return;
    micRecording = false;
    if (micTimer) {
      clearInterval(micTimer);
      micTimer = null;
    }
    const rate = micCtx ? micCtx.sampleRate : 44100;
    const chunks = micChunks.slice();
    micChunks = [];
    try {
      if (micNode) micNode.disconnect();
    } catch (err) { /* ignore */ }
    if (micStream) {
      micStream.getTracks().forEach(function (track) { track.stop(); });
    }
    if (micCtx) {
      try { micCtx.close(); } catch (err) { /* ignore */ }
    }
    micCtx = null;
    micStream = null;
    micNode = null;
    micBtn.classList.remove("recording");
    micBtn.setAttribute("aria-pressed", "false");
    micBtn.title = "Spracheingabe (Mikrofon)";
    micBtn.setAttribute("aria-label", "Spracheingabe starten");
    if (!transcribe) {
      setComposerHint("");
      return;
    }
    const duration = (Date.now() - micStartedAt) / 1000;
    if (!chunks.length || duration < 0.35) {
      setComposerHint("");
      addSystemLine("Aufnahme zu kurz.");
      return;
    }
    transcribeAudio(chunks, rate);
  }

  async function transcribeAudio(chunks, rate) {
    micBtn.classList.add("busy");
    setComposerHint("Erkenne…");
    try {
      const wav = encodeWav16k(chunks, rate);
      const response = await fetch("/api/stt", {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wav
      });
      const data = await response.json().catch(function () { return {}; });
      if (!response.ok || data.ok === false) {
        addSystemLine(data.error || "Spracherkennung fehlgeschlagen.");
        return;
      }
      const text = String(data.text || "").trim();
      if (!text) {
        addSystemLine("Nichts erkannt – nochmal versuchen.");
        return;
      }
      inputEl.value = text;
      autoGrow();
      inputEl.focus();
      if (!busy) sendMessage();
    } catch (err) {
      addSystemLine("Spracherkennung fehlgeschlagen: " + (err && err.message ? err.message : "Netzwerkfehler"));
    } finally {
      micBtn.classList.remove("busy");
      setComposerHint("");
    }
  }

  function toggleMic() {
    if (micRecording) {
      stopRecording(true);
      return;
    }
    startRecording();
  }

  async function loadSttStatus() {
    try {
      const response = await fetch("/api/stt/status");
      const data = await response.json();
      if (data && data.ready === false) {
        micBtn.title = "Spracherkennung nicht bereit: " + (data.info || "");
      }
    } catch (err) { /* ignore */ }
  }

  // ---------------------------------------------------------- actions

  async function sendMessage() {
    if (micRecording) {
      stopRecording(true);
      return;
    }
    const text = inputEl.value.trim();
    if (!text) return;

    if (text.charAt(0) === "/") {
      await runSlash(text);
      inputEl.value = "";
      autoGrow();
      slashEl.hidden = true;
      inputEl.setAttribute("aria-expanded", "false");
      return;
    }

    if (busy) return;

    const result = await postJson("/api/send", { text: text });
    if (!result.ok) {
      addSystemLine(result.error || "Senden fehlgeschlagen.");
      return;
    }
    inputEl.value = "";
    autoGrow();
    slashEl.hidden = true;
    inputEl.setAttribute("aria-expanded", "false");
    addUserMessage(text);
    if (!busy) {
      startThinkingPhase();
      clearTimeout(pendingBusyTimer);
      pendingBusyTimer = setTimeout(function () {
        pendingBusyTimer = null;
        if (!busy) resetActivity();
      }, 3000);
    }
  }

  async function abortRun() {
    const result = await postJson("/api/abort");
    if (!result.ok) addSystemLine(result.error || "Stopp fehlgeschlagen.");
  }

  function newChat() {
    newSession();
  }

  function autoGrow() {
    inputEl.style.height = "auto";
    inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
  }

  // ---------------------------------------------------------- sidebar

  function clampSidebarWidth(value) {
    const num = Number(value);
    if (!isFinite(num)) return SIDEBAR_DEFAULT_WIDTH;
    return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(num)));
  }

  function applySidebarWidth(width) {
    appEl.style.setProperty("--sidebar-width", width + "px");
  }

  function readStored(key, fallback) {
    try {
      const value = localStorage.getItem(key);
      return value === null ? fallback : value;
    } catch (err) {
      return fallback;
    }
  }

  function writeStored(key, value) {
    try {
      localStorage.setItem(key, String(value));
    } catch (err) {
      /* ignore */
    }
  }

  let sidebarWidth = clampSidebarWidth(readStored(SIDEBAR_WIDTH_KEY, SIDEBAR_DEFAULT_WIDTH));
  applySidebarWidth(sidebarWidth);

  function setSidebarCollapsed(collapsed, focusTarget) {
    appEl.classList.toggle("collapsed", collapsed);
    sidebarOpen.hidden = !collapsed;
    sidebarToggle.setAttribute("aria-expanded", String(!collapsed));
    sidebarOpen.setAttribute("aria-expanded", String(!collapsed));
    if (sidebarEl) sidebarEl.inert = collapsed;
    if (focusTarget) {
      if (collapsed) sidebarOpen.focus();
      else sidebarToggle.focus();
    }
  }

  // Drawer (mobil): zuklappen ohne die Desktop-Praeferenz zu ueberschreiben.
  function collapseDrawer() {
    setSidebarCollapsed(true);
  }

  function closeDrawerOnMobile() {
    if (MOBILE_QUERY.matches) setSidebarCollapsed(true);
  }

  function applyStoredSidebarState() {
    setSidebarCollapsed(readStored(SIDEBAR_COLLAPSED_KEY, "0") === "1");
  }

  if (MOBILE_QUERY.matches) {
    // Mobil startet der Drawer geschlossen; gespeicherter Desktop-Wert bleibt unberuehrt.
    collapseDrawer();
  } else {
    applyStoredSidebarState();
  }

  function handleMobileChange(event) {
    if (event.matches) {
      collapseDrawer();
    } else {
      applyStoredSidebarState();
    }
  }

  if (typeof MOBILE_QUERY.addEventListener === "function") {
    MOBILE_QUERY.addEventListener("change", handleMobileChange);
  } else if (typeof MOBILE_QUERY.addListener === "function") {
    MOBILE_QUERY.addListener(handleMobileChange);
  }

  const backdrop = document.getElementById("sidebarBackdrop");
  if (backdrop) {
    backdrop.addEventListener("click", function () {
      collapseDrawer();
    });
  }

  sidebarToggle.addEventListener("click", function () {
    setSidebarCollapsed(true, true);
    if (!MOBILE_QUERY.matches) writeStored(SIDEBAR_COLLAPSED_KEY, "1");
  });

  sidebarOpen.addEventListener("click", function () {
    setSidebarCollapsed(false, true);
    if (!MOBILE_QUERY.matches) writeStored(SIDEBAR_COLLAPSED_KEY, "0");
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (micRecording) {
      event.preventDefault();
      stopRecording(false);
      return;
    }
    if (!modelMenu.hidden || !effortPanel.hidden) {
      closePopovers(true);
      return;
    }
    if (!MOBILE_QUERY.matches) return;
    if (!appEl.classList.contains("collapsed")) setSidebarCollapsed(true, true);
  });

  let resizing = false;

  resizerEl.addEventListener("pointerdown", function (event) {
    if (appEl.classList.contains("collapsed")) return;
    if (typeof event.button === "number" && event.button !== 0) return;
    resizing = true;
    try {
      resizerEl.setPointerCapture(event.pointerId);
    } catch (err) {
      /* ignore */
    }
    document.body.classList.add("resizing");
    event.preventDefault();
  });

  resizerEl.addEventListener("pointermove", function (event) {
    if (!resizing) return;
    const appRect = appEl.getBoundingClientRect();
    const next = clampSidebarWidth(event.clientX - appRect.left);
    if (next !== sidebarWidth) {
      sidebarWidth = next;
      applySidebarWidth(next);
    }
  });

  function endResize(event) {
    if (!resizing) return;
    resizing = false;
    document.body.classList.remove("resizing");
    try {
      if (event && typeof event.pointerId === "number" && resizerEl.hasPointerCapture(event.pointerId)) {
        resizerEl.releasePointerCapture(event.pointerId);
      }
    } catch (err) {
      /* ignore */
    }
    writeStored(SIDEBAR_WIDTH_KEY, sidebarWidth);
  }

  resizerEl.addEventListener("pointerup", endResize);
  resizerEl.addEventListener("pointercancel", endResize);

  resizerEl.addEventListener("dblclick", function () {
    sidebarWidth = SIDEBAR_DEFAULT_WIDTH;
    applySidebarWidth(sidebarWidth);
    writeStored(SIDEBAR_WIDTH_KEY, sidebarWidth);
  });

  // ---------------------------------------------------------- wiring

  const dockEl = document.querySelector(".dock .column");
  if (dockEl) {
    jumpBtn = document.createElement("button");
    jumpBtn.type = "button";
    jumpBtn.className = "jump-bottom";
    jumpBtn.hidden = true;
    jumpBtn.title = "Zum Ende scrollen";
    jumpBtn.setAttribute("aria-label", "Zum Ende scrollen");
    jumpBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 5v14"/><path d="M6 13l6 6 6-6"/></svg>';
    jumpBtn.addEventListener("click", scrollToBottom);
    dockEl.appendChild(jumpBtn);
  }

  scrollEl.addEventListener("scroll", function () {
    pinned = isNearBottom();
    if (jumpBtn) jumpBtn.hidden = pinned;
  });

  composerEl.addEventListener("submit", function (event) {
    event.preventDefault();
    sendMessage();
  });

  sendBtn.addEventListener("click", function (event) {
    if (busy) {
      event.preventDefault();
      abortRun();
    }
  });

  inputEl.addEventListener("input", function () {
    autoGrow();
    updateSlash();
  });

  if (slashBtnEl) {
    slashBtnEl.addEventListener("click", function () {
      inputEl.focus();
      if (!inputEl.value) inputEl.value = "/";
      autoGrow();
      updateSlash();
    });
  }

  inputEl.addEventListener("keydown", function (event) {
    if (!slashEl.hidden && slashItems.length) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        setSlashIndex(slashIndex + 1);
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        setSlashIndex(slashIndex - 1);
        return;
      }
      if (event.key === "Tab") {
        event.preventDefault();
        pickSlash(slashIndex);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        pickSlash(slashIndex);
        return;
      }
      if (event.key === "Escape") {
        slashEl.hidden = true;
        slashItems = [];
        inputEl.setAttribute("aria-expanded", "false");
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  });

  newChatBtn.addEventListener("click", newChat);

  modelBtn.addEventListener("click", function () {
    togglePopover("model");
  });

  effortBtn.addEventListener("click", function () {
    togglePopover("effort");
  });

  if (micBtn) {
    micBtn.addEventListener("click", toggleMic);
    loadSttStatus();
  }

  modelMenu.addEventListener("keydown", function (event) {
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp"
      && event.key !== "Home" && event.key !== "End") return;
    const items = Array.prototype.slice.call(modelMenu.querySelectorAll(".model-item:not(:disabled)"));
    if (!items.length) return;
    const current = items.indexOf(document.activeElement);
    let next = -1;
    if (event.key === "ArrowDown") next = (current + 1) % items.length;
    else if (event.key === "ArrowUp") next = (current - 1 + items.length) % items.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = items.length - 1;
    if (next >= 0) {
      event.preventDefault();
      items[next].focus();
    }
  });

  document.addEventListener("pointerdown", function (event) {
    const target = event.target;
    if (modelMenu.hidden && effortPanel.hidden) return;
    if (modelMenu.contains(target) || modelBtn.contains(target)
      || effortPanel.contains(target) || effortBtn.contains(target)) return;
    closePopovers(false);
  });

  effortRange.addEventListener("input", function () {
    if (effortBeforeDrag === null) effortBeforeDrag = state.thinkingLevel;
    const level = effortLevels()[Number(effortRange.value)];
    if (level) applyEffort(level, true, false);
  });

  effortRange.addEventListener("change", async function () {
    const level = effortLevels()[Number(effortRange.value)];
    if (!level) return;
    const previous = effortBeforeDrag !== null ? effortBeforeDrag : state.thinkingLevel;
    effortBeforeDrag = null;
    const result = await postJson("/api/thinking", { level: level });
    if (!result.ok) {
      addSystemLine(result.error || "Level abgelehnt");
      if (previous) applyEffort(previous, true, false);
      refreshMeta();
      return;
    }
    effortRestored = true;
    effortLockUntil = Date.now() + 2000;
    applyEffort(level, true, true);
  });

  Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (chip) {
    chip.addEventListener("click", function () {
      inputEl.value = chip.dataset.text || "";
      autoGrow();
      sendMessage();
    });
  });

  if (topStatsEl) {
    topStatsEl.addEventListener("click", refreshTopStats);
    topStatsEl.addEventListener("keydown", function (event) {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      refreshTopStats();
    });
  }
  connect();
  refreshMeta();
  loadCommands();
  refreshTopStats();
  inputEl.focus();
})();
