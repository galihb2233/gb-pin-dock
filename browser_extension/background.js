const BRIDGE_WS = "ws://127.0.0.1:47821/ws";
const BRIDGE_HTTP = "http://127.0.0.1:47821";

let ws = null;
let pingTimer = null;
let reconnectTimer = null;
let cachedIdentity = null;

async function detectBrowserIdentity() {
  if (cachedIdentity) return cachedIdentity;

  const ua = navigator.userAgent || "";
  let browser = "chrome";
  let browserName = "Google Chrome";

  if (ua.includes("Edg/")) {
    browser = "edge";
    browserName = "Microsoft Edge";
  } else if (ua.includes("OPR/") || ua.includes("Opera")) {
    browser = "other";
    browserName = "Opera";
  } else if (navigator.brave && typeof navigator.brave.isBrave === "function") {
    try {
      if (await navigator.brave.isBrave()) {
        browser = "brave";
        browserName = "Brave";
      }
    } catch (_) {}
  }

  const stored = await chrome.storage.local.get(["pindockInstanceId"]);
  let instanceId = stored.pindockInstanceId;
  if (!instanceId) {
    instanceId = `${browser}-${crypto.randomUUID()}`;
    await chrome.storage.local.set({ pindockInstanceId: instanceId });
  }

  cachedIdentity = { browser, browserName, instanceId };
  return cachedIdentity;
}

function clearTimers() {
  if (pingTimer) {
    clearInterval(pingTimer);
    pingTimer = null;
  }
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function scheduleReconnect(delayMs = 5000) {
  if (reconnectTimer) return;
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    connectBridge();
  }, delayMs);
}

async function connectBridge() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  const identity = await detectBrowserIdentity();

  try {
    ws = new WebSocket(BRIDGE_WS);
  } catch (err) {
    scheduleReconnect(5000);
    return;
  }

  ws.onopen = () => {
    clearTimers();
    try {
      ws.send(JSON.stringify({
        type: "register",
        browser: identity.browser,
        browserName: identity.browserName,
        instanceId: identity.instanceId
      }));
    } catch (_) {}

    // 20-second heartbeat keeps MV3 service worker alive while browser is open
    pingTimer = setInterval(() => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        try {
          ws.send(JSON.stringify({ type: "ping" }));
        } catch (_) {}
      }
    }, 20000);
  };

  ws.onmessage = async (event) => {
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch (_) {
      return;
    }

    if (msg.type === "focus_or_open") {
      await handleFocusOrOpen(msg);
    }
  };

  ws.onclose = () => {
    clearTimers();
    ws = null;
    scheduleReconnect(4000);
  };

  ws.onerror = () => {
    try {
      ws?.close();
    } catch (_) {}
  };
}

function normalizeUrlParts(rawUrl) {
  try {
    const u = new URL(rawUrl);
    const origin = u.origin.toLowerCase();
    const pathname = u.pathname.replace(/\/+$/, "") || "/";
    const fullNoHash = `${origin}${pathname}${u.search}`.toLowerCase();
    const fullWithHash = `${fullNoHash}${u.hash}`.toLowerCase();
    return { valid: true, origin, pathname: pathname.toLowerCase(), fullNoHash, fullWithHash };
  } catch (_) {
    return { valid: false, raw: (rawUrl || "").toLowerCase() };
  }
}

function findBestMatchingTab(tabs, targetUrl, matchMode = "smart") {
  const target = normalizeUrlParts(targetUrl);
  if (!target.valid) {
    return tabs.find(t => (t.url || "").toLowerCase() === target.raw) || null;
  }

  let exactMatch = null;
  let noHashMatch = null;
  let prefixMatch = null;
  let domainMatch = null;

  for (const tab of tabs) {
    if (!tab.url) continue;
    const cand = normalizeUrlParts(tab.url);
    if (!cand.valid) continue;

    if (cand.fullWithHash === target.fullWithHash) {
      exactMatch = tab;
      break;
    }

    if (matchMode === "exact") continue;

    if (!noHashMatch && cand.fullNoHash === target.fullNoHash) {
      noHashMatch = tab;
    }

    if (matchMode === "smart") {
      if (!prefixMatch && cand.origin === target.origin) {
        if (target.pathname === "/" && !target.fullNoHash.includes("?")) {
          prefixMatch = tab;
        } else if (!target.fullNoHash.includes("?") && target.pathname !== "/" && cand.pathname.startsWith(target.pathname)) {
          prefixMatch = tab;
        }
      }
    } else if (matchMode === "domain") {
      if (!domainMatch && cand.origin === target.origin) {
        domainMatch = tab;
      }
    }
  }

  if (matchMode === "exact") return exactMatch;
  if (matchMode === "domain") return exactMatch || noHashMatch || domainMatch;
  return exactMatch || noHashMatch || prefixMatch;
}

