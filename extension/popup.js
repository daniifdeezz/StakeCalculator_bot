const $ = (id) => document.getElementById(id);

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || !/^https?:/.test(tab.url || "")) throw new Error("Abre primero la página de Mis apuestas.");
  return tab;
}

// Inject the page script and call one of its actions, without waiting:
// the panel in the page takes over, so this window can close.
async function call(name, args = []) {
  try {
    const tab = await activeTab();
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["collector.js"] });
    await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: (n, a) => { window.__betTracker[n](...a); },
      args: [name, args],
    });
    window.close();
  } catch (e) {
    $("status").textContent = "❌ " + (e.message || e);
  }
}

// Remember the last numbers used.
chrome.storage.local.get(["start", "count"], (v) => {
  if (v.start) $("start").value = v.start;
  if (v.count) $("count").value = v.count;
});
for (const id of ["start", "count"]) {
  $(id).addEventListener("change", () => chrome.storage.local.set({ [id]: $(id).value }));
}

$("run").addEventListener("click", () => {
  chrome.storage.local.set({ start: $("start").value, count: $("count").value });
  call("run", [{ start: $("start").value, count: $("count").value }]);
});
$("number").addEventListener("click", () => call("number"));
$("learn").addEventListener("click", () => call("learn"));

// Is there a taught toggle for this site?
(async () => {
  try {
    const tab = await activeTab();
    const host = new URL(tab.url).hostname.replace(/^www\./, "");
    const key = "sig:" + host;
    chrome.storage.local.get(key, (v) => {
      if (!v[key]) return;
      const box = $("learned");
      box.textContent = "Desplegable aprendido para " + host + " ✓ ";
      const forget = document.createElement("button");
      forget.className = "link";
      forget.textContent = "olvidar";
      forget.addEventListener("click", () => chrome.storage.local.remove(key, () => (box.textContent = "Olvidado.")));
      box.appendChild(forget);
    });
  } catch (_) {}
})();
