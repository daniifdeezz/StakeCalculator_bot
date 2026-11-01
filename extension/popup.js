const status = document.getElementById("status");
const since = document.getElementById("since");

function show(text, cls = "") {
  status.className = cls;
  status.textContent = text;
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) throw new Error("Abre primero la página de Mis apuestas.");
  return tab;
}

async function inject(tab, call, args = []) {
  await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["collector.js"] });
  await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: (name, a) => { window.__betTracker[name](...a); },   // don't wait: the page panel takes over
    args: [call, args],
  });
}

// "Desde": last value used, else 30 days ago.
chrome.storage.local.get("since", ({ since: saved }) => {
  const d = new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10);
  since.value = saved || d;
});
since.addEventListener("change", () => chrome.storage.local.set({ since: since.value }));

// Is there a learned toggle for this site?
(async () => {
  try {
    const tab = await activeTab();
    const host = new URL(tab.url).hostname.replace(/^www\./, "");
    const key = "sig:" + host;
    chrome.storage.local.get(key, (v) => {
      const box = document.getElementById("learned");
      if (!v[key]) return;
      box.textContent = "Desplegable aprendido para " + host + " ✓ ";
      const forget = document.createElement("button");
      forget.className = "link";
      forget.textContent = "olvidar";
      forget.addEventListener("click", () => chrome.storage.local.remove(key, () => (box.textContent = "Olvidado.")));
      box.appendChild(forget);
    });
  } catch (_) {}
})();

document.getElementById("run").addEventListener("click", async () => {
  try {
    const tab = await activeTab();
    await inject(tab, "run", [{ since: since.value || null }]);
    window.close();
  } catch (e) { show("❌ " + (e.message || e), "err"); }
});

document.getElementById("learn").addEventListener("click", async () => {
  try {
    const tab = await activeTab();
    await inject(tab, "learn");
    window.close();
  } catch (e) { show("❌ " + (e.message || e), "err"); }
});