async function focusWindowProperly(windowId) {
  try {
    const win = await chrome.windows.get(windowId);
    const updateInfo = { focused: true };
    if (win.state === "minimized") {
      updateInfo.state = "normal";
    }
    await chrome.windows.update(windowId, updateInfo);
  } catch (_) {
    await chrome.windows.update(windowId, { focused: true });
  }
}

async function handleFocusOrOpen(msg) {
  const { requestId, url, matchMode = "smart", forceNew = false } = msg;
  try {
    const allTabs = await chrome.tabs.query({});
    const match = forceNew ? null : findBestMatchingTab(allTabs, url, matchMode);

    if (match) {
      await chrome.tabs.update(match.id, { active: true });
      await focusWindowProperly(match.windowId);
      ws?.send(JSON.stringify({
        type: "focus_result",
        requestId,
        ok: true,
        action: "focused",
        windowTitle: match.title || ""
      }));
      return;
    }

    // No open tab found -> open in a normal window of this browser
    const normalWins = await chrome.windows.getAll({ windowTypes: ["normal"] });
    let createdTab = null;
    if (normalWins.length > 0) {
      const targetWin = normalWins.find(w => w.focused) || normalWins[0];
      createdTab = await chrome.tabs.create({ windowId: targetWin.id, url, active: true });
      await focusWindowProperly(targetWin.id);
    } else {
      const newWin = await chrome.windows.create({ url, focused: true });
      createdTab = newWin.tabs?.[0] || null;
    }

    ws?.send(JSON.stringify({
      type: "focus_result",
      requestId,
      ok: true,
      action: "opened",
      windowTitle: createdTab?.title || ""
    }));
  } catch (err) {
    ws?.send(JSON.stringify({
      type: "focus_result",
      requestId,
      ok: false,
      error: String(err)
    }));
  }
}

async function fetchFaviconAsDataUrl(favIconUrl) {
  if (!favIconUrl || (!favIconUrl.startsWith("http") && !favIconUrl.startsWith("data:"))) {
    return "";
  }
  if (favIconUrl.startsWith("data:")) return favIconUrl;
  try {
    const resp = await fetch(favIconUrl);
    if (!resp.ok) return "";
    const blob = await resp.blob();
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let binary = "";
    const chunkSize = 8192;
    for (let i = 0; i < bytes.length; i += chunkSize) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
    }
    const mime = blob.type || "image/png";
    return `data:${mime};base64,${btoa(binary)}`;
  } catch (_) {
    return "";
  }
}

async function pinTabToPinDock(tab, dockId = null, matchMode = "smart") {
  if (!tab || !tab.url) return { ok: false, error: "No active tab URL" };
  const identity = await detectBrowserIdentity();
  const faviconDataUrl = await fetchFaviconAsDataUrl(tab.favIconUrl);

  const payload = {
    type: "pin_tab",
    url: tab.url,
    title: tab.title || tab.url,
    faviconDataUrl,
    browser: identity.browser,
    browserName: identity.browserName,
    instanceId: identity.instanceId,
    dockId,
    matchMode
  };

  try {
    const resp = await fetch(`${BRIDGE_HTTP}/pin`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    if (resp.ok) {
      return { ok: true };
    }
  } catch (_) {}

  if (ws && ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(payload));
    return { ok: true };
  }

  return { ok: false, error: "PinDock is not running on 127.0.0.1:47821" };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message?.type === "pin_current_tab") {
    (async () => {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      const res = await pinTabToPinDock(tab, message.dockId || null, message.matchMode || "smart");
      await connectBridge();
      sendResponse(res);
    })();
    return true;
  }
  if (message?.type === "get_identity") {
    (async () => {
      await connectBridge();
      const identity = await detectBrowserIdentity();
      sendResponse({ identity, wsConnected: Boolean(ws && ws.readyState === WebSocket.OPEN) });
    })();
    return true;
  }
});

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({
      id: "pindock-pin-tab",
      title: "📌 Pin Tab to PinDock",
      contexts: ["page", "link"]
    });
  });
  chrome.alarms.create("pindock-keepalive", { periodInMinutes: 0.5 });
  connectBridge();
});

chrome.runtime.onStartup.addListener(() => {
  chrome.alarms.create("pindock-keepalive", { periodInMinutes: 0.5 });
  connectBridge();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "pindock-keepalive") {
    connectBridge();
  }
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "pindock-pin-tab") {
    if (info.linkUrl) {
      await pinTabToPinDock({ url: info.linkUrl, title: info.linkUrl, favIconUrl: tab?.favIconUrl });
    } else if (tab) {
      await pinTabToPinDock(tab);
    }
  }
});

chrome.commands.onCommand.addListener(async (command) => {
  if (command === "pin-current-tab") {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab) await pinTabToPinDock(tab);
  }
});

// Initial connection on service worker load
connectBridge();
