const BRIDGE_HTTP = "http://127.0.0.1:47821";

async function init() {
  const statusBadge = document.getElementById("statusBadge");
  const tabPreview = document.getElementById("tabPreview");
  const browserLabel = document.getElementById("browserLabel");
  const dockSelect = document.getElementById("dockSelect");
  const matchMode = document.getElementById("matchMode");
  const pinBtn = document.getElementById("pinBtn");
  const msg = document.getElementById("msg");

  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  tabPreview.textContent = tab ? `${tab.title || tab.url}` : "No active tab";
  tabPreview.title = tab?.url || "";

  chrome.runtime.sendMessage({ type: "get_identity" }, (resp) => {
    if (resp?.identity) {
      browserLabel.textContent = resp.identity.browserName;
    }
  });

  try {
    const res = await fetch(`${BRIDGE_HTTP}/status`);
    if (res.ok) {
      const data = await res.json();
      statusBadge.textContent = "Connected";
      statusBadge.className = "badge ok";
      dockSelect.innerHTML = "";
      const docks = data.docks || [];
      if (docks.length === 0) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "Default PinDock";
        dockSelect.appendChild(opt);
      } else {
        for (const d of docks) {
          const opt = document.createElement("option");
          opt.value = d.id;
          opt.textContent = d.title || "PinDock";
          dockSelect.appendChild(opt);
        }
      }
    } else {
      throw new Error("Bad status");
    }
  } catch (_) {
    statusBadge.textContent = "PinDock Offline";
    statusBadge.className = "badge err";
    pinBtn.disabled = true;
    msg.style.color = "#f87171";
    msg.textContent = "Start PinDock first.";
  }

  pinBtn.addEventListener("click", () => {
    pinBtn.disabled = true;
    chrome.runtime.sendMessage(
      {
        type: "pin_current_tab",
        dockId: dockSelect.value || null,
        matchMode: matchMode.value
      },
      (resp) => {
        pinBtn.disabled = false;
        if (resp?.ok) {
          msg.style.color = "#4ade80";
          msg.textContent = "Pinned to PinDock!";
          setTimeout(() => window.close(), 650);
        } else {
          msg.style.color = "#f87171";
          msg.textContent = resp?.error || "Failed to pin tab";
        }
      }
    );
  });
}

init();
