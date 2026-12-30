(function () {
  "use strict";

  // ---------------------------------------------------------- elements

  const appEl = document.getElementById("app");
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
  const modelSel = document.getElementById("model");
  const thinkSel = document.getElementById("think");
  const slashEl = document.getElementById("slash");
  const slashBtnEl = document.getElementById("slashBtn");
  const composerHintEl = document.getElementById("composerHint");
  const logoTemplate = document.getElementById("logo-template");

  const BUILTINS = [
    { name: "new", desc: "Neue Session starten", takesArg: false },
    { name: "sessions", desc: "Alte Sessions stehen links in der Sidebar", takesArg: false },
    { name: "model", desc: "Modell wechseln: /model <name>", takesArg: true },
    { name: "think", desc: "Thinking-Level setzen: /think low", takesArg: true },
    { name: "stop", desc: "Aktuellen Lauf stoppen", takesArg: false }
  ];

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
  const DEFAULT_HINT = "/ für Befehle";

  const SIDEBAR_WIDTH_KEY = "pi.sidebar.width";
  const SIDEBAR_COLLAPSED_KEY = "pi.sidebar.collapsed";
  const SIDEBAR_DEFAULT_WIDTH = 200;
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
  let serverCommands = [];
  let state = { model: null, thinkingLevel: null, sessionFile: "", sessionId: "", sessionName: "" };
  let effortRestored = false;  // stored reasoning effort applied once
  let restoringEffort = false;
  let slashItems = [];
  let slashIndex = 0;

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

  function setBotContent(bubble, raw) {
    rawTexts.set(bubble, raw);
    const html = typeof window.renderMarkdown === "function" ? window.renderMarkdown(raw) : null;
    if (typeof html === "string") {
      bubble.innerHTML = html;
    } else {
      bubble.textContent = raw;
    }
  }

  function addUserMessage(text) {
    const bubble = document.createElement("div");
    bubble.className = "bubble user";
    bubble.textContent = text;
    append(row("row user", bubble));
    emptyEl.hidden = true;
  }

  function addBotMessage(text) {
    const bubble = document.createElement("div");
    bubble.className = "bubble bot";
    setBotContent(bubble, text);
    append(row("row bot", bubble));
  }

  function addSystemLine(text) {
    const el = document.createElement("div");
    el.textContent = text;
    append(row("row sys", el));
  }

  function ensureBubble() {
    if (!activeBubble) {
      activeBubble = document.createElement("div");
      activeBubble.className = "bubble bot";
      append(row("row bot", activeBubble));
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

  async function postJson(path, body) {
    try {
      const response = await fetch(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body || {})
      });
      const data = await response.json().catch(function () { return {}; });
      return { ok: response.ok && data.ok !== false, error: data.error || "" };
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
    line.textContent = name + (argsText ? "(" + argsText + ")" : "") + " läuft…";

    const resultEl = document.createElement("div");
    resultEl.className = "tool-result";

    line.addEventListener("click", function () {
      if (resultEl.textContent) resultEl.classList.toggle("open");
    });

    wrap.appendChild(line);
    wrap.appendChild(resultEl);
    append(row("row tool", wrap));
    return { line: line, resultEl: resultEl };
  }

  function finishTool(entry, name, ok, result) {
    entry.line.textContent = name + (ok ? " fertig" : " fehlgeschlagen");
    entry.line.classList.add(ok ? "ok" : "err");
    if (result) {
      entry.resultEl.textContent = result;
      entry.line.classList.add("has-result");
      entry.line.title = "Ergebnis anzeigen";
    }
  }

  function toolStart(name, args) {
    activeBubble = null;
    const entry = toolRow(name, formatArgs(args));
    runningTools.push({ name: name, line: entry.line, resultEl: entry.resultEl });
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
    (sessions || []).forEach(function (item) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "session" + (item.current ? " current" : "");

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
      closeDrawerOnMobile();
    }
    loadSessions();
  }

  // ---------------------------------------------------------- model / thinking

  function knownEffort(level) {
    if (typeof level !== "string" || !level) return false;
    const eventLevels = Array.isArray(state && state.thinkingLevels) ? state.thinkingLevels : null;
    if (eventLevels) return eventLevels.indexOf(level) >= 0;
    return levels.indexOf(level) >= 0; // levels populate #think options once loaded
  }

  function updateComposerHint() {
    if (!composerHintEl) return;
    const model = state && state.model;
    const level = state && state.thinkingLevel;
    if (model && model.id && typeof level === "string" && level) {
      let id = String(model.id);
      const provider = model.provider ? String(model.provider) : "";
      if (provider && id.indexOf(provider + "/") === 0) {
        id = id.slice(provider.length + 1);
      } else {
        const slash = id.lastIndexOf("/");
        if (slash >= 0 && slash < id.length - 1) id = id.slice(slash + 1);
      }
      if (id.length > 24) id = id.slice(0, 24);
      composerHintEl.textContent = id + " · thinking: " + level;
    } else {
      composerHintEl.textContent = DEFAULT_HINT;
    }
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
        state.thinkingLevel = stored;
        thinkSel.value = stored;
      }
      updateComposerHint();
    } finally {
      restoringEffort = false;
    }
  }

  function syncStoredEffort(level) {
    if (typeof level !== "string" || !level || restoringEffort) return;
    const stored = readStored(REASONING_EFFORT_KEY, "");
    if (!effortRestored && stored) {
      if (!levels.length && !Array.isArray(state && state.thinkingLevels)) return; // wait until levels are loaded
      if (knownEffort(stored) && stored !== level) {
        restoreStoredEffort();
        return;
      }
    }
    effortRestored = true;
    writeStored(REASONING_EFFORT_KEY, level);
    updateComposerHint();
  }

  function applyState(next) {
    state = next || state;
    if (state.model) {
      const value = state.model.provider + "|" + state.model.id;
      if (!Array.prototype.some.call(modelSel.options, function (o) { return o.value === value; })) {
        const option = document.createElement("option");
        option.value = value;
        option.textContent = state.model.name || state.model.id;
        modelSel.appendChild(option);
      }
      modelSel.value = value;
    }
    if (state.thinkingLevel) {
      if (!Array.prototype.some.call(thinkSel.options, function (o) { return o.value === state.thinkingLevel; })) {
        const option = document.createElement("option");
        option.value = state.thinkingLevel;
        option.textContent = state.thinkingLevel;
        thinkSel.appendChild(option);
      }
      thinkSel.value = state.thinkingLevel;
    }
    updateComposerHint();
  }

  function renderModels() {
    modelSel.textContent = "";
    models.forEach(function (model) {
      const option = document.createElement("option");
      option.value = model.provider + "|" + model.id;
      option.textContent = model.id;
      modelSel.appendChild(option);
    });
    applyState(state);
  }

  function renderLevels() {
    thinkSel.textContent = "";
    levels.forEach(function (level) {
      const option = document.createElement("option");
      option.value = level;
      option.textContent = "thinking: " + level;
      thinkSel.appendChild(option);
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
      if (data.ok) serverCommands = data.commands || [];
    } catch (err) {
      /* ignore */
    }
  }

  // ---------------------------------------------------------- slash menu

  function allCommands() {
    const items = BUILTINS.map(function (b) {
      return { name: b.name, desc: b.desc, takesArg: b.takesArg };
    });
    serverCommands.forEach(function (c) {
      if (!items.some(function (i) { return i.name === c.name; })) {
        items.push({ name: c.name, desc: c.description || c.source, takesArg: false });
      }
    });
    return items;
  }

  function updateSlash() {
    const value = inputEl.value;
    if (!value.startsWith("/") || /\s/.test(value)) {
      slashEl.hidden = true;
      slashItems = [];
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
      return;
    }
    slashEl.hidden = false;
    slashItems.forEach(function (item, index) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "slash-item" + (index === slashIndex ? " active" : "");

      const name = document.createElement("span");
      name.className = "slash-name";
      name.textContent = "/" + item.name;

      const desc = document.createElement("span");
      desc.className = "slash-desc";
      desc.textContent = item.desc;

      button.appendChild(name);
      button.appendChild(desc);
      button.addEventListener("mousedown", function (event) {
        event.preventDefault();
        pickSlash(index);
      });
      slashEl.appendChild(button);
    });
  }

  function pickSlash(index) {
    const item = slashItems[index];
    if (!item) return;
    inputEl.value = "/" + item.name + (item.takesArg ? " " : "");
    slashEl.hidden = true;
    slashItems = [];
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
          || m.name.toLowerCase().indexOf(query) >= 0;
      });
      if (!found) {
        addSystemLine("Kein Modell gefunden: " + arg);
        return true;
      }
      const result = await postJson("/api/model", { provider: found.provider, modelId: found.id });
      if (!result.ok) addSystemLine(result.error || "Modellwechsel fehlgeschlagen");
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
        effortRestored = true;
        writeStored(REASONING_EFFORT_KEY, arg);
        state.thinkingLevel = arg;
        updateComposerHint();
      }
      return true;
    }
    return false;
  }

  // ---------------------------------------------------------- server events

  function handleEvent(event) {
    switch (event.type) {
      case "ready":
        setStatus("connected", "Verbunden");
        break;
      case "busy":
        setBusy(Boolean(event.busy));
        break;
      case "history":
        resetActivity();
        renderHistory(event.messages || []);
        loadSessions();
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

  // ---------------------------------------------------------- actions

  async function sendMessage() {
    const text = inputEl.value.trim();
    if (!text) return;

    if (text.charAt(0) === "/") {
      const handled = await runSlash(text);
      if (handled) {
        inputEl.value = "";
        autoGrow();
        slashEl.hidden = true;
        return;
      }
    }

    const result = await postJson("/api/send", { text: text });
    if (!result.ok) {
      addSystemLine(result.error || "Senden fehlgeschlagen.");
      return;
    }
    inputEl.value = "";
    autoGrow();
    slashEl.hidden = true;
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

  // Drawer (mobil): zuklappen ohne die Desktop-Praeferenz zu ueberschreiben.
  function collapseDrawer() {
    appEl.classList.add("collapsed");
    sidebarOpen.hidden = false;
  }

  function closeDrawerOnMobile() {
    if (MOBILE_QUERY.matches) collapseDrawer();
  }

  function applyStoredSidebarState() {
    if (readStored(SIDEBAR_COLLAPSED_KEY, "0") === "1") {
      appEl.classList.add("collapsed");
      sidebarOpen.hidden = false;
    } else {
      appEl.classList.remove("collapsed");
      sidebarOpen.hidden = true;
    }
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
    appEl.classList.add("collapsed");
    sidebarOpen.hidden = false;
    if (!MOBILE_QUERY.matches) writeStored(SIDEBAR_COLLAPSED_KEY, "1");
  });

  sidebarOpen.addEventListener("click", function () {
    appEl.classList.remove("collapsed");
    sidebarOpen.hidden = true;
    if (!MOBILE_QUERY.matches) writeStored(SIDEBAR_COLLAPSED_KEY, "0");
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (!MOBILE_QUERY.matches) return;
    if (!appEl.classList.contains("collapsed")) collapseDrawer();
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

  scrollEl.addEventListener("scroll", function () {
    pinned = isNearBottom();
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
        slashIndex = (slashIndex + 1) % slashItems.length;
        renderSlash();
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        slashIndex = (slashIndex - 1 + slashItems.length) % slashItems.length;
        renderSlash();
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
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  });

  newChatBtn.addEventListener("click", newChat);

  modelSel.addEventListener("change", async function () {
    const value = modelSel.value.split("|");
    const provider = value.shift();
    const result = await postJson("/api/model", { provider: provider, modelId: value.join("|") });
    if (!result.ok) {
      addSystemLine(result.error || "Modellwechsel fehlgeschlagen");
      refreshMeta();
    } else {
      updateComposerHint();
    }
  });

  thinkSel.addEventListener("change", async function () {
    const level = thinkSel.value;
    const result = await postJson("/api/thinking", { level: level });
    if (!result.ok) {
      addSystemLine(result.error || "Level abgelehnt");
      refreshMeta();
      return;
    }
    effortRestored = true;
    writeStored(REASONING_EFFORT_KEY, level);
    state.thinkingLevel = level;
    updateComposerHint();
  });

  Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (chip) {
    chip.addEventListener("click", function () {
      inputEl.value = chip.dataset.text || "";
      autoGrow();
      sendMessage();
    });
  });

  updateComposerHint();
  connect();
  refreshMeta();
  loadCommands();
  inputEl.focus();
})();
